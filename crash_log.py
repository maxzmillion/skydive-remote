"""Local, bounded diagnostics for the Windows host. Never serialize user data."""
import builtins
from collections import deque
from datetime import datetime
import json
import os
from pathlib import Path
import sys
import threading
from time import monotonic


ROOT = Path(__file__).resolve().parent
SOURCES = frozenset("""
    crash_log.py server.py supervisor.py panel.py voice_start.py win_tray.py
    win_audio.py win_desktop.py capture_status.py remote_keys.py reply_reader.py
    reply_ocr.py speaker_feed.py win_loopback.py
""".split())
EVENTS = frozenset("""
    unhandled thread callback async panel startup-failed serve-failed server-error
    tailscale-exit worker-exit host-error host-exit launch-failed retry-limit
    host-ready mic-ready mic-connect mic-exit session capture reader audio
    voice-start voice-stop speaker monitor-missing
""".split())
MAX_BYTES = 256 * 1024
_start = monotonic()
_role = None
_lock = threading.Lock()
_recent = {}


def _frames(tb):
    # Read code metadata only. No source lookup, filenames outside this app,
    # exception strings, locals, task representations or exception notes.
    frames = deque(maxlen=10)
    while tb is not None:
        code = tb.tb_frame.f_code
        path = Path(code.co_filename)
        if path.name in SOURCES and path.parent == ROOT:
            name = code.co_name
            name = name if name.isidentifier() and len(name) <= 50 else "module"
            frames.append(f"{path.name}:{tb.tb_lineno} in {name}")
        tb = tb.tb_next
    return list(frames)


def _error(row, exc):
    kind = type(exc)
    name = kind.__name__
    if getattr(builtins, name, None) is not kind and name not in (
            "TclError", "CalledProcessError", "TimeoutExpired", "StartError"):
        name = "Exception"
    row["error"] = name
    row["frames"] = _frames(exc.__traceback__)
    if isinstance(exc, SyntaxError) and exc.filename and type(exc.lineno) is int:
        path = Path(exc.filename)
        if path.name in SOURCES and path.parent == ROOT:
            row["frames"].append(f"{path.name}:{exc.lineno}")
    if isinstance(exc, OSError):
        for field in ("errno", "winerror"):
            value = getattr(exc, field, None)
            if type(value) is int:
                row[field] = value


def record(event, exc=None, *, code=None, host_pid=None):
    """Best effort only. A logging problem must never block crash recovery."""
    if not _role or type(event) is not str or event not in EVENTS:
        return
    try:
        now = monotonic()
        row = dict(time=datetime.now().astimezone().isoformat(timespec="milliseconds"),
                   role=_role, pid=os.getpid(), uptime_s=int(now - _start), event=event,
                   python=sys.version.split()[0])
        if type(host_pid) is int:
            row["host_pid"] = host_pid
        if type(code) is int:
            row.update(exit_code=code, exit_hex=f"0x{code & 0xffffffff:08X}")
        if isinstance(exc, BaseException):
            _error(row, exc)
        line = (json.dumps(row, separators=(",", ":")) + "\n").encode("ascii")
        with _lock:
            # Avoid a broken panel or a disconnected device filling the log.
            # Always keep fatal errors, supervisor decisions and readiness.
            repeated = event in {"panel", "callback", "async", "thread", "mic-connect",
                                 "session", "capture", "reader", "audio", "voice-start", "voice-stop", "speaker"}
            if repeated and now - _recent.get(event, -60) < 60:
                return
            directory = Path(os.environ["LOCALAPPDATA"]) / "SkydiveRemote"
            if not directory.is_absolute():
                return
            directory.mkdir(parents=True, exist_ok=True)
            path = directory / "crash.log"
            if path.exists() and path.stat().st_size + len(line) > MAX_BYTES:
                path.replace(directory / "crash.previous.log")
            with path.open("ab") as stream:
                stream.write(line)
            if repeated:
                _recent[event] = now
    except Exception:
        pass


def _unhandled(kind, exc, tb):
    if not isinstance(exc, (KeyboardInterrupt, SystemExit)):
        record("unhandled", exc)
    sys.__excepthook__(kind, exc, tb)


def _thread(args):
    if not isinstance(args.exc_value, SystemExit):
        record("thread", args.exc_value)
    threading.__excepthook__(args)


def install(role):
    """Opt in only at a real process entry point, before third-party imports."""
    global _role
    if role not in ("supervisor", "host", "preflight"):
        raise ValueError("Unknown process role")
    _role = role
    sys.excepthook = _unhandled
    threading.excepthook = _thread


def async_error(loop, context):
    record("async", context.get("exception"))
    loop.default_exception_handler(context)
