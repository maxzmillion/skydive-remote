"""Run the normal, interactive Skydive Remote host and recover from crashes.

Exit 0 means Stop or an existing host. A nonzero exit means
the host failed. This process never handles credentials, input or audio.
"""
import atexit
import ctypes as c
from ctypes import wintypes as w
import os
from pathlib import Path
import subprocess
import sys
import time
import crash_log

if __name__ == "__main__":
    crash_log.install("supervisor")


ROOT = Path(__file__).resolve().parent
RETRY_DELAYS = (2, 5, 10, 20, 40, 60)
RESET_AFTER = 300
OWNER_EVENT = r"Local\SkydiveRemote.InteractiveSupervisor"
ERROR_ALREADY_EXISTS = 183
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9
EVENTS = frozenset((
    "serve-exit", "startup-failed", "host-error", "server-error", "worker-exit",
    "tailscale-exit", "serve-failed", "host-started", "host-ready", "host-closed",
    "mic-unavailable", "mic-ready", "desktop-unavailable", "stop-requested",
))


class BasicLimits(c.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", c.c_int64), ("PerJobUserTimeLimit", c.c_int64),
        ("LimitFlags", w.DWORD), ("MinimumWorkingSetSize", c.c_size_t),
        ("MaximumWorkingSetSize", c.c_size_t), ("ActiveProcessLimit", w.DWORD),
        ("Affinity", c.c_size_t), ("PriorityClass", w.DWORD),
        ("SchedulingClass", w.DWORD),
    ]


class ExtendedLimits(c.Structure):
    _fields_ = [
        ("BasicLimitInformation", BasicLimits), ("IoInfo", c.c_uint64 * 6),
        ("ProcessMemoryLimit", c.c_size_t), ("JobMemoryLimit", c.c_size_t),
        ("PeakProcessMemoryUsed", c.c_size_t), ("PeakJobMemoryUsed", c.c_size_t),
    ]


def _kernel():
    k = c.WinDLL("kernel32", use_last_error=True)
    k.CreateEventW.argtypes = [c.c_void_p, w.BOOL, w.BOOL, w.LPCWSTR]
    k.CreateEventW.restype = w.HANDLE
    k.SetEvent.argtypes = [w.HANDLE]
    k.WaitForSingleObject.argtypes = [w.HANDLE, w.DWORD]
    k.WaitForSingleObject.restype = w.DWORD
    k.CreateJobObjectW.argtypes = [c.c_void_p, w.LPCWSTR]
    k.CreateJobObjectW.restype = w.HANDLE
    k.SetInformationJobObject.argtypes = [w.HANDLE, c.c_int, c.c_void_p, w.DWORD]
    k.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
    k.CloseHandle.argtypes = [w.HANDLE]
    return k


def guard_serve(child):
    """Called by server.py immediately after starting its foreground Serve child.

    The job belongs to the host, not to the supervisor. If the host dies,
    Windows closes the last handle and releases the private Serve mapping.
    Use the handle from CPython's Popen to avoid opening a reused PID.
    """
    args = child.args
    if (not isinstance(args, (tuple, list)) or len(args) < 2 or
            Path(args[0]).name.lower() != "tailscale.exe" or args[1] != "serve"):
        raise ValueError("Expected the host's foreground Tailscale Serve process.")
    kernel = _kernel()
    job = kernel.CreateJobObjectW(None, None)
    if not job:
        raise c.WinError(c.get_last_error())
    try:
        limits = ExtendedLimits()
        limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not kernel.SetInformationJobObject(job, JOB_OBJECT_EXTENDED_LIMIT_INFORMATION,
                                              c.byref(limits), c.sizeof(limits)):
            raise c.WinError(c.get_last_error())
        if not kernel.AssignProcessToJobObject(job, int(child._handle)):
            raise c.WinError(c.get_last_error())
        atexit.register(kernel.CloseHandle, job)
    except BaseException:
        kernel.CloseHandle(job)
        raise


def log_event(reason):
    """Only fixed application events may be reported by the host."""
    if type(reason) is str and reason in EVENTS:
        _record(reason)
        if reason in ("host-ready", "mic-ready"):
            crash_log.record(reason)


def _record(message):
    """Fixed lifecycle events only. Never log output or exception details."""
    try:
        directory = Path(os.environ["LOCALAPPDATA"]) / "SkydiveRemote"
        directory.mkdir(parents=True, exist_ok=True)
        log = directory / "recovery.log"
        if log.exists() and log.stat().st_size >= 32768:
            log.replace(directory / "recovery.previous.log")
        with log.open("a", encoding="utf-8") as stream:
            stream.write(time.strftime("%Y-%m-%d %H:%M:%S ") + message + "\n")
    except (KeyError, OSError):
        pass


class _SessionInfo(c.Structure):
    # WTSINFOW. Only SessionId and LogonTime are used.
    _fields_ = [("state", w.DWORD), ("session", w.DWORD),
                ("counters", w.DWORD * 6), ("station", w.WCHAR * 32),
                ("domain", w.WCHAR * 17), ("user", w.WCHAR * 21),
                ("connect", c.c_int64), ("disconnect", c.c_int64),
                ("input", c.c_int64), ("logon", c.c_int64), ("now", c.c_int64)]


def _session_key():
    api = c.WinDLL("wtsapi32", winmode=0x800, use_last_error=True)
    info = c.POINTER(_SessionInfo)()
    size = w.DWORD()
    api.WTSQuerySessionInformationW.argtypes = [
        w.HANDLE, w.DWORD, c.c_int, c.POINTER(c.POINTER(_SessionInfo)), c.POINTER(w.DWORD)]
    api.WTSFreeMemory.argtypes = [c.c_void_p]
    api.WTSFreeMemory.restype = None
    if not api.WTSQuerySessionInformationW(None, 0xffffffff, 24, c.byref(info), c.byref(size)):
        raise c.WinError(c.get_last_error())
    try:
        if not info or size.value < c.sizeof(_SessionInfo) or info.contents.logon <= 0:
            raise OSError("No interactive sign-in")
        return f"{info.contents.session}-{info.contents.logon}"
    finally:
        api.WTSFreeMemory(info)


def _marker():
    base = Path(os.environ["LOCALAPPDATA"])
    if not base.is_absolute():
        raise OSError("Missing user data directory")
    return base / "SkydiveRemote" / "recovery.active"


def recovery_enabled():
    """Never treat a missing, stale or unreadable marker as a start request."""
    try:
        with _marker().open("r", encoding="ascii") as stream:
            return stream.read(64) == _session_key()
    except (OSError, KeyError, ValueError):
        return False


def set_recovery(active):
    try:
        path = _marker()
        if active:
            path.parent.mkdir(parents=True, exist_ok=True)
            key = _session_key()
            temp = path.with_suffix(".new")
            temp.write_text(key, encoding="ascii")
            temp.replace(path)
        else:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                path.write_bytes(b"")
        return True
    except (OSError, KeyError, ValueError):
        _record("Could not update recovery state.")
        return False


def _run_host():
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    command = [str(pythonw), "-B", str(ROOT / "server.py"), "--startup", "--supervised"]
    child = subprocess.Popen(
        command, cwd=ROOT, close_fds=True, stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    status = child.wait()
    if status:
        # Native faults and abrupt kills can leave no Python exception.
        crash_log.record("host-exit", code=status, host_pid=child.pid)
    return status


def watch(wait=None):
    if wait is None:
        wait = time.sleep
    failures = 0
    while True:
        start = time.monotonic()
        try:
            status = _run_host()
            if status == 0:
                _record("Host exited normally. No restart.")
                return 0
            reason = f"Host exit code {status}."
        except OSError as error:
            crash_log.record("launch-failed", error)
            reason = f"Host launch failed with code {getattr(error, 'winerror', None) or error.errno}."
        if time.monotonic() - start >= RESET_AFTER:
            failures = 0
        if failures >= len(RETRY_DELAYS):
            _record(reason + " Retry limit reached.")
            crash_log.record("retry-limit")
            return 1
        delay = RETRY_DELAYS[failures]
        failures += 1
        _record(reason + f" Restarting in {delay} seconds.")
        wait(delay)


def _existing_window():
    u = c.windll.user32
    u.FindWindowW.restype = w.HWND
    return u.FindWindowW("TkTopLevel", "Skydive Remote")


class WindowPlacement(c.Structure):
    _fields_ = [("length", w.UINT), ("flags", w.UINT), ("showCmd", w.UINT),
                ("ptMinPosition", w.POINT), ("ptMaxPosition", w.POINT),
                ("rcNormalPosition", w.RECT)]


def _show_existing():
    # Match the desktop launcher's existing behavior on a second manual launch.
    u = c.windll.user32
    handle = _existing_window()
    if handle:
        hwnd = w.HWND(handle)
        u.ShowWindow(hwnd, 9)
        # A Tk window can retain the Windows minimized sentinel (-32000,-32000)
        # after SW_RESTORE, or be left on a disconnected monitor. Only reposition
        # a window entirely outside the current display layout.
        rect, work = w.RECT(), w.RECT()
        u.MonitorFromRect.restype = w.HANDLE
        if (u.GetWindowRect(hwnd, c.byref(rect)) and
                not u.MonitorFromRect(c.byref(rect), 0) and
                u.SystemParametersInfoW(48, 0, c.byref(work), 0)):
            x = work.left + max(0, (work.right - work.left - (rect.right - rect.left)) // 2)
            y = work.top + max(0, (work.bottom - work.top - (rect.bottom - rect.top)) // 2)
            placement = WindowPlacement()
            placement.length = c.sizeof(placement)
            if u.GetWindowPlacement(hwnd, c.byref(placement)):
                placement.flags = 0
                placement.showCmd = 1  # SW_SHOWNORMAL
                placement.rcNormalPosition = w.RECT(x, y, x + rect.right - rect.left,
                                                    y + rect.bottom - rect.top)
                u.SetWindowPlacement(hwnd, c.byref(placement))
            # SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE; preserve panel dimensions.
            u.SetWindowPos(hwnd, None, x, y, 0, 0, 0x13)
        u.SetForegroundWindow(hwnd)
    return bool(handle)


def main(at_signin, recover=False):
    if recover and not recovery_enabled():
        return 0
    if c.windll.shell32.IsUserAnAdmin():
        if recover:
            return 1
        c.windll.user32.MessageBoxW(None, "Open Skydive Remote as a normal user.",
                                   "Skydive Remote", 48)
        return 1
    kernel = _kernel()
    # A session-scoped auto-reset event provides both single-instance ownership
    # and a way for an explicit desktop launch to shorten a pending retry.
    c.set_last_error(0)
    owner = kernel.CreateEventW(None, False, False, OWNER_EVENT)
    if not owner:
        raise c.WinError(c.get_last_error())
    try:
        if c.get_last_error() == ERROR_ALREADY_EXISTS:
            if not (at_signin or recover) and not _show_existing():
                kernel.SetEvent(owner)
            return 0
        def wait(seconds):
            status = kernel.WaitForSingleObject(owner, seconds * 1000)
            if status not in (0, 258):  # WAIT_OBJECT_0 or WAIT_TIMEOUT
                time.sleep(seconds)
        if recover:
            # Recheck under the single-owner guard in case Stop won the race.
            if not recovery_enabled():
                return 0
            _record("Windows recovery task found the monitor missing.")
            crash_log.record("monitor-missing")
        else:
            set_recovery(True)
        if _existing_window():
            # If only the watcher vanished, leave the live connection intact.
            _record("Monitoring the existing host.")
            if not (at_signin or recover):
                _show_existing()
            while _existing_window():
                wait(2)
            if not recovery_enabled():
                return 0
            _record("Existing host disappeared. Restoring it.")
        _record("Monitoring the host.")
        result = watch(wait)
        if result:
            set_recovery(False)  # Respect the existing retry budget.
    finally:
        kernel.CloseHandle(owner)
    if result:
        c.windll.user32.MessageBoxW(
            None, "Skydive Remote stopped after repeated failures. Check Tailscale and "
            "reopen Skydive Remote. See crash.log and recovery.log in %LOCALAPPDATA%\\SkydiveRemote.",
            "Skydive Remote", 48)
    return result


if __name__ == "__main__":
    raise SystemExit(main("--startup" in sys.argv[1:], "--recover" in sys.argv[1:]))
