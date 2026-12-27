"""Local setup utility. Never called by the remote or its supervisor."""
import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile
import ctypes as c
from ctypes import wintypes as w
import voice_start as mic

SETUP_DIGEST="76522f5e2e432692cf4efb890b23f4e029521850b7ded00442e914887f4a58d0"

def build(folder):
    helper=mic._build(folder)
    source=Path(__file__).with_name("MicSetup.cs").read_bytes().replace(b"\r\n",b"\n")
    if hashlib.sha256(source).hexdigest()!=SETUP_DIGEST:raise ValueError("Setup source changed")
    cs=folder/"MicSetup.cs"
    cs.write_bytes(source)
    exe=folder/"SkydiveMicSetup.exe"
    fw=Path(os.environ["SystemRoot"])/"Microsoft.NET"/"Framework64"/"v4.0.30319"
    subprocess.run([str(fw/"csc.exe"),"/noconfig","/nologo","/target:winexe","/optimize+",
                   "/platform:x64","/reference:"+str(fw/"System.Core.dll"),
                   "/reference:"+str(fw/"Microsoft.CSharp.dll"),"/resource:"+str(helper)+",FixedMic",
                   "/out:"+str(exe),str(cs)],cwd=fw,timeout=20,check=True,creationflags=subprocess.CREATE_NO_WINDOW)
    return exe

def ask(exe,action):
    if action not in ("--install","--remove"):raise ValueError("Invalid setup operation")
    info=mic.ShellInfo()
    info.size=c.sizeof(info)
    info.mask=0x40|0x100
    info.verb="runas"
    info.file=str(exe)
    info.params=action
    info.directory=str(Path(os.environ["SystemRoot"])/"System32")
    info.show=1
    if not mic.shell.ShellExecuteExW(c.byref(info)) or not info.process:
        raise OSError("Windows approval cancelled or unavailable")
    proc=w.HANDLE(info.process)
    try:
        if mic.k.WaitForSingleObject(proc,60000)!=0:raise TimeoutError("Check the PC for setup status")
        code=w.DWORD()
        if not mic.k.GetExitCodeProcess(proc,c.byref(code)):raise OSError("Setup status unavailable")
        return code.value
    finally:mic.k.CloseHandle(proc)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=("check","install","remove"))
    action=parser.parse_args().action
    with tempfile.TemporaryDirectory(prefix="Skydive-Setup-") as folder:
        temp=Path(folder)
        exe=build(temp)
        if action!="remove":
            code=subprocess.run([str(exe),"--check"],cwd=temp,timeout=15,creationflags=subprocess.CREATE_NO_WINDOW).returncode
            if code:raise RuntimeError("Preflight failed. Code "+str(code))
            if action=="check":
                print("Preflight passed. No files installed or task registered.")
                return
        code=ask(exe,"--"+action)
        if code:raise RuntimeError("Setup did not complete. Code "+str(code))
        if action=="install":
            if mic.INSTALLED.read_bytes()!=(temp/"SkydiveMic.exe").read_bytes():
                raise RuntimeError("Installed binary verification failed")
            print("Installed and verified the fixed helper.")
        else:print("Removed the on-demand task and its helper.")

if __name__=="__main__":main()
