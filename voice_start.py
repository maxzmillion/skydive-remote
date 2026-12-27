"""Two guarded Skydive shortcuts. Only the local Tk button can request UAC."""
import asyncio
import ctypes as c
from ctypes import wintypes as w
from dataclasses import replace
import hashlib
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import threading
import time
import uuid
import crash_log

import win_audio as audio
import win_desktop as desk
from capture_status import skydive_capture

SOURCE_DIGEST="64db43b993819ac0d81ee5165188a4e4f6de71a29aeb37f94952cc87e8769cb3"
INSTALLED=Path(os.environ["ProgramFiles"])/"Skydive Remote"/"SkydiveMic.exe"
TASK="Skydive Remote - Mic shortcut"
k=c.WinDLL("kernel32",use_last_error=True)
k.CreateNamedPipeW.argtypes=[w.LPCWSTR,w.DWORD,w.DWORD,w.DWORD,w.DWORD,w.DWORD,w.DWORD,c.c_void_p]
k.CreateNamedPipeW.restype=w.HANDLE
k.GetTickCount64.restype=c.c_ulonglong
k.GetProcessId.argtypes=[w.HANDLE]
k.OpenProcess.restype=w.HANDLE
k.GetProcessId.restype=w.DWORD
shell=c.WinDLL('shell32',use_last_error=True)

class ShellInfo(c.Structure):
    _fields_=[('size',w.DWORD),('mask',w.ULONG),('owner',w.HWND),('verb',w.LPCWSTR),
              ('file',w.LPCWSTR),('params',w.LPCWSTR),('directory',w.LPCWSTR),('show',c.c_int),
              ('instance',w.HINSTANCE),('idlist',c.c_void_p),('cls',w.LPCWSTR),('key',w.HKEY),
              ('hotkey',w.DWORD),('icon',w.HANDLE),('process',w.HANDLE)]

class StartError(Exception):
    """A safe message for the paired phone."""

def _build(folder):
    # No downloads. Compile the reviewed source in a fresh folder at normal privilege.
    source=Path(__file__).with_name("SkydiveMic.cs").read_bytes().replace(b"\r\n",b"\n")
    if hashlib.sha256(source).hexdigest()!=SOURCE_DIGEST:raise ValueError("Source changed")
    cs=folder/"SkydiveMic.cs"
    cs.write_bytes(source)
    exe=folder/"SkydiveMic.exe"
    fw=Path(os.environ["SystemRoot"])/"Microsoft.NET"/"Framework64"/"v4.0.30319"
    subprocess.run([str(fw/"csc.exe"),"/noconfig","/nologo","/target:winexe","/optimize+",
                    "/platform:x64","/reference:"+str(fw/"System.Core.dll"),"/out:"+str(exe),str(cs)],
                   cwd=fw,timeout=15,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                   check=True,creationflags=subprocess.CREATE_NO_WINDOW)
    return exe

def _approve(exe,name,hwnd):
    # Only reached from the local PC panel, never from the WebSocket handler.
    si=ShellInfo()
    si.size=c.sizeof(si)
    si.mask=0x40|0x100  # SEE_MASK_NOCLOSEPROCESS and SEE_MASK_NOASYNC
    si.owner=hwnd
    si.verb="runas"
    si.file=str(exe)
    si.params=f"{os.getpid()} {name}"
    si.directory=str(Path(os.environ["SystemRoot"])/"System32")
    si.show=1
    if not shell.ShellExecuteExW(c.byref(si)) or not si.process:
        raise OSError("Approval cancelled")
    return w.HANDLE(si.process)

def _read(pipe):
    available=w.DWORD()
    if not k.PeekNamedPipe(pipe,None,0,None,c.byref(available),None):
        if c.get_last_error() in (233,536):return None
        raise OSError("Pipe closed")
    if not available.value:return None
    code=c.c_ubyte()
    if not k.ReadFile(pipe,c.byref(code),1,c.byref(available),None) or available.value!=1:
        raise OSError("No reply")
    return code.value

def _installed_process(pid):
    handle=k.OpenProcess(0x1000,False,pid)
    if not handle:raise OSError("Helper unavailable")
    proc=w.HANDLE(handle)
    size=w.DWORD(1024)
    name=c.create_unicode_buffer(size.value)
    if not k.QueryFullProcessImageNameW(proc,0,name,c.byref(size)) or Path(name.value)!=INSTALLED:
        k.CloseHandle(proc)
        raise OSError("Unexpected helper")
    return proc

def _exit_code(proc):
    code=w.DWORD()
    return code.value if k.GetExitCodeProcess(proc,c.byref(code)) else None

def _handshake(pipe,proc):
    for _ in range(250):
        if proc and _exit_code(proc)!=259:break
        # Nowait connection may be pending (536) or already established (535).
        if k.ConnectNamedPipe(pipe,None) or c.get_last_error()==535:
            pid=w.ULONG()
            if not k.GetNamedPipeClientProcessId(pipe,c.byref(pid)):
                time.sleep(.03)
                continue
            if proc and pid.value!=k.GetProcessId(proc):
                raise OSError("Unexpected client")
            for _ in range(100):
                code=_read(pipe)
                if code is not None:
                    if code==0x56:return proc or _installed_process(pid.value)
                    raise OSError("Bad greeting")
                time.sleep(.02)
            break
        time.sleep(.03)
    raise OSError("Helper unavailable")

class Bridge:
    def __init__(self):
        self.lock=threading.RLock()
        self.pipe=None
        self.process=None
        self.folder=None
        self.busy=False
        self.closed=False
        self.starting_until=0.
        self.note="Off"
        self.automatic=False
        self.disabled=False
        self.retry_at=0.
        self.errors=0
    def _dispose(self,pipe,proc,folder):
        if pipe:k.CloseHandle(pipe)
        if proc:
            k.WaitForSingleObject(proc,400)
            k.CloseHandle(proc)
        if folder:shutil.rmtree(folder,ignore_errors=True)
    def _stop(self):
        self._dispose(self.pipe,self.process,self.folder)
        self.pipe=self.process=self.folder=None
        self.note="Off"
    def close(self):
        with self.lock:
            self.closed=True
            self._stop()
    def status(self):
        with self.lock:
            if self.process:
                code=_exit_code(self.process)
                if code!=259:  # STILL_ACTIVE
                    self._stop()
                    crash_log.record("mic-exit",code=code)
            return self.note
    def maintain(self,secured):
        """Automatic recovery only for a paired host on the interactive desktop."""
        with self.lock:
            if self.closed or self.busy:return
            if self.automatic and not secured and self.pipe:self._stop()
            if not secured or self.disabled or self.status()=="Ready":return
            if time.monotonic()<self.retry_at or not INSTALLED.is_file() or not desk.desktop_ready():return
            self.busy=True
            self.note="Connecting"
        threading.Thread(target=self._connect,args=(None,True),daemon=True).start()
    def toggle_local(self,hwnd):
        with self.lock:
            if self.closed or self.busy:return
            if self.pipe:
                self.disabled=True
                self._stop()
                return
            self.disabled=False
            self.busy=True
            self.note="Waiting for Windows"
        threading.Thread(target=self._connect,args=(hwnd,),daemon=True).start()
    def _connect(self,hwnd,automatic=False):
        folder=pipe=proc=None
        note="Could not build helper"
        try:
            if automatic:
                name="Host-"+str(os.getpid())
                note="Auto unavailable"
            else:
                folder=Path(tempfile.mkdtemp(prefix="Skydive-Mic-"))
                exe=_build(folder)
                name=uuid.uuid4().hex
            # One nonblocking, local-only pipe, no second instance or remote access.
            h=k.CreateNamedPipeW("\\\\.\\pipe\\SkydiveMic-"+name,0x80003,0x9,1,64,64,0,None)
            if h==w.HANDLE(-1).value:raise OSError("Pipe failed")
            pipe=w.HANDLE(h)
            if self.closed:return
            if automatic:
                # No arguments from the phone, no credentials and no task editing.
                cmd=Path(os.environ["SystemRoot"])/"System32"/"schtasks.exe"
                subprocess.run([str(cmd),"/Run","/TN",TASK],cwd=cmd.parent,check=True,timeout=8,
                    creationflags=subprocess.CREATE_NO_WINDOW,stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            else:
                note="Approval cancelled"
                proc=_approve(exe,name,hwnd)
                note="Helper unavailable"
            proc=_handshake(pipe,proc)
            with self.lock:
                if self.closed:return
                self.pipe,self.process,self.folder=pipe,proc,folder
                self.automatic=automatic
                self.errors=0
                pipe=proc=folder=None
                note="Ready"
        except (OSError,ValueError,subprocess.SubprocessError) as exc:
            if automatic:crash_log.record("mic-connect",exc)
        finally:
            self._dispose(pipe,proc,folder)
            with self.lock:
                self.note=note
                self.busy=False
                if automatic:
                    from supervisor import log_event
                    if note!="Ready":
                        self.errors=min(self.errors+1,5)
                        self.retry_at=time.monotonic()+min(60,2**self.errors)
                    log_event("mic-ready" if note=="Ready" else "mic-unavailable")
    async def press(self,state,*,stopping=False):
        if stopping and state.phase=="inline":
            if await asyncio.to_thread(skydive_capture,state.pid) is not True:raise StartError(STOP_CHECK)
        with self.lock:
            pipe=self.pipe
            if not pipe:raise StartError(STOP_OFF if stopping else UNAVAILABLE)
            if not stopping and (audio.default_mic_is_cable() is not True or audio.default_playback_is_cable() is not False):
                raise StartError("Check CABLE Output and Windows speaker settings on the PC.")
            if not desk.desktop_ready():raise StartError("Unlock the PC first.")
            current=desk.toolbar()
            op=2 if stopping else 1
            if stopping:
                phase="idle" if state.phase=="inline" else "active"
                if (state.phase not in ("active","inline") or not state.handle or current.phase!=phase or
                    (current.pid,current.handle)!=(state.pid,state.handle)):raise StartError(STOP_FOCUS)
            elif current!=state or current.phase!='idle' or not current.focused:
                raise StartError(FOCUS)
            # Only local observations go to the helper. No phone-supplied handles or keys.
            while _read(pipe) is not None:pass
            request=struct.pack("<BQQ",op,k.GetTickCount64(),current.handle if stopping else 0)
            written=w.DWORD()
            if not k.WriteFile(pipe,request,len(request),c.byref(written),None) or written.value!=len(request):
                raise StartError(STOP_OFF if stopping else UNAVAILABLE)
            if not stopping:self.starting_until=time.monotonic()+4
        for _ in range(60):
            await asyncio.sleep(.02)
            with self.lock:
                if self.pipe is not pipe:raise StartError(STOP_OFF if stopping else UNAVAILABLE)
                code=_read(pipe)
            # A cancelled Ctrl+D may have left its acknowledgment pending.
            if code is None or code>>4!=op:continue
            code &= 15
            if code==0:return
            if stopping:raise StartError(STOP_FOCUS if code==2 else STOP_CHECK)
            raise StartError(FOCUS if code==2 else "Shortcut blocked. Check the PC toolbar and release any held keys.")
        raise StartError("No reply from the shortcut helper. Check Skydive before trying again.")

bridge=Bridge()
FOCUS="Skydive needs focus. Tap Open Skydive, wait for the blue outline, then try again."
UNAVAILABLE="On the PC, enable the mic shortcut. Or turn off Auto-start Skydive and use Stream Deck."
STOP_OFF="The PC mic shortcut is off. Use Skydive’s square on the PC to end the task."
STOP_FOCUS="Skydive lost focus. Tap Open Skydive, then Stop, or press the square on the PC."
STOP_CHECK="Check Skydive on the PC. If still listening, press its square."
SETUP="Set Up Skydive is open on the PC. Complete setup there before using Tap to talk."
NO_CAPTURE="Skydive opened but the PC mic was not confirmed. If you see Retry, tap Stop, then try Tap to talk again."

async def _observe():
    state=desk.toolbar()
    if state.phase=="idle":
        # The same 358x103 window can show either Control computer or
        # Talk or type. Active capture is the distinguishing signal on this PC.
        capture=await asyncio.to_thread(skydive_capture,state.pid)
        if capture is True:return replace(state,phase="inline")
        if capture is None:return replace(state,phase="unknown")
    return state

async def _listening(state):
    """A task with Retry still owns a Stop square. Only route to a live mic."""
    if state.phase=="setup":raise StartError(SETUP)
    if state.phase=="inline":return True  # _observe verified capture.
    if state.phase!="active":return False
    # Give the task time to initialize audio, without sending another shortcut.
    # Keep Stop independent so it can dismiss even a failed task.
    for attempt in range(20):
        if attempt:
            await asyncio.sleep(.12)
            if not desk.desktop_ready():raise StartError("Unlock the PC first.")
        capture=await asyncio.to_thread(skydive_capture,state.pid)
        current=desk.toolbar()
        if current.phase=="setup":raise StartError(SETUP)
        if (current.phase,current.pid,current.handle)!=("active",state.pid,state.handle):
            raise StartError("Skydive changed tasks. Check the PC before trying again.")
        if capture is True:
            if not desk.desktop_ready():raise StartError("Unlock the PC first.")
            return True
    raise StartError(NO_CAPTURE)

async def start():
    if not desk.desktop_ready():raise StartError("Unlock the PC first.")
    state=await _observe()
    if await _listening(state):return "active"
    if bridge.status()!="Ready":raise StartError(UNAVAILABLE)
    if state.phase=="closed" or (state.phase=="idle" and not state.focused):
        desk.open_skydive()
    if state.phase=="closed":
        # Only a missing app gets extra time. Preserve the short focus
        # check before any keypress. Stop and locking can cancel the wait.
        for _ in range(120):
            await asyncio.sleep(.2)
            if not desk.desktop_ready():raise StartError("Unlock the PC first.")
            if desk.toolbar().phase!="closed":break
        else:raise StartError("Skydive did not open. Check ChatGPT sign-in on the PC.")
    last=None
    for _ in range(35):
        await asyncio.sleep(.12)
        if not desk.desktop_ready():raise StartError("Unlock the PC first.")
        state=await _observe()
        if await _listening(state):return "active"
        if state.phase=="idle" and state.focused and state==last:break
        last=state
    else:raise StartError(FOCUS)
    await bridge.press(state)
    for _ in range(25):
        await asyncio.sleep(.12)
        if not desk.desktop_ready():raise StartError("Unlock the PC first.")
        after=await _observe()
        if after.phase=="setup":raise StartError(SETUP)
        if after.pid==state.pid and await _listening(after):
            bridge.starting_until=0.
            return "started"
    raise StartError("No Skydive session detected. Check the toolbar. For manual audio, turn off Auto-start Skydive.")

async def stop():
    """End a single observed task and wait for a stable idle toolbar.

    No audio device or mic permission is required to stop. A missing toolbar is
    ambiguous, so neither a successful key send nor a lost window confirms stop.
    """
    deadline=time.monotonic()+7.6
    target=None
    sent=False
    idle=None
    samples=0
    error=None
    for _ in range(76):
        now=time.monotonic()
        if now>=deadline:break
        if not desk.desktop_ready():raise StartError("Windows is locked. Check Skydive on the PC.")
        state=await _observe()
        if state.phase in ("active","inline") and state.handle:
            idle=None
            samples=0
            if target is None:
                target=(state.pid,state.handle,state.phase)
                bridge.starting_until=0.
                await asyncio.sleep(.10)
                continue
            elif target[0]!=state.pid or (target[2]==state.phase and target[1]!=state.handle):
                raise StartError("The Skydive task changed. Check the PC before tapping Stop again.")
            elif not sent and target[2]!=state.phase:
                # Expanding the toolbar can create a task window for the same recording.
                target=(state.pid,state.handle,state.phase)
            if not sent:
                if bridge.status()!="Ready":raise StartError(STOP_OFF)
                # The helper can activate only a verified Stop square. Its keyboard
                # fallback requires Skydive to own the foreground before each key.
                sent=True
                try:await bridge.press(state,stopping=True)
                except (StartError,OSError) as exc:
                    error=exc if isinstance(exc,StartError) else StartError(STOP_CHECK)
        elif state.phase=="idle" and state.handle and state.pid and now>=bridge.starting_until:
            if target and state.pid!=target[0]:raise StartError(STOP_CHECK)
            observed=(state.pid,state.handle)
            samples=samples+1 if idle==observed else 1
            idle=observed
            if samples>=5:
                if desk.desktop_ready():
                    final=desk.toolbar()
                    if final.phase=="idle" and (final.pid,final.handle)==idle:
                        return "stopped" if target else "idle"
                samples=0
                error=StartError("Windows could not confirm that Skydive released its mic. Check the PC.")
        else:
            idle=None
            samples=0
        await asyncio.sleep(.10)
    if error:raise error
    raise StartError(STOP_CHECK)
