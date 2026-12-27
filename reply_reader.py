"""Phone reply reader. Only the current paired session owns these in-memory samples."""
from collections import deque
import base64
import io
import re
import threading
import time
from PIL import Image, ImageOps

# On the PC the app draws a light or dark capsule with rounded ends on its
# transparent display-sized layer. The cursor, toolbar and listening badge are
# separate. Find both curved edges without assuming a particular screen position.
_RUN = re.compile(b"\xff{16,}")
_INK = [255 if i < 160 else 0 for i in range(256)]
_LIGHT = [255 if i>=253 else i for i in range(256)]
_DARK = [255 if i<=2 else 255-i for i in range(256)]
# Skydive also renders a #202020 capsule. Keep the rim mask separate from
# black so a dark window behind the bubble doesn't merge into its outline.
# Only the rim shade can map to 255 during the geometry check.
_CHARCOAL = [255 if 31<=i<=33 else min(254,255-i) for i in range(256)]
_CHARCOAL_OCR = [min(255,round((255-i)*255/222)) for i in range(256)]


def _edges(gray):
    width, height = gray.size
    buf = gray.tobytes()
    tops, bottoms = [], []
    for run in _RUN.finditer(buf):
        start, end = run.span()
        y, l = divmod(start, width)
        r = l + end - start
        if y < 2 or y >= height-2 or l < 9 or r > width-9 or r-l > 1350:
            continue
        mid = (start + end)//2
        # Top and bottom flat rims widen towards the text on both sides.
        for step, dest in ((width,tops),(-width,bottoms)):
            if buf[mid-step] == 255 or buf[start+step-2] != 255 or buf[end+step+1] != 255:
                continue
            if buf[start+3-step] == 255 or buf[end-4-step] == 255:
                continue
            dest.append((l,r,y))
            if len(dest)>150:return [],[]
    return tops, bottoms


def _interior(gray, top, bottom):
    l, r, y = top
    bl, br, last = bottom
    height = last+1-y
    if not (36 <= height <= 680 and abs(bl-l)<=7 and abs(br-r)<=7):
        return
    # The corner radius is measured from the actual display, so DPI changes
    # and one-line vs multi-line answers do not require preset zoom amounts.
    px = gray.load()
    def expand(x, row, direction):
        stop = x
        while 0 <= stop < gray.width and abs(stop-x)<64 and px[stop,row] == 255:
            stop += direction
        return abs(stop-x)-1
    # Measure above and below the text, which can start inside the curve.
    d = min(13, height//4)
    ends = [expand(a,row,-1) for a,row in ((l,y+d),(bl,last-d))]
    ends += [expand(a-1,row,1) for a,row in ((r,y+d),(br,last-d))]
    radius = round(sum(ends)/4)
    if radius<11 or radius>55 or max(ends)-min(ends)>6:return
    if not 1.72*radius <= height or height > 25*radius:return
    left, right = l-radius, r+radius
    if left<0 or right>gray.width or right-left<2.5*radius:return
    # Rounded corners stay out of OCR. A Skydive bubble has blank white
    # margins and high-contrast dark letters, unlike plain document regions.
    inset = max(5,round(radius*.38))
    box = (left+inset, y+inset, right-inset, last+1-inset)
    crop = gray.crop(box)
    if crop.width*crop.height > 600000:return
    ink = crop.point(_INK)
    bounds = ink.getbbox()
    if not bounds:return
    a,b,c,e = bounds
    if min(a,b,crop.width-c,crop.height-e) < 1:return
    if b>radius*1.10 or crop.height-e>radius*1.1:return
    if e-b<radius*.28 or c-a<radius*.25:return
    # A square desktop tile can have the same rounded edges as a reply.
    # Reject an uninterrupted tall graphic before it takes a preview slot.
    # Short words occupy less height and stacked lines have blank rows.
    if right-left <= 1.35*height and e-b > 1.4*radius:
        if all(ink.getprojection()[1][b:e]):return
    hist = crop.histogram()
    if hist[255]<.48*crop.width*crop.height or sum(hist[:70])<7:return
    # Keep only the content, with a uniform new margin. The rest of the
    # underlying desktop never goes to OCR or into the reply card.
    return (box[0]+a,box[1]+b,box[0]+c,box[1]+e)


def _rectangles(gray):
    tops,bottoms = _edges(gray)
    used = set()
    for top in tops:
        for bottom in bottoms:
            if bottom in used:continue
            bounds = _interior(gray,top,bottom)
            if bounds is not None:
                used.add(bottom)
                yield bounds
                if len(used)>=8:return
                break


def bubbles(image):
    """Look for both polarities in the same frame. Keep the original pixels."""
    gray = image.convert("L")
    found = []
    for lookup,background in ((_LIGHT,"white"),(_DARK,"black"),(_CHARCOAL,"#202020")):
        for bounds in _rectangles(gray.point(lookup)):
            found.append((bounds,background))
    # Keep screen order independent of which theme was detected first.
    for bounds,background in sorted(found,key=lambda x:(x[0][1],x[0][0]))[:8]:
        text=image.crop(bounds).convert("RGB")
        clean=Image.new("RGB",(text.width+24,text.height+24),background)
        clean.paste(text,(12,12))
        yield clean


def _for_recognition(crop):
    gray=crop.convert("L")
    # The corner is the uniform margin generated above, never desktop content.
    margin=gray.getpixel((0,0))
    if margin==32:return gray.point(_CHARCOAL_OCR)
    return ImageOps.invert(gray) if margin==0 else gray


def _preview(image):
    out = io.BytesIO()
    image.save(out,"PNG",compress_level=2)
    if out.tell()<=190000:
        return base64.b64encode(out.getvalue()).decode("ascii")


class Replies:
    """Capture callback only replaces one frame. OCR never blocks audio or input."""
    def __init__(self):
        self._lock = threading.Lock()
        self._closed = False
        self._frame = None
        self._reader = None
        self._seen = deque(maxlen=32)
        self._count = 0
        self._pending = deque(maxlen=8)
        self._last_sample = -1.

    def sample(self, image):
        now = time.monotonic()
        with self._lock:
            if self._closed or now-self._last_sample < .28:return
            self._last_sample = now
            # capture() may add a cursor to its own image. Only retain a detached
            # frame until the next worker pass, even on low video quality.
            self._frame = (now, image.copy())

    def _recognize(self, serial, crop):
        try:
            if self._reader is None:
                from reply_ocr import Reader
                with self._lock:
                    if self._closed:return []
                    self._reader = Reader()
            text = self._reader.read(crop.convert("RGB"))
            text = "\n".join(s.strip() for s in text.splitlines() if s.strip())[:5500]
        except Exception:
            text = ""
        return [{"event":"replyText","id":serial,"text":text}]

    def next_events(self):
        with self._lock:
            if self._closed:return []
            frame,self._frame = self._frame,None
        events=[]
        if frame and time.monotonic()-frame[0]<1.6:
            for crop in bubbles(frame[1]):
                # Ignore changes to the background or the location of the same bubble.
                normalized = _for_recognition(crop)
                key = (crop.size,hash(normalized.point(_INK).tobytes()))
                if key in self._seen:continue
                preview = _preview(crop)
                if not preview:continue
                self._seen.append(key)
                self._count+=1
                events.append(dict(event="reply",id=self._count,png=preview))
                self._pending.append((self._count,normalized))
        if not events and self._pending and not self._closed:
            events = self._recognize(*self._pending.popleft())
        return [] if self._closed else events

    def close(self):
        with self._lock:
            self._closed=True
            self._frame=None
            reader=self._reader
        if reader is not None:
            threading.Thread(target=reader.close,daemon=True).start()
