"""Private iPhone audio to the standard Windows VB-CABLE playback endpoint.

Input is 24 kHz, mono, signed little-endian PCM16.  No default playback,
speaker monitoring, capture, device changes, or persistent audio files.
Call close() on mute, timeout, and disconnect to discard buffered speech.
"""

from __future__ import annotations

import ctypes as C
import os
import re
import threading
from collections import deque


_U16, _U32, _PTR = C.c_uint16, C.c_uint32, C.c_size_t
_HANDLE = C.c_void_p
_WHDR_DONE = 1
_FRAMES_PER_SECOND = 24000
_MAX_PACKET = _FRAMES_PER_SECOND * 2 // 5    # 200 ms
_QUEUE_LIMIT = _FRAMES_PER_SECOND * 2 // 4  # 250 ms incl. playing packet
_MAPPER_PREFERRED_GET = 0x2015
_WAVE_MAPPER = 0xFFFFFFFF


class _WaveFormat(C.Structure):
    _pack_ = 1
    _fields_ = [
        ("format", _U16), ("channels", _U16), ("rate", _U32),
        ("bytes_per_sec", _U32), ("alignment", _U16),
        ("bits", _U16), ("extra", _U16),
    ]


class _Header(C.Structure):
    _fields_ = [
        ("data", _HANDLE), ("length", _U32), ("recorded", _U32),
        ("user", _PTR), ("flags", _U32), ("loops", _U32),
        ("next", _HANDLE), ("reserved", _PTR),
    ]


class _InCaps(C.Structure):
    _fields_ = [
        ("manufacturer", _U16), ("product", _U16), ("version", _U32),
        ("name", C.c_wchar * 32), ("formats", _U32),
        ("channels", _U16), ("reserved", _U16),
    ]


class _OutCaps(_InCaps):
    _fields_ = [("support", _U32)]


def _load():
    if os.name != "nt":
        return None
    mm = C.WinDLL("winmm.dll", winmode=0x800)  # LOAD_LIBRARY_SEARCH_SYSTEM32
    bindings = {
        "waveOutGetNumDevs": [],
        "waveOutGetDevCapsW": [_PTR, C.POINTER(_OutCaps), _U32],
        "waveInGetDevCapsW": [_PTR, C.POINTER(_InCaps), _U32],
        "waveInMessage": [_HANDLE, _U32, _HANDLE, _HANDLE],
        "waveOutMessage": [_HANDLE, _U32, _HANDLE, _HANDLE],
        "waveOutOpen": [C.POINTER(_HANDLE), _U32, C.POINTER(_WaveFormat),
                        _PTR, _PTR, _U32],
        "waveOutReset": [_HANDLE],
        "waveOutClose": [_HANDLE],
    }
    for name in ("waveOutPrepareHeader", "waveOutUnprepareHeader", "waveOutWrite"):
        bindings[name] = [_HANDLE, C.POINTER(_Header), _U32]
    for name, args in bindings.items():
        func = getattr(mm, name)
        func.restype, func.argtypes = _U32, args
    return mm


_mm = _load()


def _matches(name: str, capture: bool = False) -> bool:
    # WinMM truncates device names at 31 UTF-16 characters. Match complete
    # stock names or exactly those truncations. Windows sometimes inserts
    # a device instance number inside the parentheses after a reinstall.
    product = "CABLE Output" if capture else "CABLE Input"
    match = re.fullmatch(r"(.+) \(((?:\d{1,2}- )?)(.+)", name)
    if not match or match[1].casefold() != product.casefold():
        return False
    expected = f"{product} ({match[2]}VB-Audio Virtual Cable)"
    return name.casefold() in (expected.casefold(), expected[:31].casefold())


def _output_name(device: int) -> str:
    caps = _OutCaps()
    if _mm.waveOutGetDevCapsW(device, C.byref(caps), C.sizeof(caps)):
        return ""
    return caps.name


def _outputs():
    if _mm is not None:
        for device in range(_mm.waveOutGetNumDevs()):
            name = _output_name(device)
            if _matches(name):
                yield device, name


def list_cables() -> list[str]:
    """Enumerate only standard CABLE Input endpoints. Never expose other names."""
    return [name for _, name in _outputs()]


def default_mic_is_cable() -> bool | None:
    """Check the preferred WinMM recording device without opening it.

    Per-app overrides and the device actually in use by Skydive can differ.
    """
    if _mm is None:
        return None
    device, flags, caps = _U32(_WAVE_MAPPER), _U32(), _InCaps()
    if _mm.waveInMessage(_WAVE_MAPPER, _MAPPER_PREFERRED_GET,
                         C.byref(device), C.byref(flags)) or device.value == _WAVE_MAPPER:
        return None
    if _mm.waveInGetDevCapsW(device.value, C.byref(caps), C.sizeof(caps)):
        return None
    return _matches(caps.name, capture=True)


def default_playback_is_cable() -> bool | None:
    """Check for accidental diversion of normal PC sounds into the cable."""
    if _mm is None:
        return None
    device, flags = _U32(_WAVE_MAPPER), _U32()
    if _mm.waveOutMessage(_WAVE_MAPPER, _MAPPER_PREFERRED_GET,
                          C.byref(device), C.byref(flags)) or device.value == _WAVE_MAPPER:
        return None
    name = _output_name(device.value)
    if not name:
        return None
    # The new VB-CABLE package also exposes an alternate 16-channel render
    # endpoint. Flag it for this warning but never open it for phone audio.
    return _matches(name) or name.casefold().startswith("cable in 16ch (vb-audio ")


def _check(code, operation):
    if code:
        raise RuntimeError(f"VB-CABLE {operation} failed (WinMM {code}).")


def _stereo48(pcm: bytes) -> bytes:
    # Fallback for drivers requiring 48 kHz stereo. Duplicate each mono sample
    # into both channels, twice, retaining the exact packet duration.
    out = bytearray(len(pcm) * 4)
    for offset in (0, 2, 4, 6):
        out[offset::8] = pcm[::2]
        out[offset + 1::8] = pcm[1::2]
    return bytes(out)


class CablePlayer:
    """One stream to one explicitly selected VB-CABLE device. No speaker fallback."""

    def __init__(self):
        self._lock = threading.RLock()
        self._pending = deque()
        self._queued = 0
        self._handle = None
        devices = list(_outputs())
        if not devices:
            raise RuntimeError("VB-CABLE is unavailable. Enable CABLE Input on the PC.")
        if len(devices) != 1:
            raise RuntimeError("Multiple VB-CABLE inputs found. Enable exactly one.")
        device, name = devices[0]
        for rate, channels in ((_FRAMES_PER_SECOND, 1), (48000, 2)):
            fmt = _WaveFormat(1, channels, rate, rate * channels * 2, channels * 2, 16, 0)
            handle = _HANDLE()
            code = _mm.waveOutOpen(C.byref(handle), device, C.byref(fmt), 0, 0, 0)
            if code == 0:
                # An unplug/replug between enumeration and open can reassign
                # a numeric device ID. Verify the opened handle before writing.
                if not handle.value or _output_name(handle.value) != name:
                    if handle.value:
                        _mm.waveOutClose(handle)
                    raise RuntimeError("Audio device changed while opening VB-CABLE.")
                self._handle = handle
                self._convert = channels == 2
                self.name = name
                return
        _check(code, "open")

    def _reap(self):
        while self._pending:
            header, buffer, size = self._pending[0]
            if not (header.flags & _WHDR_DONE):
                return
            _check(_mm.waveOutUnprepareHeader(self._handle, C.byref(header),
                                              C.sizeof(header)), "unprepare")
            self._pending.popleft()
            self._queued -= size

    def feed(self, pcm: bytes) -> bool:
        """Queue one bounded packet. False means a congested stream dropped it."""
        if not isinstance(pcm, bytes) or not 0 < len(pcm) <= _MAX_PACKET or len(pcm) % 2:
            raise ValueError("Expected 1–4800 complete PCM16 samples.")
        with self._lock:
            if self._handle is None:
                raise RuntimeError("VB-CABLE stream is closed.")
            try:
                self._reap()
                if self._queued + len(pcm) > _QUEUE_LIMIT or len(self._pending) >= 64:
                    return False
                data = _stereo48(pcm) if self._convert else pcm
                buffer = C.create_string_buffer(data, len(data))
                header = _Header(C.addressof(buffer), len(data))
                args = self._handle, C.byref(header), C.sizeof(header)
                _check(_mm.waveOutPrepareHeader(*args), "prepare")
                # Keep both objects alive until the driver returns this buffer.
                self._pending.append((header, buffer, len(pcm)))
                self._queued += len(pcm)
                _check(_mm.waveOutWrite(*args), "write")
                return True
            except Exception:
                self.close()
                raise

    def close(self):
        """Immediately discard outstanding audio. Safe to call more than once."""
        with self._lock:
            if self._handle is None:
                return
            handle, self._handle = self._handle, None
            _mm.waveOutReset(handle)
            for header, buffer, _ in self._pending:
                _mm.waveOutUnprepareHeader(handle, C.byref(header), C.sizeof(header))
            if _mm.waveOutClose(handle):
                # If a broken driver still owns buffers, keep them allocated
                # until process exit to avoid invalidating its pointers.
                _unreleased.append((handle, self._pending))
            self._pending = deque()
            self._queued = 0

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


_unreleased = []
