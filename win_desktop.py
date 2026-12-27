"""Primary desktop viewer and bounded controls for an interactive Windows user."""
import ctypes as c, io, math, os, subprocess, time
from ctypes import wintypes as w
from dataclasses import dataclass
from PIL import ImageGrab,Image,ImageDraw
u=c.WinDLL('user32',use_last_error=True)
u.OpenInputDesktop.argtypes=[w.DWORD,w.BOOL,w.DWORD]
u.OpenInputDesktop.restype=w.HANDLE
u.CloseDesktop.argtypes=[w.HANDLE]
u.GetUserObjectInformationW.argtypes=[w.HANDLE,c.c_int,c.c_void_p,w.DWORD,c.POINTER(w.DWORD)]
try: u.SetProcessDpiAwarenessContext(c.c_void_p(-4))
except AttributeError:u.SetProcessDPIAware()
def desktop_ready():
    hd=u.OpenInputDesktop(0,False,1)
    if not hd:return False
    try:
        name=c.create_unicode_buffer(260)
        cb=w.DWORD()
        return bool(u.GetUserObjectInformationW(hd,2,name,c.sizeof(name),c.byref(cb)) and name.value.lower()=="default")
    finally:u.CloseDesktop(hd)
def guard():
    if not desktop_ready(): raise OSError('Windows desktop unavailable')
def capture(width,quality=62,sample=None):
    guard()
    im=ImageGrab.grab(include_layered_windows=True)
    if sample is not None:
        try:
            if reply_layer(im.size) and desktop_ready():sample(im)
        except Exception:
            pass  # The optional reader cannot interrupt the live view or Stop.
    if im.width>width:im=im.resize((width,round(im.height*width/im.width)),Image.Resampling.BILINEAR)
    pt=w.POINT()
    if u.GetCursorPos(c.byref(pt)):
        x=round(pt.x*im.width/u.GetSystemMetrics(0));y=round(pt.y*im.height/u.GetSystemMetrics(1))
        ImageDraw.Draw(im).ellipse((x-5,y-5,x+5,y+5),fill='#8effd3',outline='#07151a',width=2)
    buf=io.BytesIO()
    im.save(buf,'JPEG',quality=quality)
    guard()
    return buf.getvalue()
class Mouse(c.Structure):
    _fields_=[('x',w.LONG),('y',w.LONG),('data',w.DWORD),('flags',w.DWORD),('time',w.DWORD),('extra',c.c_size_t)]
class Kbd(c.Structure):
    _fields_=[('vk',w.WORD),('scan',w.WORD),('flags',w.DWORD),('time',w.DWORD),('extra',c.c_size_t)]
class Value(c.Union):
    _fields_=[('m',Mouse),('k',Kbd)]
class Input(c.Structure):
    _fields_=[('type',w.DWORD),('data',Value)]
def send(batch):
    guard()
    if any(u.GetAsyncKeyState(i)&0x8000 for i in (16,17,18,91,92)): raise OSError('Modifier held')
    if u.SendInput(len(batch),(Input*len(batch))(*batch),c.sizeof(Input))!=len(batch): raise OSError('Input unavailable')
def move(x,y):
    if not all(type(i) in (int,float) and math.isfinite(i) and 0<=i<=1 for i in (x,y)):raise ValueError()
    return Input(0,Value(m=Mouse(round(65535*x),round(65535*y),0,0x8001)))
def click(x,y):
    send([move(x,y),Input(0,Value(m=Mouse(0,0,0,2))),Input(0,Value(m=Mouse(0,0,0,4)))])
def right_click(x,y):
    send([move(x,y),Input(0,Value(m=Mouse(0,0,0,8))),Input(0,Value(m=Mouse(0,0,0,16)))])
def drag_start(x,y):
    if u.GetAsyncKeyState(1)&0x8000:raise OSError('Left button already held')
    send([move(x,y),Input(0,Value(m=Mouse(0,0,0,2)))])
def drag_move(x,y):
    send([move(x,y)])
def drag_release():
    # Never leave a remote-owned left button down just because a modifier
    # appeared during a drag. Do not inject into a locked desktop.
    guard()
    batch=(Input*1)(Input(0,Value(m=Mouse(0,0,0,4))))
    if u.SendInput(1,batch,c.sizeof(Input))!=1:raise OSError('Release unavailable')
def scroll(x,y,steps,axis="vertical"):
    if type(steps)!=int or not 1<=abs(steps)<=6:raise ValueError()
    if axis not in ("vertical","horizontal"):raise ValueError()
    send([move(x,y),Input(0,Value(m=Mouse(0,0,steps*120,0x800 if axis=="vertical" else 0x1000)))])
def kb(vk,flags=0,ch=0):
    return Input(1,Value(k=Kbd(vk,ch,flags)))
_last_open=-100.
def open_skydive():
    """The registered Skydive app starts ChatGPT.exe --open-skydive."""
    global _last_open
    guard()
    # Share a cold launch during sign-in. Reactivating an existing toolbar
    # for focus is always allowed.
    now=time.monotonic()
    if now-_last_open<10 and toolbar().phase=="closed":return
    subprocess.Popen([os.path.join(os.environ['SystemRoot'],'explorer.exe'),
                      r'shell:AppsFolder\OpenAI.Codex_2p2nqsd0c76g0!Skydive'])
    _last_open=now

kernel=c.WinDLL('kernel32',use_last_error=True)
kernel.OpenProcess.restype=w.HANDLE
u.GetForegroundWindow.restype=w.HWND
_enum=c.WINFUNCTYPE(w.BOOL,w.HWND,w.LPARAM)

def _is_skydive(pid):
    handle=w.HANDLE(kernel.OpenProcess(0x1000,False,pid))
    if not handle:return False
    try:
        size=w.DWORD(512)
        name=c.create_unicode_buffer(size.value)
        if kernel.GetPackageFamilyName(handle,c.byref(size),name)!=0 or name.value!='OpenAI.Codex_2p2nqsd0c76g0':return False
        size.value=512
        return bool(kernel.QueryFullProcessImageNameW(handle,0,name,c.byref(size)) and
                    os.path.basename(name.value).casefold()=='skydive.exe')
    finally:kernel.CloseHandle(handle)

@dataclass(frozen=True)
class Toolbar:
    phase:str='closed'
    focused:bool=False
    rect:tuple=()
    pid:int=0
    handle:int=0

def _classify(windows,fg,width,height):
    if not windows:return Toolbar()
    pids={row[0] for row in windows}
    if len(pids)!=1:return Toolbar('unknown')
    pid=pids.pop()
    if any(kind=="Set Up Skydive" for _,_,kind,_ in windows):
        return Toolbar("setup",pid=pid)
    main=[h for _,h,kind,r in windows if kind=='Skydive']
    tasks=[h for _,h,kind,r in windows if kind=='Skydive task']
    # Ignore the transparent, display-sized layer, including when it comes first.
    small=[r for _,_,kind,r in windows if kind=='overlay' and
           0<r[2]-r[0]<width*.88 and 0<r[3]-r[1]<height*.6 and
           0<=(r[0]+r[2])/2<width and 0<=(r[1]+r[3])/2<height]
    bars=[r for r in small if 3.28<=(r[2]-r[0])/(r[3]-r[1])<=3.68]
    if len(tasks)>1:return Toolbar('unknown')
    if tasks:
        badge=next((r for r in small if 1.3<(r[2]-r[0])/(r[3]-r[1])<3),None)
        return Toolbar('active',fg in main+tasks,badge or (small[0] if small else ()),pid,tasks[0])
    if len(bars)==len(small)==len(main)==1:
        return Toolbar('idle',fg==main[0],bars[0],pid,main[0])
    return Toolbar('unknown',False,bars[0] if bars else (),pid)

def _skydive_windows():
    rows=[]
    verified={}
    @_enum
    def each(hwnd,_):
        h=w.HWND(hwnd)
        if not u.IsWindowVisible(h) or u.IsIconic(h):return True
        buf=c.create_unicode_buffer(100)
        u.GetClassNameW(h,buf,len(buf))
        if buf.value=='OpenAI.Skydive.Overlay':kind='overlay'
        elif buf.value=='WinUIDesktopWin32WindowClass':
            u.GetWindowTextW(h,buf,len(buf))
            if buf.value not in ('Skydive','Skydive task','Set Up Skydive'):return True
            kind=buf.value
        else:return True
        pid=w.DWORD()
        u.GetWindowThreadProcessId(h,c.byref(pid))
        if pid.value not in verified:verified[pid.value]=_is_skydive(pid.value)
        if not verified[pid.value]:return True
        r=w.RECT()
        if u.GetWindowRect(h,c.byref(r)):
            rows.append((pid.value,hwnd,kind,(r.left,r.top,r.right,r.bottom)))
        return True
    if not u.EnumWindows(each,0):return None
    return rows

def reply_layer(size):
    """Only consider replies when the verified app has a display-sized overlay."""
    rows=_skydive_windows() or []
    width,height=size
    main={pid for pid,_,kind,_ in rows if kind in ("Skydive","Skydive task")}
    return any(pid in main and kind=="overlay" and l<=0 and t<=0 and r>=width and b>=height
               for pid,_,kind,(l,t,r,b) in rows)

def toolbar():
    rows=_skydive_windows()
    if rows is None:return Toolbar('unknown')
    return _classify(rows,u.GetForegroundWindow(),u.GetSystemMetrics(0),u.GetSystemMetrics(1))

def skydive_visible():
    return bool(toolbar().rect)

def skydive_view(state=None):
    """Compute view centers, never click a screen coordinate."""
    if state is None:state=toolbar()
    if not state.rect:return None
    rect=w.RECT(*state.rect)
    width,height=u.GetSystemMetrics(0),u.GetSystemMetrics(1)
    rw,rh=rect.right-rect.left,rect.bottom-rect.top
    if min(rw,rh,width,height)<=0:return None
    # PC idle toolbar including its transparent border is 358 by 103 px.
    # The mic sits 52 px in from the right edge, 51 px from the top.
    cx=(rect.left+rect.right)/2
    y=rect.top+rh*51/103
    mic=rect.right-rh*52/103 if 2.4*rh<=rw<=6*rh else cx
    if not (0<=cx<width and 0<=mic<width and 0<=y<height):return None
    return {'cx':cx/width,'mic':mic/width,'y':y/height}

def key(name):
    k={'enter':13,'esc':27,'tab':9,'backspace':8,'left':37,'up':38,'right':39,'down':40}[name]
    f=int(k>=37)
    send([kb(k,f),kb(k,f|2)])
def type_text(text):
    if type(text)!=str or not text.isprintable() or not 1<=len(text)<=256:raise ValueError()
    send([kb(0,f,unit) for unit in memoryview(text.encode('utf-16le')).cast('H') for f in (4,6)])
