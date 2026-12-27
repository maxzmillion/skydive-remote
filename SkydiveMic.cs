// Interactive Windows helper. No network, arbitrary input or command interpreter.
// Two fixed operations. Start on the idle toolbar, or stop a specific active task.
using System;
using System.IO;
using System.IO.Pipes;
using System.Security.Principal;
using System.Runtime.InteropServices;
using System.Threading;
using System.Text;
using Microsoft.Win32.SafeHandles;

internal static class SkydiveMic {
    const string Family = "OpenAI.Codex_2p2nqsd0c76g0";
    const string MainClass = "WinUIDesktopWin32WindowClass";
    [StructLayout(LayoutKind.Sequential)] struct Rect { public int left,top,right,bottom; }
    // Compiled only for x64. INPUT is 40 bytes, with the KEYBDINPUT union at byte 8.
    [StructLayout(LayoutKind.Explicit, Size=40)]
    struct Input {
        [FieldOffset(0)] public uint type;
        [FieldOffset(8)] public ushort vk;
        [FieldOffset(10)] public ushort scan;
        [FieldOffset(12)] public uint flags;
    }
    delegate bool Each(IntPtr hwnd,IntPtr data);
    [DllImport("user32.dll")] static extern bool EnumWindows(Each cb,IntPtr ignored);
    [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr h);
    [DllImport("user32.dll")] static extern bool IsIconic(IntPtr h);
    [DllImport("user32.dll")] static extern bool GetWindowRect(IntPtr h,out Rect r);
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr h,out uint id);
    [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] static extern bool SetProcessDpiAwarenessContext(IntPtr value);
    [DllImport("user32.dll")] static extern uint GetDpiForWindow(IntPtr h);
    [DllImport("user32.dll")] static extern int GetSystemMetrics(int index);
    [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern int GetClassName(IntPtr h,StringBuilder s,int n);
    [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern int GetWindowText(IntPtr h,StringBuilder s,int n);
    [DllImport("user32.dll")] static extern short GetAsyncKeyState(int key);
    [StructLayout(LayoutKind.Sequential)] struct Point { public int x,y; }
    [StructLayout(LayoutKind.Explicit,Size=40)]
    struct MouseInput {
        [FieldOffset(0)] public uint type;
        [FieldOffset(20)] public uint flags;
    }
    [DllImport("user32.dll",EntryPoint="SendInput")] static extern uint MouseInputs(uint count,MouseInput[] batch,int bytes);
    [DllImport("user32.dll")] static extern IntPtr WindowFromPoint(Point p);
    [DllImport("user32.dll")] static extern IntPtr GetAncestor(IntPtr hwnd,uint kind);
    [DllImport("user32.dll")] static extern bool GetCursorPos(out Point p);
    [DllImport("user32.dll")] static extern bool SetCursorPos(int x,int y);
    [DllImport("user32.dll")] static extern IntPtr GetDC(IntPtr hwnd);
    [DllImport("user32.dll")] static extern int ReleaseDC(IntPtr hwnd,IntPtr dc);
    [DllImport("gdi32.dll")] static extern IntPtr CreateCompatibleDC(IntPtr dc);
    [DllImport("gdi32.dll")] static extern IntPtr CreateCompatibleBitmap(IntPtr dc,int w,int h);
    [DllImport("gdi32.dll")] static extern IntPtr SelectObject(IntPtr dc,IntPtr bitmap);
    [DllImport("gdi32.dll")] static extern bool DeleteObject(IntPtr obj);
    [DllImport("gdi32.dll")] static extern bool DeleteDC(IntPtr dc);
    [DllImport("gdi32.dll")] static extern bool BitBlt(IntPtr dest,int x,int y,int w,int h,IntPtr src,int sx,int sy,uint flags);
    [DllImport("gdi32.dll")] static extern uint GetPixel(IntPtr dc,int x,int y);
    [DllImport("user32.dll")] static extern uint SendInput(uint n,Input[] inputs,int size);
    [DllImport("user32.dll")] static extern IntPtr OpenInputDesktop(uint flags,bool inherit,uint access);
    [DllImport("user32.dll")] static extern bool CloseDesktop(IntPtr h);
    [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern bool GetUserObjectInformation(IntPtr h,int index,StringBuilder s,int bytes,out int used);
    [DllImport("kernel32.dll")] static extern IntPtr OpenProcess(uint access,bool inherit,uint pid);
    [DllImport("kernel32.dll")] static extern bool CloseHandle(IntPtr h);
    [DllImport("kernel32.dll",CharSet=CharSet.Unicode)] static extern bool QueryFullProcessImageName(IntPtr h,int flags,StringBuilder s,ref int n);
    [DllImport("kernel32.dll",CharSet=CharSet.Unicode,ExactSpelling=true)] static extern int GetPackageFamilyName(IntPtr h,ref int n,StringBuilder s);
    [DllImport("kernel32.dll")] static extern ulong GetTickCount64();
    [DllImport("kernel32.dll")] static extern bool GetNamedPipeServerProcessId(SafePipeHandle pipe,out uint id);
    static bool DefaultDesktop() {
        IntPtr h=OpenInputDesktop(0,false,1);
        if(h==IntPtr.Zero) return false;
        try {
            var s=new StringBuilder(128);
            int used;
            return GetUserObjectInformation(h,2,s,256,out used) &&
                String.Equals(s.ToString(),"Default",StringComparison.OrdinalIgnoreCase);
        } finally { CloseDesktop(h); }
    }
    static bool SkydiveImage(uint pid) {
        var h=OpenProcess(0x1000,false,pid);
        if(h==IntPtr.Zero) return false;
        try {
            var s=new StringBuilder(512);
            int n=512;
            if(GetPackageFamilyName(h,ref n,s)!=0 || s.ToString()!=Family) return false;
            n=512;
            return QueryFullProcessImageName(h,0,s,ref n) &&
                s.ToString().EndsWith(@"\app\resources\skydive\Skydive.exe",StringComparison.OrdinalIgnoreCase);
        } finally { CloseHandle(h); }
    }
    static bool Idle(IntPtr target) {
        uint pid;
        if(target==IntPtr.Zero || !IsWindowVisible(target) || IsIconic(target) ||
           GetWindowThreadProcessId(target,out pid)==0 || !SkydiveImage(pid)) return false;
        var s=new StringBuilder(160);
        if(GetClassName(target,s,160)==0 || s.ToString()!=MainClass ||
           GetWindowText(target,s,160)==0 || s.ToString()!="Skydive") return false;
        int count=0;
        int w=GetSystemMetrics(0),h=GetSystemMetrics(1);
        return EnumWindows(delegate(IntPtr other,IntPtr _){
            uint owner;
            if(GetWindowThreadProcessId(other,out owner)==0 || owner!=pid ||
               !IsWindowVisible(other) || IsIconic(other) || other==target) return true;
            if(GetClassName(other,s,160)==0) return false;
            if(s.ToString()==MainClass) {
                GetWindowText(other,s,160);
                if(s.ToString()=="Skydive task" || s.ToString()=="Skydive") return false;
            } else if(s.ToString()=="OpenAI.Skydive.Overlay") {
                Rect r;
                if(!GetWindowRect(other,out r)) return false;
                int dx=r.right-r.left,dy=r.bottom-r.top;
                if(dx>=w && dy>=h) return true;
                double dpi=GetDpiForWindow(target)/96.0;
                if(Math.Abs(dx-286*dpi)>9*dpi || Math.Abs(dy-82*dpi)>6*dpi ||
                   r.right<=0 || r.left>=w || r.bottom<=0 || r.top>=h) return false;
                count++;
            }
            return true;
        },IntPtr.Zero) && count==1;
    }
    static Input Key(ushort key,bool up) {
        return new Input { type=1,vk=key,scan=(ushort)(key==17?29:key==27?1:32),flags=up?2u:0u };
    }
    static ulong lastPress;
    static byte TryMic(ulong tick) {
        // A suspended host or an old queued write must never trigger the shortcut later.
        if(GetTickCount64()-tick>250 || GetTickCount64()-lastPress<2000) return 1;
        var target=GetForegroundWindow();
        if(!Idle(target)) return 2;
        var down=new Input[]{Key(17,false),Key(68,false)};
        var up=new Input[]{Key(68,true),Key(17,true)};
        if(!DefaultDesktop()) return 3;
        foreach(int key in new int[]{1,2,16,17,18,68,91,92}) if(GetAsyncKeyState(key)<0) return 3;
        lastPress=GetTickCount64();
        if(lastPress-tick>250 || GetForegroundWindow()!=target) return 3;
        uint sent=SendInput(2,down,40);
        if(sent==0) return 4;
        try { if(sent==2) Thread.Sleep(100); }
        finally {
            if(sent==1) SendInput(1,new Input[]{up[1]},40);
            else if(SendInput(2,up,40)!=2) SendInput(2,up,40);
        }
        return sent==2?(byte)0:(byte)4;
    }
    static bool NamedWindow(IntPtr h, uint pid, bool onlyTask) {
        uint owner;
        if(h==IntPtr.Zero || !IsWindowVisible(h) || IsIconic(h) ||
           GetWindowThreadProcessId(h,out owner)==0 || owner!=pid) return false;
        var s=new StringBuilder(160);
        if(GetClassName(h,s,160)==0 || s.ToString()!=MainClass ||
           GetWindowText(h,s,160)==0) return false;
        return s.ToString()=="Skydive task" || (!onlyTask && s.ToString()=="Skydive");
    }
    static bool CanStop(IntPtr task,uint pid,IntPtr foreground) {
        if(!DefaultDesktop() || !SkydiveImage(pid) || !NamedWindow(foreground,pid,false)) return false;
        // The host checks Windows audio for the inline "Talk or type" state.
        // That view has no task window. Its exact toolbar must be in front.
        if(!NamedWindow(task,pid,true) && (task!=foreground || !Idle(task))) return false;
        foreach(int key in new int[]{1,2,16,17,18,27,68,91,92}) if(GetAsyncKeyState(key)<0) return false;
        return GetForegroundWindow()==foreground;
    }
    static int Light(IntPtr dc,int x,int y) {
        uint pixel=GetPixel(dc,x,y);
        if(pixel==0xffffffff) return 127;
        return (int)((pixel&255)+((pixel>>8)&255)+((pixel>>16)&255))/3;
    }
    // Only inspect a small local patch around Skydive's known Stop control.
    // Require the solid center, contrasting circle and the darker exterior.
    static bool Square(Point p,int radius) {
        if(radius<7 || radius>32) return false;
        IntPtr screen=GetDC(IntPtr.Zero);
        if(screen==IntPtr.Zero) return false;
        int c=radius+2,side=2*c+1;
        IntPtr copy=CreateCompatibleDC(screen),bmp=CreateCompatibleBitmap(screen,side,side),old=IntPtr.Zero;
        try {
            if(copy==IntPtr.Zero || bmp==IntPtr.Zero) return false;
            old=SelectObject(copy,bmp);
            if(!BitBlt(copy,0,0,side,side,screen,p.x-c,p.y-c,0x40CC0020)) return false;
            int inner=Math.Max(1,radius/6),ring=(int)Math.Round(.68*radius);
            for(int i=-1;i<=1;i++) for(int j=-1;j<=1;j++) {
                if(Light(copy,c+i*inner,c+j*inner)>115) return false;
                if(i*j!=0) {
                    if(Light(copy,c+i*radius,c+j*radius)>168) return false;
                    int diag=(int)Math.Round(.52*radius);
                    if(Light(copy,c+i*diag,c+j*diag)<163) return false;
                } else if(i!=0 || j!=0) {
                    if(Light(copy,c+i*ring,c+j*ring)<180) return false;
                }
            }
            return true;
        } finally {
            if(old!=IntPtr.Zero) SelectObject(copy,old);
            if(bmp!=IntPtr.Zero) DeleteObject(bmp);
            if(copy!=IntPtr.Zero) DeleteDC(copy);
            ReleaseDC(IntPtr.Zero,screen);
        }
    }
    static bool Owned(Point p,uint pid) {
        var h=WindowFromPoint(p);
        uint owner;
        return h!=IntPtr.Zero && GetWindowThreadProcessId(h,out owner)!=0 && owner==pid &&
               NamedWindow(GetAncestor(h,2),pid,false);
    }
    static bool FindSquare(uint pid,out Point result) {
        Point found=new Point();
        bool ok=false;
        var name=new StringBuilder(120);
        EnumWindows(delegate(IntPtr h,IntPtr unused) {
            uint owner;
            Rect r;
            if(!IsWindowVisible(h) || IsIconic(h) || GetWindowThreadProcessId(h,out owner)==0 ||
               owner!=pid || GetClassName(h,name,120)==0 || name.ToString()!="OpenAI.Skydive.Overlay" ||
               !GetWindowRect(h,out r)) return true;
            int w=r.right-r.left,dy=r.bottom-r.top;
            if(dy<60 || dy>210) return true;
            bool wide=w>3.28*dy && w<3.68*dy;
            if(!wide && !(w>1.36*dy && w<3*dy)) return true;
            var p=new Point {x=r.right-(int)Math.Round(dy*.505),y=r.top+dy/2};
            int radius=(int)Math.Round(dy*(wide?15.0/103:10.0/93));
            if(p.x<=0 || p.y<=0 || p.x>=GetSystemMetrics(0) || p.y>=GetSystemMetrics(1) ||
               !Owned(p,pid) || !Square(p,radius)) return true;
            found=p;
            ok=true;
            return false;
        },IntPtr.Zero);
        result=found;
        return ok;
    }
    static bool ClearForClick() {
        if(!DefaultDesktop()) return false;
        foreach(int key in new int[]{1,2,4,16,17,18,27,68,91,92}) if(GetAsyncKeyState(key)<0) return false;
        return true;
    }
    // No coordinates are accepted from the host or phone. Revalidate after hover.
    // Returning true means a button-down was sent, never try Escape as well.
    static bool PressSquare(IntPtr task,uint pid,ulong tick) {
        Point old,p,now,check;
        if(!ClearForClick() || !SkydiveImage(pid) || !NamedWindow(task,pid,false) ||
           !FindSquare(pid,out p) || !GetCursorPos(out old) ||
           GetTickCount64()-tick>400 || !SetCursorPos(p.x,p.y)) return false;
        try {
            Thread.Sleep(40);
            var click=new MouseInput[]{new MouseInput{flags=2},new MouseInput{flags=4}};
            if(!ClearForClick() || !FindSquare(pid,out check) || check.x!=p.x || check.y!=p.y ||
               !NamedWindow(task,pid,false) || !GetCursorPos(out now) || now.x!=p.x || now.y!=p.y ||
               GetTickCount64()-tick>500 || !Owned(p,pid)) return false;
            uint n=MouseInputs(2,click,40);
            if(n==1) MouseInputs(1,new MouseInput[]{click[1]},40);
            if(n>0) Thread.Sleep(65);
            return n>0;
        } finally {
            if(GetCursorPos(out now) && now.x==p.x && now.y==p.y) SetCursorPos(old.x,old.y);
        }
    }
    static ulong lastStop;
    static byte TryStop(ulong tick,IntPtr task) {
        uint pid;
        if(GetTickCount64()-tick>250 || GetTickCount64()-lastStop<750) return 1;
        if(GetWindowThreadProcessId(task,out pid)==0) return 2;
        if(PressSquare(task,pid,tick)) { lastStop=GetTickCount64(); return 0; }
        var escape=new Input[]{Key(27,false),Key(27,true)};
        for(int i=0;i<2;i++) {
            // After the first press the task may be gone or another app may have focus.
            if(!CanStop(task,pid,GetForegroundWindow())) return i==0?(byte)2:(byte)0;
            lastStop=GetTickCount64();
            if(lastStop-tick>500) return 1;
            uint n=SendInput(2,escape,40);
            if(n==1) SendInput(1,new Input[]{escape[1]},40);
            if(n!=2) return 4;
            if(i==0) Thread.Sleep(90);
        }
        return 0;
    }
    [DllImport("user32.dll", CharSet=CharSet.Unicode)]
    static extern IntPtr FindWindow(string cls,string title);
    [DllImport("advapi32.dll", SetLastError=true)]
    static extern bool OpenProcessToken(IntPtr process,uint access,out IntPtr token);
    static bool LocalHost(uint pid) {
        var h=OpenProcess(0x1000,false,pid);
        if(h==IntPtr.Zero)return false;
        try {
            int n=1024;
            var path=new StringBuilder(n);
            string expected=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                @"Programs\Python\Python311\pythonw.exe");
            if(!QueryFullProcessImageName(h,0,path,ref n) ||
               !String.Equals(path.ToString(),expected,StringComparison.OrdinalIgnoreCase))return false;
            IntPtr token;
            if(!OpenProcessToken(h,8,out token))return false;
            try {
                using(var caller=new WindowsIdentity(token))
                using(var me=WindowsIdentity.GetCurrent()) {
                    return caller.User==me.User;
                }
            } finally { CloseHandle(token); }
        } finally { CloseHandle(h); }
    }
    static int Main(string[] args) {
        uint owner;
        Guid id;
        if(!Environment.Is64BitProcess)return 1;
        try {
            var me=new WindowsPrincipal(WindowsIdentity.GetCurrent());
            if(!me.IsInRole(WindowsBuiltInRole.Administrator)) return 2;
            SetProcessDpiAwarenessContext(new IntPtr(-4));
            bool installed=args.Length==1 && args[0]=="--host";
            string name;
            if(installed) {
                // FindWindow limits this to the current interactive desktop.
                // Neither the task nor the phone supplies the pipe or caller PID.
                string self=System.Reflection.Assembly.GetExecutingAssembly().Location;
                string fixedFile=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles),
                    @"Skydive Remote\SkydiveMic.exe");
                if(!String.Equals(self,fixedFile,StringComparison.OrdinalIgnoreCase))return 6;
                IntPtr panel=FindWindow("TkTopLevel","Skydive Remote");
                if(panel==IntPtr.Zero || GetWindowThreadProcessId(panel,out owner)==0 ||
                   !LocalHost(owner))return 7;
                name="SkydiveMic-Host-"+owner.ToString();
            } else {
                if(args.Length!=2 || !UInt32.TryParse(args[0],out owner) ||
                   !Guid.TryParseExact(args[1],"N",out id)) return 1;
                name="SkydiveMic-"+id.ToString("N");
            }
            using(var pipe=new NamedPipeClientStream(".",name,
                    PipeDirection.InOut,PipeOptions.None,TokenImpersonationLevel.Identification)) {
                pipe.Connect(3000);
                uint actual;
                if(!GetNamedPipeServerProcessId(pipe.SafePipeHandle,out actual) || actual!=owner ||
                   (installed && !LocalHost(actual)))return 3;
                pipe.WriteByte(0x56);
                using(var input=new BinaryReader(pipe)) {
                    for(;;) {
                        byte op=input.ReadByte();
                        ulong tick=input.ReadUInt64();
                        long task=input.ReadInt64();
                        if(op==1 && task==0) pipe.WriteByte((byte)(0x10|TryMic(tick)));
                        else if(op==2 && task>0) pipe.WriteByte((byte)(0x20|TryStop(tick,new IntPtr(task))));
                        else break;
                    }
                }
            }
            return 0;
        } catch(Exception) { return 4; }
    }
}
