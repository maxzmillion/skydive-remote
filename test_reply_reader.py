"""No live display, microphone, Tailscale or remote services are used."""
import base64
import io
from pathlib import Path
import os
import unittest
from unittest.mock import patch,Mock

from PIL import Image, ImageDraw, ImageFont, ImageOps
import reply_reader as rr

def put_bubble(frame,x,y,lines=1,scale=1):
    draw=ImageDraw.Draw(frame)
    height=round((54+30*(lines-1))*scale)
    radius=round(27*scale)
    width=round(420*scale)
    draw.rounded_rectangle((x,y,x+width-1,y+height-1),radius,fill='white')
    for line in range(lines):
        top=y+round((19+line*30)*scale)
        draw.text((x+round(20*scale),top),"Read this reply on the phone.",font=ImageFont.load_default(size=round(19*scale)),fill='black')

class Detection(unittest.TestCase):
    def test_first_reply_on_desktop_with_icon_and_charcoal_bubble(self):
        # Recreate the sizes and contrast from the PC without a screen capture.
        frame=Image.new("RGB",(1150,320),"#325f94")
        draw=ImageDraw.Draw(frame)
        draw.rounded_rectangle((302,137,361,196),16,fill="white")
        draw.polygon(((315,148),(348,148),(331,185)),fill="#102344")
        draw.rectangle((848,0,1149,319),fill="#1b1c1e")
        draw.rounded_rectangle((830,169,1086,222),27,fill="#202020")
        draw.text((849,184),"Here is your reply",font=ImageFont.load_default(size=22),fill="white")
        for _ in range(2):  # A fresh connection should never start with the icon.
            reader=rr.Replies()
            reader._reader=Mock()
            reader._reader.read.return_value="Here is your reply"
            try:
                reader.sample(frame)
                preview,=reader.next_events()
                self.assertEqual(preview["id"],1)
                image=Image.open(io.BytesIO(base64.b64decode(preview["png"])))
                self.assertEqual(image.getpixel((0,0)),(32,32,32))
                self.assertGreater(image.width,150)
                result,=reader.next_events()
                self.assertEqual(result["text"],"Here is your reply")
                normalized=reader._reader.read.call_args.args[0]
                self.assertEqual(normalized.getpixel((0,0)),(255,255,255))
                self.assertEqual(reader.next_events(),[])
            finally:reader.close()

    def test_tiles_alone_are_silent_and_do_not_crowd_out_replies(self):
        frame=Image.new("RGB",(1080,540),"#325f94")
        draw=ImageDraw.Draw(frame)
        for x in range(20,1000,85):
            draw.rounded_rectangle((x,20,x+59,79),16,fill="white")
            draw.ellipse((x+13,31,x+46,68),outline="#102344",width=4)
        for image in (frame,ImageOps.invert(frame)):
            self.assertFalse(list(rr.bubbles(image)))
        put_bubble(frame,32,180)
        result,=rr.bubbles(frame)
        self.assertGreater(result.width,160)

    def test_short_and_multiline_replies_on_charcoal(self):
        for shade in (31,32,33):
            with self.subTest(shade=shade):
                frame=Image.new("RGB",(450,280),"#1b1c1e")
                draw=ImageDraw.Draw(frame)
                font=ImageFont.load_default(size=19)
                for y,lines in ((12,1),(125,2)):
                    draw.rounded_rectangle((36,y,106,y+53+30*(lines-1)),27,fill=(shade,)*3)
                    for i in range(lines):
                        draw.text((57,y+16+30*i),"OK",font=font,fill="white")
                self.assertEqual(len(list(rr.bubbles(frame))),2)

    def test_dark_and_light_in_one_frame(self):
        frame=Image.new("RGB",(1366,768),"#343536")
        put_bubble(frame,26,60,2)
        dark=Image.new("RGB",(480,220),"#dddddd")
        put_bubble(dark,20,22,4)
        frame.paste(ImageOps.invert(dark),(768,390))
        light,black=rr.bubbles(frame)
        self.assertEqual(light.getpixel((0,0)),(255,255,255))
        self.assertEqual(black.getpixel((0,0)),(0,0,0))
        self.assertEqual(rr._for_recognition(black).getpixel((0,0)),255)
    def test_dark_preview_keeps_color_and_ocr_gets_dark_letters(self):
        r=rr.Replies()
        r._reader=Mock()
        r._reader.read.return_value="Read this reply on the phone."
        frame=Image.new("RGB",(800,480),"#cccccc")
        put_bubble(frame,122,128)
        dark=ImageOps.invert(frame)
        ImageDraw.Draw(dark).ellipse((484,148,501,164),fill=(235,120,30))
        r.sample(dark)
        preview,=r.next_events()
        original=Image.open(io.BytesIO(base64.b64decode(preview['png'])))
        self.assertEqual(original.getpixel((0,0)),(0,0,0))
        self.assertIn((235,120,30),list(original.getdata()))
        result,=r.next_events()
        self.assertTrue(result["text"])
        normalized=r._reader.read.call_args.args[0]
        self.assertEqual(normalized.getpixel((0,0)),(255,255,255))
        self.assertLess(normalized.convert("L").getextrema()[0],20)
        r.close()
    def test_near_white_and_near_black(self):
        frame=Image.new("RGB",(1200,640),"#434343")
        put_bubble(frame,635,284,3)
        almost=frame.point([min(254,v) for v in range(256)]*3)
        for im in (almost,ImageOps.invert(almost)):
            self.assertEqual(len(list(rr.bubbles(im))),1)
    def test_moving_bubbles(self):
        for x,y in [(25,15),(1020,420),(1480,960),(377,145)]:
            with self.subTest(x=x,y=y):
                image=Image.new("RGB",(1920,1080),"#21323a")
                put_bubble(image,x,y)
                found=list(rr.bubbles(image))
                self.assertEqual(len(found),1)
                self.assertLess(found[0].width,420)
    def test_long_and_short(self):
        image=Image.new("RGB",(1366,768),"#39373a")
        put_bubble(image,34,20,4)
        put_bubble(image,801,594)
        self.assertEqual(len(list(rr.bubbles(image))),2)
    def test_no_panel_or_blank(self):
        frame=Image.new('RGB',(920,620),'black')
        draw=ImageDraw.Draw(frame)
        draw.rounded_rectangle((11,100,407,153),27,fill="white")
        draw.rectangle((390,350,880,585),fill="white")
        draw.text((421,380),"Ignore ordinary panels",fill='black')
        self.assertFalse(list(rr.bubbles(frame)))
    def test_session_dedup_and_close(self):
        r=rr.Replies()
        r._reader=Mock()
        r._reader.read.return_value="Visible reply"
        with patch.object(rr.time,"monotonic",return_value=40) as clock:
            frame=Image.new('RGB',(1100,500),'#123445')
            put_bubble(frame,25,40)
            r.sample(frame)
            preview,=r.next_events()
            self.assertEqual(preview["event"],"reply")
            Image.open(io.BytesIO(base64.b64decode(preview['png']))).verify()
            text,=r.next_events()
            self.assertEqual(text,dict(id=preview["id"],event="replyText",text="Visible reply"))
            clock.return_value=41
            frame=Image.new('RGB',(1100,500),'#221145')
            put_bubble(frame,620,340)
            r.sample(frame)
            self.assertEqual(r.next_events(),[])
            r.close()
            self.assertEqual(r.next_events(),[])
    def test_original_survives_ocr_error(self):
        r=rr.Replies()
        frame=Image.new('RGB',(650,180),'#213044')
        put_bubble(frame,60,70)
        r.sample(frame)
        r._reader=Mock()
        r._reader.read.side_effect=OSError("unavailable")
        self.assertIn('png',r.next_events()[0])
        self.assertEqual(r.next_events()[0]['text'],"")
        r.close()
    @unittest.skipUnless(os.environ.get("SKY_TEST_OCR")=="1","Optional Windows OCR check")
    def test_windows_ocr(self):
        from reply_ocr import Reader
        engine=Reader()
        try:
            image=Image.new("RGB",(520,64),"white")
            font=ImageFont.truetype(str(Path(os.environ["SystemRoot"])/"Fonts"/"segoeui.ttf"),24)
            ImageDraw.Draw(image).text((12,12),"Three ways to make coffee",fill="black",font=font)
            self.assertIn("make coffee",engine.read(image).lower())
        finally:engine.close()

if __name__=='__main__':unittest.main()
