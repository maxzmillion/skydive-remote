"""Read-only Windows capture check for a locally identified Skydive PID.

No audio client is opened. The result is a snapshot of Core Audio sessions,
not an indicator of service billing. Pair it with the task-window check.
"""
from contextlib import contextmanager
import ctypes as c
import sys
from uuid import UUID


def _guid(s):
    return (c.c_ubyte * 16).from_buffer_copy(UUID(s).bytes_le)


_DEVICES = _guid("BCDE0395-E52F-467C-8E3D-C4579291692E")
_ENUMERATOR = _guid("A95664D2-9614-4F35-A746-DE8DB63617E6")
_MANAGER2 = _guid("77AA99A0-1BD6-484F-8BC7-2C654C9A9B6F")
_CONTROL2 = _guid("BFB7FF88-7239-4FC9-8FA2-07C950BE9C6D")
_PTR = c.c_void_p
_UINT = c.c_uint32


def _call(obj, slot, *args):
    """Invoke an SDK COM vtable entry. Arguments are DWORDs or pointers."""
    methods = c.cast(obj, c.POINTER(c.POINTER(_PTR)))[0]
    sig = [_UINT if isinstance(a, int) else _PTR for a in args]
    fn = c.WINFUNCTYPE(c.c_int32, _PTR, *sig)(methods[slot])
    hr = fn(obj, *args)
    if hr < 0:
        raise OSError(hr)
    return hr


@contextmanager
def _interface(obj, slot, *args):
    out = _PTR()
    if obj is None:
        hr = slot(*args, c.byref(out))  # CoCreateInstance
    else:
        hr = _call(obj, slot, *args, c.byref(out))
    if hr < 0 or not out:
        raise OSError(hr)
    try:
        yield out
    finally:
        _call(out, 2)  # IUnknown::Release


def _count(obj):
    count = _UINT()
    _call(obj, 3, c.byref(count))  # GetCount for both collection types
    return count.value


def _session_matches(control, pid):
    state = _UINT()
    _call(control, 3, c.byref(state))  # IAudioSessionControl::GetState
    if state.value in (0, 2):  # inactive or expired
        return False
    if state.value != 1:
        return None
    with _interface(control, 0, _CONTROL2) as ctl:  # QueryInterface
        owner = _UINT()
        hr = _call(ctl, 14, c.byref(owner))  # IAudioSessionControl2::GetProcessId
        # AUDCLNT_S_NO_SINGLE_PROCESS does not identify a unique owner.
        return owner.value == pid if hr == 0 and owner.value else None


def _scan(devices, pid):
    count = _count(devices)
    unknown = count == 0
    for i in range(count):
        try:
            with (_interface(devices, 4, i) as device,  # IMMDeviceCollection::Item
                  _interface(device, 3, _MANAGER2, 1, None) as manager,  # Activate
                  _interface(manager, 5) as sessions):  # GetSessionEnumerator
                for j in range(_count(sessions)):
                    try:
                        with _interface(sessions, 4, j) as control:
                            match = _session_matches(control, pid)
                        if match:
                            return True
                        if match is None:
                            unknown = True
                    except OSError:
                        unknown = True
        except OSError:
            unknown = True
    return None if unknown else False


def skydive_capture(pid: int) -> bool | None:
    """True for active capture owned by pid, False for none seen, None on uncertainty.

    Supply the verified local Skydive PID. Use asyncio.to_thread from the host.
    """
    if sys.platform != "win32" or type(pid) is not int or not 0 < pid < 2**32:
        return None
    try:
        ole = c.WinDLL("ole32")
        if ole.CoInitializeEx(None, 0) < 0:  # multi-threaded apartment
            return None
        try:
            create = ole.CoCreateInstance
            create.argtypes = [_PTR, _PTR, _UINT, _PTR, c.POINTER(_PTR)]
            with (_interface(None, create, _DEVICES, None, 1, _ENUMERATOR) as enum,
                  _interface(enum, 3, 1, 1) as devices):  # eCapture, DEVICE_STATE_ACTIVE
                return _scan(devices, pid)
        finally:
            ole.CoUninitialize()
    except (OSError, AttributeError, c.ArgumentError):
        return None
