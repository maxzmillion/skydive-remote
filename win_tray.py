"""Windows notification icon for the existing Tk panel, on the Tk thread."""
import ctypes as c
from ctypes import wintypes as w
import tkinter as tk


class IconData(c.Structure):
    _fields_ = [
        ("cbSize", w.DWORD), ("hWnd", w.HWND), ("uID", w.UINT),
        ("uFlags", w.UINT), ("uCallbackMessage", w.UINT), ("hIcon", w.HICON),
        ("szTip", w.WCHAR * 128), ("dwState", w.DWORD), ("dwStateMask", w.DWORD),
        ("szInfo", w.WCHAR * 256), ("uVersion", w.UINT), ("szInfoTitle", w.WCHAR * 64),
        ("dwInfoFlags", w.DWORD), ("guidItem", c.c_byte * 16), ("hBalloonIcon", w.HICON),
    ]


NIM_ADD, NIM_MODIFY, NIM_DELETE, NIM_SETVERSION = 0, 1, 2, 4
CALLBACK = 0x8000 + 73
ACTIVATE = (0x0202, 0x0203, 0x0205, 0x007B, 0x0400, 0x0401)
# Mouse release, double-click, right-click, context and keyboard activation.
PROC = c.WINFUNCTYPE(c.c_ssize_t, w.HWND, w.UINT, w.WPARAM, w.LPARAM,
                    c.c_size_t, c.c_size_t)


def _api(dll, name, result, *arguments):
    f = getattr(c.WinDLL(dll, use_last_error=True), name)
    f.restype, f.argtypes = result, arguments
    return f


_create = _api("user32", "CreateWindowExW", w.HWND, w.DWORD, w.LPCWSTR, w.LPCWSTR,
               w.DWORD, c.c_int, c.c_int, c.c_int, c.c_int, w.HWND, w.HMENU, w.HINSTANCE, c.c_void_p)
_destroy = _api("user32", "DestroyWindow", w.BOOL, w.HWND)
_register = _api("user32", "RegisterWindowMessageW", w.UINT, w.LPCWSTR)
_subclass = _api("comctl32", "SetWindowSubclass", w.BOOL, w.HWND, PROC, c.c_size_t, c.c_size_t)
_remove = _api("comctl32", "RemoveWindowSubclass", w.BOOL, w.HWND, PROC, c.c_size_t)
_forward = _api("comctl32", "DefSubclassProc", c.c_ssize_t, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
_notify = _api("shell32", "Shell_NotifyIconW", w.BOOL, w.DWORD, c.POINTER(IconData))
_load = _api("user32", "LoadImageW", w.HICON, w.HINSTANCE, w.LPCWSTR, w.UINT, c.c_int, c.c_int, w.UINT)
_free = _api("user32", "DestroyIcon", w.BOOL, w.HICON)
_visible = _api("user32", "IsWindowVisible", w.BOOL, w.HWND)
_top = _api("user32", "GetAncestor", w.HWND, w.HWND, w.UINT)
_focus = _api("user32", "SetForegroundWindow", w.BOOL, w.HWND)


class Tray:
    """Only hide after Windows accepts the icon. Never replace the Tk HWND."""

    def __init__(self, root, path):
        self.root = root
        self.path = path
        self.hwnd = self.icon = self.timer = None
        self.pending = self.recreate = False
        self.tip = "Skydive Remote"
        self.callback = PROC(self._message)
        self.restart = _register("TaskbarCreated")

    def _message(self, hwnd, msg, wp, lp, ident, ref):
        # Avoid re-entering Tk from inside a Win32 window procedure.
        if msg == CALLBACK:
            if (lp & 0xffff) in ACTIVATE:
                self.pending = True
            return 0
        if msg == self.restart:
            self.recreate = True
            return 0
        return _forward(hwnd, msg, wp, lp)

    def _notify(self, op):
        data = IconData()
        data.cbSize = c.sizeof(data)
        data.hWnd, data.uID = self.hwnd, 1
        data.uFlags = 1 | 2 | 4 | 128  # message, icon, tooltip, standard tooltip on v4
        data.hIcon, data.uCallbackMessage = self.icon, CALLBACK
        data.szTip = self.tip
        data.uVersion = 4
        return bool(_notify(op, c.byref(data)))

    def _add(self):
        if not self._notify(NIM_ADD):
            return False
        self._notify(NIM_SETVERSION)
        return True

    def update(self, state):
        label = ("Phone mic live" if state.get("mic") else
                 "iPhone connected" if state.get("connected") else
                 "Ready" if state.get("ready") else "Starting")
        tip = "Skydive Remote  |  " + label + "\nClick to open"
        if self.tip != tip:
            self.tip = tip
            if self.hwnd and not self._notify(NIM_MODIFY):
                self.recreate = True

    def hide(self):
        if self.hwnd:
            return
        try:
            self.window = _top(self.root.winfo_id(), 2)  # GA_ROOT
            self.icon = _load(None, self.path, 1, 0, 0, 0x10 | 0x40)
            # A hidden top-level window receives Explorer's TaskbarCreated broadcast.
            # It belongs to this Tk message loop and has no controls or taskbar entry.
            self.hwnd = _create(0x80, "STATIC", "", 0x80000000, 0, 0, 0, 0,
                                None, None, None, None)
            if not (self.window and self.icon and self.hwnd and self.restart and
                    _subclass(self.hwnd, self.callback, 1, 0) and self._add()):
                raise OSError("Windows tray unavailable")
            self.root.withdraw()
            self.timer = self.root.after(90, self._poll)
        except (OSError, tk.TclError):
            self.close()
            if self.root.state() == "withdrawn":
                self.root.deiconify()
            self.root.iconify()

    def _poll(self):
        self.timer = None
        if not self.hwnd:
            return
        # The desktop shortcut can also restore the native window via ShowWindow.
        if self.pending or _visible(self.window):
            self.restore()
            return
        if self.recreate:
            self.recreate = False
            if not self._notify(NIM_MODIFY) and not self._add():
                self.restore()
                return
        self.timer = self.root.after(90, self._poll)

    def restore(self):
        self.root.deiconify()
        self.root.lift()
        _focus(self.window)
        self.close()

    def close(self):
        if self.timer is not None:
            try:
                self.root.after_cancel(self.timer)
            except tk.TclError:
                pass
            self.timer = None
        if self.hwnd:
            self._notify(NIM_DELETE)
            _remove(self.hwnd, self.callback, 1)
            _destroy(self.hwnd)
            self.hwnd = None
        if self.icon:
            _free(self.icon)
            self.icon = None
        self.pending = self.recreate = False
