"""Session-owned speaker monitor. No input devices, files or network access."""
from array import array
from collections import deque
import threading
import time

import crash_log


def _packet(rate, data):
    # The PC produces 48 kHz mono after downmix. Average adjacent samples
    # for a 24 kHz stream (22.05 kHz with a 44.1 kHz output).
    samples = memoryview(data).cast("h")
    if rate in (48000, 44100) and len(samples) % 2 == 0:
        pcm = array("h", ((a+b)//2 for a,b in zip(samples[::2],samples[1::2])))
        return rate//2, pcm.tobytes()
    return rate, bytes(data)


class SpeakerFeed:
    """Keep COM and all WASAPI calls on one thread. Drop stale sound."""
    def __init__(self):
        self._stop = threading.Event()
        self._queue = deque(maxlen=4)
        self.ready = self.failed = False
        self._thread = threading.Thread(target=self._run, name="PC output", daemon=True)
        self._thread.start()

    def _run(self):
        try:
            from win_loopback import OutputCapture
            with OutputCapture() as source:
                rate = source.rate
                buf = bytearray()
                last = last_sound = time.monotonic()
                self.ready = True
                while not self._stop.is_set():
                    data = source.read()
                    now = time.monotonic()
                    if data:
                        if not buf:
                            last = now
                        buf.extend(data)
                    # Flush short alert tails even when Windows stops rendering.
                    if buf and (len(buf) >= rate * 2 // 25 or now-last >= .045):
                        if buf.count(0) != len(buf):
                            last_sound = now
                        if now-last_sound < .15 and not self._stop.is_set():
                            self._queue.append((now, _packet(rate,buf)))
                        buf.clear()
                    if not data:
                        self._stop.wait(.006)
        except Exception as exc:
            if not self._stop.is_set():
                crash_log.record("speaker",exc)
                self.failed = True

    def pop(self):
        while not self._stop.is_set() and self._queue:
            at, packet = self._queue.popleft()
            if time.monotonic()-at < .17:
                return packet
        return None

    def close(self):
        self._stop.set()
        self._queue.clear()
