"""Shared WASAPI loopback of the default Windows render endpoint only."""
from array import array
from contextlib import ExitStack
import ctypes as c
import struct
from time import monotonic

from capture_status import _call, _interface, _guid, _DEVICES, _ENUMERATOR, _PTR, _UINT
import win_audio


_CLIENT = _guid("1CB9AD4C-DBFA-4C32-B178-C2F568A703B2")
_CAPTURE = _guid("C8ADBD64-E71E-48A0-A4DE-185C395CD317")
_FRIENDLY = _guid("A45C254E-DF1C-4EFD-8020-67D146A850E0")
_LOOPBACK = 0x20000
_SILENT = 2


class _PropertyKey(c.Structure):
    _fields_ = [("fmtid", c.c_ubyte * 16), ("pid", _UINT)]


class _Variant(c.Structure):
    _fields_ = [("vt", c.c_uint16), ("reserved", c.c_uint16 * 3),
                ("value", _PTR), ("padding", _PTR)]


def _check_endpoint(device, ole):
    if win_audio.default_playback_is_cable() is not False:
        raise RuntimeError("Choose Windows speakers for playback.")
    with _interface(device, 4, 0) as store:  # OpenPropertyStore, read only
        value = _Variant()
        try:
            _call(store, 5, c.byref(_PropertyKey(_FRIENDLY, 14)), c.byref(value))
            name = c.wstring_at(value.value).casefold() if value.vt == 31 and value.value else ""
            if not name or "vb-audio" in name or "cable" in name:
                raise RuntimeError("Select a speaker output, not a virtual cable.")
        finally:
            ole.PropVariantClear(c.byref(value))
    ident = _PTR()
    _call(device, 5, c.byref(ident))  # GetId
    if not ident:
        raise RuntimeError("Cannot verify playback device.")
    try:
        return c.wstring_at(ident)
    finally:
        ole.CoTaskMemFree(ident)


def _format(ptr):
    tag, channels, rate, _, stride, bits, extra = struct.unpack("<HHIIHHH", c.string_at(ptr, 18))
    if tag == 0xfffe and extra >= 22:  # WAVEFORMATEXTENSIBLE
        subtype = c.string_at(ptr + 24, 16)
        if subtype[4:] == bytes.fromhex("00001000800000aa00389b71"):
            tag = int.from_bytes(subtype[:4], "little")
    if (not 1 <= channels <= 8 or not 8000 <= rate <= 192000 or
            stride != channels * bits // 8 or (tag, bits) not in ((3,32),(1,16),(1,24),(1,32))):
        raise RuntimeError("Unsupported Windows speaker format.")
    return rate, stride, channels, tag == 3


def _mono(data, channels, floating):
    # Integer PCM valid bits are left aligned, including 24 valid bits in 32.
    if floating:
        samples = memoryview(data).cast("f")
        def quantize(x):
            return 0 if x != x else int(max(-32768, min(32767, x * 32768)))
        if channels == 1:
            return array("h", (quantize(x) for x in samples)).tobytes()
        return array("h", (quantize(sum(samples[i:i+channels]) / channels)
                           for i in range(0, len(samples), channels))).tobytes()
    samples = memoryview(data).cast("h")
    if channels == 1:
        return data
    return array("h", (sum(samples[i:i+channels]) // channels
                       for i in range(0, len(samples), channels))).tobytes()


def _initialize(client, fmt):
    # Initialize takes two 64-bit REFERENCE_TIME values, unlike _call's DWORDs.
    methods = c.cast(client, c.POINTER(c.POINTER(_PTR)))[0]
    init = c.WINFUNCTYPE(c.c_int32, _PTR, _UINT, _UINT, c.c_int64, c.c_int64, _PTR, _PTR)
    hr = init(methods[3])(client, 0, _LOOPBACK, 600000, 0, fmt, None)
    if hr < 0:
        raise OSError(hr)


class OutputCapture:
    """Enter, read nonblocking packets and exit on one dedicated worker thread."""
    def __enter__(self):
        with ExitStack() as stack:
            ole = self.ole = c.WinDLL("ole32", winmode=0x800)
            ole.CoTaskMemFree.argtypes = [_PTR]
            ole.CoTaskMemFree.restype = None
            ole.PropVariantClear.argtypes = [_PTR]
            ole.CoCreateInstance.argtypes = [_PTR, _PTR, _UINT, _PTR, c.POINTER(_PTR)]
            hr = ole.CoInitializeEx(None, 0)
            if hr < 0:
                raise OSError(hr)
            stack.callback(ole.CoUninitialize)
            self.enum = stack.enter_context(_interface(None, ole.CoCreateInstance, _DEVICES, None, 1, _ENUMERATOR))
            device = stack.enter_context(_interface(self.enum, 4, 0, 0))  # eRender, eConsole
            self.ident = _check_endpoint(device, ole)
            client = stack.enter_context(_interface(device, 3, _CLIENT, 1, None))
            fmt = _PTR()
            _call(client, 8, c.byref(fmt))
            if not fmt:
                raise RuntimeError("Missing Windows speaker format.")
            try:
                self.rate, self.stride, self.channels, self.floating = _format(fmt.value)
                _initialize(client, fmt)
            finally:
                ole.CoTaskMemFree(fmt)
            self.capture = stack.enter_context(_interface(client, 14, _CAPTURE))
            _call(client, 10)  # Start
            stack.callback(_call, client, 11)  # Stop before releasing the interfaces
            self.check_at = monotonic() + 1
            self.resources = stack.pop_all()
        return self

    def read(self):
        if monotonic() >= self.check_at:
            with _interface(self.enum, 4, 0, 0) as device:
                if _check_endpoint(device, self.ole) != self.ident:
                    raise RuntimeError("Windows playback device changed.")
            self.check_at = monotonic() + 1
        data, frames, flags = _PTR(), _UINT(), _UINT()
        _call(self.capture, 3, c.byref(data), c.byref(frames), c.byref(flags), None, None)
        count = frames.value
        if not count:
            return b""
        try:
            if count > self.rate:
                raise RuntimeError("Unexpected Windows audio packet.")
            if flags.value & _SILENT:
                return bytes(2 * count)
            if not data:
                raise RuntimeError("Missing Windows audio buffer.")
            packet = c.string_at(data, count * self.stride)
        finally:
            _call(self.capture, 4, count)
        width = self.stride // self.channels
        if not self.floating and width > 2:
            pcm = bytearray(count * self.channels * 2)
            pcm[0::2], pcm[1::2] = packet[width-2::width], packet[width-1::width]
            packet = bytes(pcm)
        return _mono(packet, self.channels, self.floating)

    def __exit__(self, *args):
        self.resources.close()
