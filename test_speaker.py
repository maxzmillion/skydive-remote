"""Synthetic render packets only. Never open a real speaker or microphone."""
import ctypes as c
import struct
import threading
import time
import unittest
from unittest.mock import patch

import speaker_feed
import win_loopback


class SpeakerTests(unittest.TestCase):
    def test_float_mix_saturates_and_downmixes(self):
        samples=struct.pack("<8f",1.,1.,-1.,-1.,-.5,.5,.75,.25)
        self.assertEqual(win_loopback._mono(samples,2,True),
                         struct.pack("<4h",32767,-32768,0,16384))

    def test_wave_extensible(self):
        data=struct.pack("<HHIIHHHHI16s",65534,2,48000,384000,8,32,22,32,3,
                         bytes.fromhex("0300000000001000800000aa00389b71"))
        buf=c.create_string_buffer(data)
        self.assertEqual(win_loopback._format(c.addressof(buf)),(48000,8,2,True))

    def test_reject_cable_and_unknown_output(self):
        for result in (True,None):
            with patch.object(win_loopback.win_audio,'default_playback_is_cable',return_value=result):
                with self.assertRaises(RuntimeError):win_loopback._check_endpoint(None,None)

    def test_packet_duration_and_levels(self):
        data=struct.pack("<4h",1200,400,-32768,32767)
        for rate in (44100,48000):
            self.assertEqual(speaker_feed._packet(rate,data),(rate//2,struct.pack("<2h",800,-1)))
        self.assertEqual(speaker_feed._packet(24000,data),(24000,data))

    def test_short_chime_and_cleanup(self):
        closed=threading.Event()
        tone=struct.pack("<h",200)*480
        with patch.object(win_loopback,"OutputCapture") as source:
            source.return_value.__exit__.side_effect=lambda *args:closed.set()
            device=source.return_value.__enter__.return_value
            device.rate=48000
            chunks=iter([tone])
            device.read.side_effect=lambda:next(chunks,b"")
            feed=speaker_feed.SpeakerFeed()
            try:
                end=time.monotonic()+2
                while time.monotonic()<end:
                    packet=feed.pop()
                    if packet:break
                    time.sleep(.01)
                self.assertEqual(packet,(24000,tone[:480]))
                self.assertFalse(feed.failed)
            finally:
                feed.close()
                self.assertTrue(closed.wait(1))
            self.assertIsNone(feed.pop())

if __name__=="__main__":
    unittest.main()
