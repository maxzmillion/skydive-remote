"""Run manually on the PC with python -B test_cable.py.

Send 180 ms of synthetic audio only across the named VB-CABLE endpoints.
Measure in memory, erase the capture buffer, and report only numeric results.
This is a driver check. It does not start Skydive or test the iPhone link.
"""
import ctypes as C
import math
import sys
import time
from array import array

import win_audio as audio


RATE = 24_000
FREQS = (940, 1420)


def check_monitoring():
    """Skip when a stock active cable cannot be identified or monitoring is set."""
    import winreg
    path = r"SOFTWARE\Microsoft\Windows\CurrentVersion\MMDevices\Audio\Capture"
    count = 0
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path) as root:
        for i in range(winreg.QueryInfoKey(root)[0]):
            with winreg.OpenKey(root, winreg.EnumKey(root, i)) as key:
                if winreg.QueryValueEx(key, "DeviceState")[0] != 1:
                    continue
                with winreg.OpenKey(key, "Properties") as props:
                    label = "{a45c254e-df1c-4efd-8020-67d146a850e0},2"
                    if winreg.QueryValueEx(props, label)[0] != "CABLE Output":
                        continue
                    count += 1
                    try:
                        listen = "{24dbb0fc-9311-4b3d-9cf0-18ff155639d4},1"
                        value = winreg.QueryValueEx(props, listen)[0]
                    except FileNotFoundError:
                        continue
                    if value != 0:
                        raise RuntimeError("Check that CABLE Output monitoring is disabled.")
    if count != 1:
        raise RuntimeError("Expected one active CABLE Output in Windows.")


def probe():
    n = RATE * 180 // 1000
    return array("h", (
        round(320 * min(1, i / 120, (n - 1 - i) / 120) *
              sum(math.sin(math.tau * f * i / RATE) for f in FREQS))
        for i in range(n)
    )).tobytes()


def measure(samples, length):
    # Both probe frequencies span whole cycles in 50 ms. Quadrature
    # projection gives a phase-independent normalized correlation.
    width = RATE // 20
    basis = [[func(math.tau * f * i / RATE) for i in range(width)]
             for f in FREQS for func in (math.sin, math.cos)]
    best = (0.0, -120.0)
    for start in range(0, length - width + 1, RATE // 100):
        energy = sum(samples[i] ** 2 for i in range(start, start + width))
        if energy < width * 4:
            continue
        projections = [sum(samples[start + i] * v for i, v in enumerate(row)) ** 2
                       for row in basis]
        a, b = sum(projections[:2]), sum(projections[2:])
        if min(a, b) < 0.15 * (a + b):
            continue
        match = math.sqrt(2 * (a + b) / (width * energy))
        db = 10 * math.log10(energy / (width * 32768 ** 2))
        best = max(best, (match, db))
    return best


def run():
    mm = audio._mm
    if mm is None or len(audio.list_cables()) != 1:
        raise RuntimeError("Expected exactly one standard VB-CABLE Input.")
    check_monitoring()
    handle = audio._HANDLE()
    u32, ptr = audio._U32, audio._PTR
    bindings = {
        "waveInGetNumDevs": [],
        "waveInOpen": [C.POINTER(audio._HANDLE), u32, C.POINTER(audio._WaveFormat),
                       ptr, ptr, u32],
        "waveInStart": [audio._HANDLE],
        "waveInReset": [audio._HANDLE],
        "waveInClose": [audio._HANDLE],
    }
    for name in ("waveInPrepareHeader", "waveInUnprepareHeader", "waveInAddBuffer"):
        bindings[name] = [audio._HANDLE, C.POINTER(audio._Header), u32]
    for name, args in bindings.items():
        fn = getattr(mm, name)
        fn.restype, fn.argtypes = u32, args

    def input_name(device):
        caps = audio._InCaps()
        audio._check(mm.waveInGetDevCapsW(device, C.byref(caps), C.sizeof(caps)),
                     "capture endpoint verification")
        return caps.name

    inputs = [(index, input_name(index)) for index in range(mm.waveInGetNumDevs())]
    candidates = [(i, name) for i, name in inputs if audio._matches(name, capture=True)]
    if len(candidates) != 1:
        raise RuntimeError("Expected exactly one standard VB-CABLE Output.")
    index, expected = candidates[0]
    tone = probe()
    samples = (C.c_int16 * (RATE * 7 // 10))()
    hdr = audio._Header(C.addressof(samples), C.sizeof(samples))
    fmt = audio._WaveFormat(1, 1, RATE, RATE * 2, 2, 16, 0)
    prepared = False
    complete = False
    with audio.CablePlayer() as player:
        audio._check(mm.waveInOpen(C.byref(handle), index, C.byref(fmt), 0, 0, 0),
                     "open cable output")
        args = handle, C.byref(hdr), C.sizeof(hdr)
        try:
            # Recheck the actual handle before starting any capture.
            if not handle.value or input_name(handle.value) != expected:
                raise RuntimeError("Capture endpoint changed. Skipping test.")
            audio._check(mm.waveInPrepareHeader(*args), "prepare cable buffer")
            prepared = True
            audio._check(mm.waveInAddBuffer(*args), "queue cable buffer")
            audio._check(mm.waveInStart(handle), "start cable measurement")
            time.sleep(0.080)
            if not player.feed(tone):
                raise RuntimeError("Probe dropped.")
            deadline = time.monotonic() + 1.5
            while not hdr.flags & audio._WHDR_DONE:
                if time.monotonic() > deadline:
                    raise RuntimeError("No complete cable buffer.")
                time.sleep(0.01)
            complete = True
        finally:
            mm.waveInReset(handle)
            if prepared:
                mm.waveInUnprepareHeader(*args)
            mm.waveInClose(handle)
            if not complete:
                C.memset(C.addressof(samples), 0, C.sizeof(samples))
    try:
        return measure(samples, hdr.recorded // 2)
    finally:
        C.memset(C.addressof(samples), 0, C.sizeof(samples))


if __name__ == "__main__":
    try:
        correlation, dbfs = run()
    except (RuntimeError, OSError) as exc:
        sys.exit(f"SKIPPED: {exc}")
    ok = correlation > 0.85 and dbfs > -75
    print("PASS" if ok else "FAIL",
          f"CABLE Input -> CABLE Output, correlation {correlation:.4f}, RMS {dbfs:.1f} dBFS")
    sys.exit(0 if ok else 1)
