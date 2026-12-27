"""Run with python -B -m unittest -v test_server on the PC.

The test client uses a random loopback port. No Tailscale process, Windows
input, audio device, display capture, or phone is used by these tests.
"""

import asyncio
import importlib.util
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import AsyncMock, Mock, patch

ROOT = Path(__file__).resolve().parent
DEPS = Path(os.environ.get("LOCALAPPDATA", ".")) / "SkydiveRemote" / "packages"
if DEPS.is_dir():
    sys.path.insert(0, str(DEPS))

from aiohttp import WSMsgType
from aiohttp.test_utils import TestClient, TestServer, make_mocked_request

HOST = "hp.example.ts.net:9443"
LOGIN = "mobile@example.invalid"
IP = "100.64.0.45"
HEADERS = {"Host": HOST, "Origin": "https://" + HOST, "Tailscale-User-Login": LOGIN,
           "X-Forwarded-For": IP}
PCM = b"\x00\x00" * 960


class SimulatedStartError(Exception):
    pass


class RemoteTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.desk = Mock()
        self.desk.desktop_ready.return_value = True
        self.desk.capture.return_value = b"mock-frame"
        self.audio = Mock()
        self.audio.list_cables.return_value = ["test-cable"]
        self.audio.default_mic_is_cable.return_value = True
        self.audio.default_playback_is_cable.return_value = False
        self.player = self.audio.CablePlayer.return_value
        self.player.feed.return_value = True
        self.voice = Mock()
        self.voice.StartError = SimulatedStartError
        self.voice.start = AsyncMock(return_value="started")
        self.voice.stop = AsyncMock(return_value="stopped")
        self.readers = Mock()
        self.reader = self.readers.Replies.return_value
        self.reader.next_events.return_value = []
        # Substitute all hardware and desktop integrations before loading server.py.
        spec = importlib.util.spec_from_file_location("simulated_server", ROOT / "server.py")
        self.server = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, win_audio=self.audio, win_desktop=self.desk, voice_start=self.voice,
                        reply_reader=self.readers):
            spec.loader.exec_module(self.server)
        self.server.ts = Mock(side_effect=AssertionError("Unexpected Tailscale call"))
        self.feed = Mock(ready=True, failed=False)
        self.feed.pop.return_value = None
        self.server.SpeakerFeed = Mock(return_value=self.feed)
        self.hub = self.server.Hub(HOST, LOGIN, {IP})
        self.hub.ready = True
        self.client = TestClient(TestServer(self.hub.app(), host="127.0.0.1"), trust_env=False)
        await self.client.start_server()
        self.addAsyncCleanup(self.client.close)

    async def event(self, ws, expected):
        async with asyncio.timeout(3):
            while True:
                msg = await ws.receive()
                if msg.type == WSMsgType.BINARY:
                    self.assertEqual(msg.data, b"mock-frame")
                    continue
                self.assertEqual(msg.type, WSMsgType.TEXT, msg)
                obj = msg.json()
                if obj.get("event") in ("flow", "devices") and obj["event"] != expected:
                    continue
                self.assertEqual(obj.get("event"), expected, obj)
                return obj

    async def connect(self, code, expected="paired"):
        ws = await self.client.ws_connect("/live", headers=HEADERS)
        await ws.send_json({"credential": code})
        response = await self.event(ws, expected)
        return ws, response

    async def command(self, ws, action, event, **data):
        await ws.send_json({"action": action, **data})
        return await self.event(ws, event)

    async def closed(self, ws):
        async with asyncio.timeout(3):
            while True:
                msg = await ws.receive()
                if msg.type in (WSMsgType.CLOSE, WSMsgType.CLOSED):
                    break
                self.assertIn(msg.type, (WSMsgType.BINARY, WSMsgType.TEXT))
            while self.hub.ws is not None:
                await asyncio.sleep(0.01)

    async def test_access_requires_origin_identity_host_and_observed_peer(self):
        for key, value in (
            ("Host", "other.example.ts.net:9443"), ("Origin", "https://example.invalid"),
            ("Origin", None), ("Tailscale-User-Login", None),
            ("Tailscale-User-Login", "other@example.invalid"), ("X-Forwarded-For", None),
            ("X-Forwarded-For", "invalid"), ("X-Forwarded-For", "100.64.0.99"),
            ("X-Forwarded-For", IP + ", 100.64.0.99"),
        ):
            with self.subTest(header=key, value=value):
                headers = {**HEADERS, key: value}
                if value is None:
                    del headers[key]
                async with self.client.get("/live", headers=headers) as r:
                    self.assertEqual(r.status, 403)
        remote = make_mocked_request("GET", "/live", headers=HEADERS).clone(remote="192.0.2.1")
        self.assertFalse(self.server.allowed_client(remote, HOST, LOGIN, {IP}))
        self.hub.ready = False
        async with self.client.get("/live", headers=HEADERS) as r:
            self.assertEqual(r.status, 403)
        self.desk.capture.assert_not_called()

    async def test_output_requires_opt_in_and_closes_on_lock(self):
        ws, _ = await self.connect(self.hub.pin)
        self.server.SpeakerFeed.assert_not_called()
        self.assertFalse(self.hub.snapshot()["sound"])
        reply = await self.command(ws,"speaker","speakerState",enabled=True,streamId=4)
        self.assertTrue(reply["enabled"])
        self.assertTrue(self.hub.snapshot()["sound"])
        self.audio.CablePlayer.assert_not_called()
        self.desk.desktop_ready.return_value = False
        self.feed.pop.return_value = (24000,bytes(1920))
        await self.event(ws,"locked")
        await self.closed(ws)
        self.feed.close.assert_called_once()
        self.assertIsNone(self.hub.speaker)

    async def test_output_unavailable_does_not_disconnect_or_start_voice(self):
        ws, _ = await self.connect(self.hub.pin)
        for output in (None,True):
            self.audio.default_playback_is_cable.return_value = output
            reply = await self.command(ws,"speaker","speakerState",enabled=True,streamId=1)
            self.assertFalse(reply["enabled"])
        self.server.SpeakerFeed.assert_not_called()
        self.audio.default_playback_is_cable.return_value = False
        self.feed.failed = True
        reply = await self.command(ws,"speaker","speakerState",enabled=True,streamId=2)
        self.assertFalse(reply["enabled"])
        await self.command(ws,"ping","pong")
        self.feed.close.assert_called_once()
        self.assertIsNone(self.hub.speaker)
        self.voice.start.assert_not_awaited()
        await ws.close()

    async def test_revocation_tears_down_output(self):
        ws, _ = await self.connect(self.hub.pin)
        await self.command(ws,"speaker","speakerState",enabled=True,streamId=1)
        self.hub.revoke()
        await self.closed(ws)
        self.feed.close.assert_called()
        self.assertIsNone(self.hub.speaker)

    async def test_pairing_rejects_bad_expired_and_rate_limited_codes(self):
        for code in ("invalid", None, [], "\u2603"):
            ws, _ = await self.connect(code, "denied")
            await ws.close()
        self.hub.until = 0
        ws, _ = await self.connect(self.hub.pin, "denied")
        await ws.close()
        self.hub.rotate()
        self.hub.attempts.clear()
        for _ in range(6):
            self.assertFalse(self.hub.check("invalid"))
        self.assertFalse(self.hub.check(self.hub.secret))
        self.assertIsNone(self.hub.ws)
        self.desk.capture.assert_not_called()
        self.audio.CablePlayer.assert_not_called()

    async def test_pairing_is_exclusive_and_disconnect_revokes_credentials(self):
        pin, qr = self.hub.pin, self.hub.secret
        ws, hello = await self.connect(pin)
        self.assertTrue(hello["resume"])
        self.assertFalse(self.hub.snapshot()["qr"])
        self.assertFalse(self.hub.snapshot()["pin"])
        other, _ = await self.connect(hello["resume"], "denied")
        await other.close()
        await self.command(ws, "ping", "pong")
        await ws.send_json({"action": "disconnect"})
        await self.closed(ws)
        for value in (pin, qr, hello["resume"]):
            self.assertFalse(self.hub.check(value))
        self.assertTrue(self.hub.snapshot()["qr"])

    async def test_reader_is_opt_in_and_samples_existing_capture(self):
        ws, _ = await self.connect(self.hub.pin)
        self.assertEqual(await ws.receive_bytes(timeout=2),b"mock-frame")
        await ws.send_json({"action":"reader","enabled":1})
        await self.command(ws,"ping","pong")
        self.readers.Replies.assert_not_called()
        self.assertEqual(len(self.desk.capture.call_args.args),2)
        def capture(width,quality,sample=None):
            if sample is not None:sample("synthetic screen")
            return b"mock-frame"
        self.desk.capture.side_effect=capture
        bubble={"event":"reply","id":1,"png":"mock-image"}
        text={"event":"replyText","id":1,"text":"An example reply"}
        batches=[[bubble,text]]
        self.reader.next_events.side_effect=lambda:batches.pop() if batches and self.reader.sample.called else []
        for _ in range(2):await ws.send_json({"action":"reader","enabled":True})
        await ws.send_json({"action":"ack"})
        self.assertEqual(await self.event(ws,"reply"),bubble)
        self.assertEqual(await self.event(ws,"replyText"),text)
        self.readers.Replies.assert_called_once_with()
        self.reader.sample.assert_called_once_with("synthetic screen")
        await ws.send_json({"action":"reader","enabled":False})
        await self.command(ws,"ping","pong")
        self.reader.close.assert_called_once()
        await ws.send_json({"action":"ack"})
        self.assertEqual(await ws.receive_bytes(timeout=2),b"mock-frame")
        self.assertEqual(len(self.desk.capture.call_args.args),2)
        self.reader.sample.assert_called_once()
        await ws.close()

    async def test_reader_disable_discards_slow_results_without_blocking_controls(self):
        ws, _ = await self.connect(self.hub.pin)
        started, release = threading.Event(), threading.Event()
        def slow_read():
            started.set()
            release.wait(3)
            return [{"event":"reply","text":"stale"}]
        self.reader.next_events.side_effect=slow_read
        fresh=Mock()
        fresh.next_events.return_value=[{"event":"reply","text":"fresh"}]
        self.readers.Replies.side_effect=[self.reader,fresh]
        try:
            await ws.send_json({"action":"reader","enabled":True})
            async with asyncio.timeout(2):
                while not started.is_set():await asyncio.sleep(.01)
            await self.command(ws,"talk","sending")
            await self.command(ws,"mute","muted")
            await ws.send_json({"action":"reader","enabled":False})
            await ws.send_json({"action":"reader","enabled":True})
            await self.command(ws,"ping","pong")
            self.reader.close.assert_called_once()
        finally:
            release.set()
        self.assertEqual((await self.event(ws,"reply"))["text"],"fresh")
        await ws.send_json({"action":"disconnect"})
        await self.closed(ws)
        fresh.close.assert_called_once()

    async def test_reader_lock_discards_pending_reply(self):
        ws, _ = await self.connect(self.hub.pin)
        def lock_while_reading():
            self.desk.desktop_ready.return_value=False
            return [{"event":"reply","text":"stale"}]
        self.reader.next_events.side_effect=lock_while_reading
        await ws.send_json({"action":"reader","enabled":True})
        await self.event(ws,"locked")
        await self.closed(ws)
        self.reader.close.assert_called_once()

    async def test_reader_is_new_on_resume_and_closes_on_revoke(self):
        ws, hello = await self.connect(self.hub.pin)
        await ws.send_json({"action":"reader","enabled":True})
        await self.command(ws,"ping","pong")
        await ws.send_json({"action":"pause"})
        await self.closed(ws)
        self.reader.close.assert_called_once()
        fresh=Mock()
        fresh.next_events.return_value=[]
        self.readers.Replies.return_value=fresh
        ws, _ = await self.connect(hello["resume"])
        self.readers.Replies.assert_called_once()
        await ws.send_json({"action":"reader","enabled":True})
        await self.command(ws,"ping","pong")
        self.assertEqual(self.readers.Replies.call_count,2)
        self.hub.revoke()
        await self.closed(ws)
        fresh.close.assert_called_once()

    async def test_reader_exception_is_safe_and_does_not_end_remote(self):
        ws, _ = await self.connect(self.hub.pin)
        self.reader.next_events.side_effect=RuntimeError("private text")
        err=await self.command(ws,"reader","readerError",enabled=True)
        self.assertNotIn("private",str(err))
        self.reader.close.assert_called_once()
        await self.command(ws,"ping","pong")
        await self.command(ws,"talk","sending")
        await ws.close()

    async def test_reader_sample_failure_keeps_desktop_stream_running(self):
        ws, _ = await self.connect(self.hub.pin)
        await self.command(ws,"ping","pong")
        def capture(width,quality,sample=None):
            if sample is not None:raise ValueError("synthetic failure")
            return b"mock-frame"
        self.desk.capture.side_effect=capture
        await ws.send_json({"action":"reader","enabled":True})
        await ws.send_json({"action":"ack"})
        await self.event(ws,"readerError")
        self.reader.close.assert_called_once()
        self.assertEqual(await ws.receive_bytes(timeout=2),b"mock-frame")
        await self.command(ws,"ping","pong")
        await ws.close()

    async def test_input_requires_explicit_control_and_resets_on_resume(self):
        ws, hello = await self.connect(self.hub.secret)
        inputs = [dict(action="tap", x=.2, y=.5), dict(action="text", text="hello"),
                  dict(action="scroll", x=.1, y=.4, steps=1), dict(action="key", key="left")]
        functions = [self.desk.click, self.desk.type_text, self.desk.scroll, self.desk.key]

        async def send_inputs():
            for message in inputs:
                await ws.send_json(message)
            await self.command(ws, "ping", "pong")

        await send_inputs()
        self.assertTrue(all(not fn.called for fn in functions))
        reply = await self.command(ws, "control", "control", enabled=True)
        self.assertTrue(reply["enabled"])
        await send_inputs()
        self.assertTrue(all(fn.call_count == 1 for fn in functions))
        await self.command(ws, "control", "control", enabled=False)
        await send_inputs()
        self.assertTrue(all(fn.call_count == 1 for fn in functions))
        await self.command(ws, "control", "control", enabled=True)
        await ws.send_json({"action": "pause"})
        await self.closed(ws)
        ws, resumed = await self.connect(hello["resume"])
        self.assertNotEqual(resumed["resume"], hello["resume"])
        await send_inputs()
        self.assertTrue(all(fn.call_count == 1 for fn in functions))
        await ws.close()

    async def test_gesture_authorization_and_drag_release(self):
        ws, hello = await self.connect(self.hub.secret)
        self.assertEqual(hello["gestures"],12)
        async def send(action, **kwargs):
            await ws.send_json(dict(action=action,**kwargs))
        async def sync():
            await self.command(ws,"ping","pong")
        point=dict(x=.2,y=.4)
        await send("rightClick",**point)
        await send("scroll",**point,steps=2,axis="horizontal")
        await send("dragStart",**point)
        await sync()
        for fn in (self.desk.right_click,self.desk.scroll,self.desk.drag_start):fn.assert_not_called()
        await self.command(ws,"control","control",enabled=True)
        await send("rightClick",**point)
        await send("scroll",**point,steps=2,axis="horizontal")
        await send("scroll",**point,steps=-2)
        await send("dragStart",**point)
        await send("dragMove",x=.3,y=.5)
        await send("dragEnd",x=.4,y=.6)
        await sync()
        self.desk.right_click.assert_called_once_with(.2,.4)
        self.assertEqual([call.args for call in self.desk.scroll.call_args_list],[(.2,.4,2,"horizontal"),(.2,.4,-2)])
        self.desk.drag_start.assert_called_once_with(.2,.4)
        self.assertEqual([call.args for call in self.desk.drag_move.call_args_list],[(.3,.5),(.4,.6)])
        self.desk.drag_release.assert_called_once()
        await asyncio.sleep(1.05)
        await send("dragStart",**point)
        for _ in range(35):await send("dragMove",**point)
        await send("dragEnd")
        await sync()
        self.assertEqual(self.desk.drag_release.call_count,2)
        await asyncio.sleep(1.05)
        await send("dragStart",**point)
        await self.command(ws,"control","control",enabled=False)
        self.assertEqual(self.desk.drag_release.call_count,3)
        await self.command(ws,"control","control",enabled=True)
        await send("dragStart",**point)
        await sync()
        await asyncio.sleep(2.3)
        await sync()
        self.assertEqual(self.desk.drag_release.call_count,4)
        await send("dragStart",**point)
        await sync()
        await ws.close()
        async with asyncio.timeout(3):
            while self.desk.drag_release.call_count!=5:await asyncio.sleep(.01)

    async def test_opt_in_reconnect_ends_with_device_revocation(self):
        ws, hello = await self.connect(self.hub.pin)
        self.assertEqual(hello["remember"],0)
        reply=await self.command(ws,"remember","remember",enabled=True)
        self.assertGreater(reply["seconds"],28000)
        await ws.send_json({"action":"pause"})
        await self.closed(ws)
        self.hub.refresh_pairing()
        real_clock=self.server.clock
        self.server.clock=lambda:real_clock()+3600
        self.assertTrue(self.hub.check(hello["resume"]))
        ws, again = await self.connect(hello["resume"])
        self.assertGreater(again["remember"],23500)
        self.assertNotEqual(again["resume"],hello["resume"])
        self.hub.revoke()
        await self.closed(ws)
        self.assertFalse(self.hub.check(again["resume"]))

    async def test_opt_in_reconnect_expires(self):
        ws, hello = await self.connect(self.hub.pin)
        await self.command(ws,"remember","remember",enabled=True)
        await ws.send_json({"action":"pause"})
        await self.closed(ws)
        real_clock=self.server.clock
        self.server.clock=lambda:real_clock()+8*3600+30
        self.assertFalse(self.hub.check(hello["resume"]))

    async def test_passkey_enrollment_needs_a_fresh_pair_and_is_time_limited(self):
        with tempfile.TemporaryDirectory() as tmp:
            record=Path(tmp)/"phone.json"
            self.hub.key.path=record
            ws,hello=await self.connect(self.hub.secret)
            opts=hello["enroll"]
            self.assertEqual(opts["rp"]["id"],HOST.split(":")[0])
            self.assertEqual(opts["authenticatorSelection"]["userVerification"],"required")
            self.assertEqual(opts["authenticatorSelection"]["authenticatorAttachment"],"platform")
            await ws.send_json({"action":"pause"})
            await self.closed(ws)
            ws,again=await self.connect(hello["resume"])
            self.assertIsNone(again["enroll"])
            await self.command(ws,"enroll","enrollError",registration={})
            self.assertFalse(record.exists())
            await ws.send_json({"action":"disconnect"})
            await self.closed(ws)
            ws,hello=await self.connect(self.hub.pin)
            real=self.server.clock
            self.server.clock=lambda:real()+305
            await ws.send_json({"action":"ping"})
            await self.event(ws,"pong")
            with patch.object(self.hub.key,"register") as register:
                await self.command(ws,"enroll","enrollError",registration={})
                register.assert_not_called()
            await ws.close()

    async def test_passkey_policy_device_check_and_local_revocation(self):
        pin=self.hub.pin
        self.hub.ips={IP:"phone","100.64.0.77":"other"}
        self.hub.key.record=dict(host=HOST,login=LOGIN,peer="phone",id="dGVzdA",user="dXNlcg",key="a2V5",count=0)
        self.assertFalse(self.hub.snapshot()["qr"])
        self.assertFalse(self.hub.check(pin))
        denied,_=await self.connect(pin,"denied")
        await denied.close()
        async with self.client.get("/access",headers=HEADERS) as r:
            self.assertEqual(r.status,403)
        headers={**HEADERS,"X-Remote-Access":"1"}
        async with self.client.get("/access",headers={**headers,"X-Forwarded-For":"100.64.0.77"}) as r:
            self.assertIsNone((await r.json())["options"])
        async with self.client.get("/access",headers=headers) as r:
            opts=(await r.json())["options"]
            self.assertEqual(opts["userVerification"],"required")
            self.assertEqual(opts["rpId"],"hp.example.ts.net")
        self.assertIn(opts["challenge"], self.hub.key.pending)
        self.hub.forget()
        self.assertEqual(self.hub.key.pending,{})
        self.assertFalse(self.hub.key.enabled)
        self.assertNotEqual(self.hub.pin,pin)
        self.assertTrue(self.hub.snapshot()["qr"])
        self.desk.capture.assert_not_called()

    async def test_windows_recovery_only_for_enrolled_peer_and_verified_marker(self):
        import json
        self.hub.ips={IP:"phone","100.64.0.77":"other"}
        self.hub.key.record=dict(host=HOST,login=LOGIN,peer="phone",id="dGVzdA",user="dXNlcg",key="a2V5",count=0)
        self.desk.desktop_ready.return_value=False
        headers={**HEADERS,"X-Remote-Access":"1"}
        with tempfile.TemporaryDirectory() as tmp:
            self.hub.recovery_path=Path(tmp)/"recovery.json"
            async def access(h=headers):
                async with self.client.get("/access",headers=h) as r:
                    self.assertEqual(r.status,200)
                    return await r.json()
            v=await access()
            self.assertFalse(v["desktopAvailable"])
            self.assertTrue(v["recoveryEligible"])
            self.assertIsNone(v["options"])
            self.assertIsNone(v["recoveryAddress"])
            record=dict(verified=True,peer="phone",credentialId="dGVzdA",host=HOST,phone=IP,address="100.65.0.1",port=21118)
            def write(**changes):
                self.hub.recovery_path.write_text(json.dumps(dict(record,**changes)),encoding="utf-8")
            write()
            self.assertEqual((await access())["recoveryAddress"],"100.65.0.1:21118")
            for changes in (dict(verified=False),dict(peer="other"),dict(credentialId="wrong"),dict(phone="100.64.0.77"),dict(address="192.168.0.2"),dict(port=80)):
                write(**changes)
                self.assertIsNone((await access())["recoveryAddress"])
            write()
            other=await access({**headers,"X-Forwarded-For":"100.64.0.77"})
            self.assertFalse(other["recoveryEligible"])
            self.assertIsNone(other["desktopAvailable"])
            self.assertIsNone(other["recoveryAddress"])
            self.desk.desktop_ready.return_value=True
            v=await access()
            self.assertTrue(v["desktopAvailable"])
            self.assertIsNone(v["recoveryAddress"])
            self.assertIsNotNone(v["options"])
            self.desk.desktop_ready.return_value=False
            self.hub.forget()
            v=await access()
            self.assertIsNone(v["recoveryAddress"])
            self.assertFalse(v["recoveryEligible"])
        self.desk.capture.assert_not_called()
        self.desk.click.assert_not_called()

    async def test_unreadable_key_never_falls_back_to_pin(self):
        with tempfile.TemporaryDirectory() as tmp:
            record=Path(tmp)/"phone.json"
            record.write_text("not a registration",encoding="utf-8")
            hub=self.server.Hub(HOST,LOGIN,{IP},passkey_path=record)
            hub.ready=True
            self.assertTrue(hub.key.enabled)
            self.assertFalse(hub.snapshot()["pin"])
            self.assertFalse(hub.check(""))
            hub.forget()
            self.assertTrue(hub.snapshot()["pin"])
            self.assertFalse(record.exists())

    async def test_audio_routing_short_frames_mute_and_disconnect(self):
        ws, _ = await self.connect(self.hub.pin)
        await ws.send_bytes(PCM)
        await self.command(ws, "talk", "sending")
        self.player.feed.assert_not_called()
        await ws.send_bytes(b"bad")
        await ws.send_bytes(PCM)
        await self.command(ws, "mute", "muted")
        self.player.close.assert_called_once()
        await ws.send_bytes(PCM)
        await self.command(ws, "ping", "pong")
        self.player.feed.assert_called_once_with(PCM)
        await self.command(ws, "talk", "sending")
        await ws.send_json({"action": "disconnect"})
        await self.closed(ws)
        self.assertEqual(self.player.close.call_count, 2)
        self.assertIsNone(self.hub.audio)
        self.voice.start.assert_not_awaited()
        self.voice.stop.assert_not_awaited()

    async def pending_start(self, ws):
        entered, release, finished = asyncio.Event(), asyncio.Event(), asyncio.Event()

        async def start():
            entered.set()
            try:
                await release.wait()
                return "started"
            finally:
                finished.set()

        self.voice.start.side_effect = start
        await ws.send_json({"action":"talk", "startSkydive":True, "attemptId":7})
        await asyncio.wait_for(entered.wait(), 2)
        self.assertIsNone(self.hub.audio)
        return release, finished

    async def test_start_waits_for_skydive_and_skips_duplicate_and_competing_input(self):
        ws, _ = await self.connect(self.hub.pin)
        await self.command(ws, "control", "control", enabled=True)
        release, _ = await self.pending_start(ws)
        await ws.send_bytes(PCM)
        for message in [{"action":"open"}, {"action":"key","key":"enter"},
                        {"action":"tap","x":.2,"y":.5}, {"action":"talk"},
                        {"action":"talk","startSkydive":True}]:
            await ws.send_json(message)
        await self.command(ws, "ping", "pong")
        self.desk.open_skydive.assert_not_called()
        self.desk.key.assert_not_called()
        self.desk.click.assert_not_called()
        self.player.feed.assert_not_called()
        self.assertFalse(self.hub.snapshot()["mic"])
        release.set()
        response = await self.event(ws, "sending")
        self.assertEqual(response["attemptId"], 7)
        self.assertEqual(response["skydive"], "started")
        await ws.send_json({"action":"talk","startSkydive":True})
        await ws.send_bytes(PCM)
        await self.command(ws, "mute", "muted")
        self.player.feed.assert_called_once_with(PCM)
        self.player.close.assert_called_once()
        self.voice.start.assert_awaited_once_with()

    async def test_start_reports_existing_session_and_limits_rapid_retries(self):
        ws, _ = await self.connect(self.hub.pin)
        self.voice.start.return_value = "active"
        response = await self.command(ws, "talk", "sending", startSkydive=True, attemptId=1)
        self.assertEqual(response["skydive"], "active")
        await self.command(ws, "mute", "muted")
        response = await self.command(ws, "talk", "mute", startSkydive=True, attemptId=2)
        self.assertEqual(response["attemptId"], 2)
        self.assertIsNone(self.hub.audio)
        manual = await self.command(ws, "talk", "sending", startSkydive="true", attemptId=3)
        self.assertNotIn("skydive", manual)
        self.assertEqual(manual["attemptId"], 3)
        self.voice.start.assert_awaited_once_with()
        await ws.close()

    async def test_start_requires_safe_default_audio_and_working_cable(self):
        ws, _ = await self.connect(self.hub.pin)
        for mic, playback, cables in [
            (False,False,["c"]), (None,False,["c"]), (True,True,["c"]),
            (True,None,["c"]), (True,False,[]), (True,False,["c","c2"])
        ]:
            self.audio.list_cables.return_value = cables
            self.audio.default_mic_is_cable.return_value = mic
            self.audio.default_playback_is_cable.return_value = playback
            await self.command(ws, "talk", "mute", startSkydive=True)
            self.hub.starts.clear()
        self.audio.CablePlayer.assert_not_called()
        self.audio.list_cables.return_value = ["c"]
        self.audio.CablePlayer.side_effect = RuntimeError("busy")
        await self.command(ws, "talk", "mute", startSkydive=True)
        self.audio.CablePlayer.assert_called_once()
        self.voice.start.assert_not_awaited()
        self.assertIsNone(self.hub.audio)

    async def test_start_rechecks_route_before_audio(self):
        ws, _ = await self.connect(self.hub.pin)
        release, _ = await self.pending_start(ws)
        self.audio.default_mic_is_cable.return_value = False
        release.set()
        await self.event(ws, "mute")
        self.player.close.assert_called_once()
        self.assertIsNone(self.hub.audio)

    async def test_start_error_does_not_forward_and_manual_still_works(self):
        ws, _ = await self.connect(self.hub.pin)
        self.voice.start.side_effect = SimulatedStartError("Check the Skydive window.")
        result = await self.command(ws, "talk", "mute", startSkydive=True, attemptId=10)
        self.assertEqual(result["message"], "Check the Skydive window.")
        self.assertEqual(result["attemptId"], 10)
        self.player.close.assert_called_once()
        self.assertIsNone(self.hub.audio)
        await ws.send_bytes(PCM)
        await self.command(ws, "talk", "sending", startSkydive=False)
        self.voice.start.assert_awaited_once_with()
        self.player.feed.assert_not_called()

    async def test_start_timeout_releases_cable(self):
        ws, _ = await self.connect(self.hub.pin)
        self.server.START_TIMEOUT = .15
        _, finished = await self.pending_start(ws)
        result = await self.event(ws, "mute")
        self.assertEqual(result["attemptId"], 7)
        self.assertTrue(finished.is_set())
        self.player.close.assert_called_once()
        self.assertIsNone(self.hub.audio)

    async def test_mute_stop_and_enroll_cancel_pending_start(self):
        ws, _ = await self.connect(self.hub.pin)
        for action, event in [("mute","muted"), ("stop","stopped"), ("enroll","enrollError")]:
            self.hub.starts.clear()
            _, finished = await self.pending_start(ws)
            await self.command(ws, action, event)
            await asyncio.wait_for(finished.wait(), 2)
            await self.command(ws, "ping", "pong")
            self.assertIsNone(self.hub.audio)
            self.assertIsNone(self.hub.pending_talk)
        self.assertEqual(self.player.close.call_count, 3)
        self.voice.stop.assert_awaited_once_with()

    async def pending_stop(self, ws):
        entered, release, finished = asyncio.Event(), asyncio.Event(), asyncio.Event()

        async def stop():
            entered.set()
            try:
                await release.wait()
                return "stopped"
            finally:
                finished.set()

        self.voice.stop.side_effect = stop
        await ws.send_json({"action":"stop","attemptId":17})
        await asyncio.wait_for(entered.wait(), 2)
        self.assertIsNone(self.hub.audio)
        self.assertTrue(self.hub.snapshot()["stopping"])
        return release, finished

    async def test_stop_mutes_at_once_blocks_controls_and_keeps_ping_and_frames_alive(self):
        ws, _ = await self.connect(self.hub.pin)
        await self.command(ws, "control", "control", enabled=True)
        await self.command(ws, "talk", "sending")
        release, _ = await self.pending_stop(ws)
        self.player.close.assert_called_once_with()
        self.assertFalse(self.hub.snapshot()["mic"])
        previous_frames = self.desk.capture.call_count
        await ws.send_json({"action":"ack"})
        await ws.send_bytes(PCM)
        for msg in ({"action":"stop","attemptId":17}, {"action":"control","enabled":True},
                    {"action":"talk"}, {"action":"talk","startSkydive":True}, {"action":"open"},
                    {"action":"tap","x":.1,"y":.4}, {"action":"key","key":"enter"},
                    {"action":"scroll","x":.2,"y":.4,"steps":1}, {"action":"text","text":"hello"}):
            await ws.send_json(msg)
        await self.command(ws,"ping","pong")
        async with asyncio.timeout(2):
            while self.desk.capture.call_count<=previous_frames:await asyncio.sleep(.02)
        self.voice.stop.assert_awaited_once_with()
        self.voice.start.assert_not_awaited()
        self.player.feed.assert_not_called()
        self.audio.CablePlayer.assert_called_once_with()
        release.set()
        reply = await self.event(ws,"stopped")
        self.assertIs(reply["confirmed"],True)
        self.assertEqual(reply["attemptId"],17)
        self.assertIn("Skydive stopped",reply["message"])
        await ws.send_json({"action":"key","key":"enter"})
        await self.command(ws,"ping","pong")
        for function in (self.desk.key,self.desk.click,self.desk.scroll,self.desk.type_text,self.desk.open_skydive):
            function.assert_not_called()
        self.assertFalse(self.hub.snapshot()["stopping"])
        await self.command(ws,"talk","sending",startSkydive=True)

    async def test_stop_waits_for_start_cancellation_and_confirms_already_idle(self):
        ws, _ = await self.connect(self.hub.pin)
        _, finished = await self.pending_start(ws)
        async def stop():
            self.assertTrue(finished.is_set())
            self.player.close.assert_called_once_with()
            return "idle"
        self.voice.stop.side_effect = stop
        result = await self.command(ws,"stop","stopped",attemptId=10)
        self.assertIs(result["confirmed"],True)
        self.assertIn("already idle",result["message"])
        self.assertEqual(result["attemptId"],10)
        self.desk.key.assert_not_called()
        self.assertIsNone(self.hub.audio)

    async def test_stop_unavailable_and_unknown_results_never_claim_success(self):
        ws, _ = await self.connect(self.hub.pin)
        self.voice.stop.side_effect = [SimulatedStartError("Enable the mic shortcut."),
                                       RuntimeError("private detail"), "dispatched", None]
        for i in range(4):
            self.hub.stops.clear()
            await self.command(ws,"talk","sending")
            result = await self.command(ws,"stop","stopped",attemptId=i+1)
            self.assertIs(result["confirmed"],False)
            self.assertEqual(result["attemptId"],i+1)
            self.assertIn("unconfirmed",result["message"])
            if i==0:self.assertIn("Enable the mic shortcut.",result["message"])
            self.assertNotIn("private detail",result["message"])
            self.assertIsNone(self.hub.audio)
        self.desk.key.assert_not_called()

    async def test_stop_timeout_cancels_verification_without_hanging_link(self):
        ws, _ = await self.connect(self.hub.pin)
        self.server.STOP_TIMEOUT=.15
        _, finished=await self.pending_stop(ws)
        result=await self.event(ws,"stopped")
        self.assertFalse(result["confirmed"])
        self.assertEqual(result["attemptId"],17)
        self.assertTrue(finished.is_set())
        await self.command(ws,"ping","pong")
        self.assertIsNone(self.hub.pending_stop)
        self.desk.key.assert_not_called()

    async def test_stop_finishes_after_phone_pause_or_disconnect_before_repair(self):
        for action in ("pause","disconnect"):
            self.hub.stops.clear()
            ws, hello=await self.connect(self.hub.pin)
            release, finished=await self.pending_stop(ws)
            await ws.send_json({"action":action})
            await self.closed(ws)
            self.assertFalse(finished.is_set())
            key=hello["resume"] if action=="pause" else self.hub.pin
            other, failed=await self.connect(key,"denied")
            self.assertTrue(failed["busy"])
            await other.close()
            release.set()
            await asyncio.wait_for(finished.wait(),2)
            ws,_=await self.connect(key)
            await self.command(ws,"ping","pong")
            await ws.send_json({"action":"disconnect"})
            await self.closed(ws)
        self.assertEqual(self.voice.stop.await_count,2)
        self.desk.key.assert_not_called()

    async def test_stop_rejects_rapid_retries_and_skips_invalid_ids(self):
        ws,_=await self.connect(self.hub.pin)
        result=await self.command(ws,"stop","stopped",attemptId=True)
        self.assertNotIn("attemptId",result)
        await self.command(ws,"talk","sending")
        result=await self.command(ws,"stop","stopped",attemptId=3)
        self.assertFalse(result["confirmed"])
        self.assertEqual(result["attemptId"],3)
        self.assertIsNone(self.hub.audio)
        self.voice.stop.assert_awaited_once_with()
        self.desk.key.assert_not_called()

    async def test_hardware_lock_cancels_pending_stop(self):
        ws,_=await self.connect(self.hub.pin)
        _,finished=await self.pending_stop(ws)
        self.desk.desktop_ready.return_value=False
        await ws.send_json({"action":"ack"})
        await self.event(ws,"locked")
        await self.closed(ws)
        self.assertTrue(finished.is_set())
        self.assertIsNone(self.hub.pending_stop)
        self.desk.key.assert_not_called()

    async def test_pause_disconnect_and_revocation_cancel_pending_start(self):
        for action in ("pause","disconnect","revoke"):
            self.hub.starts.clear()
            ws, _ = await self.connect(self.hub.pin)
            _, finished = await self.pending_start(ws)
            if action == "revoke":
                self.hub.revoke()
            else:
                await ws.send_json({"action":action})
            await self.closed(ws)
            await asyncio.wait_for(finished.wait(), 2)
            self.assertIsNone(self.hub.audio)
            self.assertIsNone(self.hub.pending_talk)
        self.assertEqual(self.player.close.call_count, 3)
        self.voice.stop.assert_not_awaited()

    async def test_lock_cancels_pending_start(self):
        ws, _ = await self.connect(self.hub.pin)
        _, finished = await self.pending_start(ws)
        self.desk.desktop_ready.return_value = False
        await ws.send_json({"action":"ack"})
        await self.event(ws, "locked")
        await self.closed(ws)
        self.assertTrue(finished.is_set())
        self.player.close.assert_called_once()
        self.assertIsNone(self.hub.audio)

    async def test_expired_socket_cannot_finish_pending_start(self):
        ws, _ = await self.connect(self.hub.pin)
        release, _ = await self.pending_start(ws)
        real = self.server.clock
        self.server.clock = lambda: real() + 15
        release.set()
        await ws.send_json({"action":"ack"})
        await self.closed(ws)
        self.player.close.assert_called_once()
        self.assertIsNone(self.hub.audio)

    async def test_missing_unsafe_and_failed_cable(self):
        ws, _ = await self.connect(self.hub.pin)
        self.audio.list_cables.return_value = []
        await self.command(ws, "talk", "mute")
        self.audio.list_cables.return_value = ["test-cable"]
        self.audio.default_playback_is_cable.return_value = True
        await self.command(ws, "talk", "mute")
        self.audio.CablePlayer.assert_not_called()
        self.audio.default_playback_is_cable.return_value = False
        await self.command(ws, "talk", "sending")
        self.player.feed.side_effect = RuntimeError("simulated removal")
        await ws.send_bytes(PCM)
        await self.event(ws, "mute")
        self.player.close.assert_called_once()
        self.assertIsNone(self.hub.audio)
        await ws.close()

    async def test_revoke_at_pc_halts_active_stream(self):
        ws, hello = await self.connect(self.hub.secret)
        await self.command(ws, "talk", "sending")
        self.hub.revoke()
        await self.closed(ws)
        self.player.close.assert_called_once()
        self.assertFalse(self.hub.check(hello["resume"]))
        self.assertIsNone(self.hub.audio)

    async def test_audio_gap_and_idle_phone_timeouts(self):
        ws, hello = await self.connect(self.hub.pin)
        await self.command(ws, "talk", "sending")
        real_clock = self.server.clock
        self.server.clock = lambda: real_clock() + 3.2
        await ws.send_json({"action": "ack"})
        await self.event(ws, "mute")
        self.player.close.assert_called_once()
        self.assertIsNone(self.hub.audio)
        self.server.clock = lambda: real_clock() + 15
        await ws.send_json({"action": "ack"})
        await self.closed(ws)
        self.assertFalse(self.hub.check(hello["resume"]))

    async def test_quality_changes_only_use_defined_sizes(self):
        ws, _ = await self.connect(self.hub.pin)
        self.assertEqual(await ws.receive_bytes(timeout=3), b"mock-frame")
        self.desk.capture.assert_called_with(1024, 62)
        for quality in ("data", "invalid"):
            await ws.send_json({"action": "quality", "value": quality})
            await ws.send_json({"action": "ack"})
            self.assertEqual(await ws.receive_bytes(timeout=3), b"mock-frame")
            self.desk.capture.assert_called_with(640, 45)
        await ws.close()

    async def test_frame_ack_and_lock_terminate_session(self):
        ws, hello = await self.connect(self.hub.pin)
        await self.command(ws, "talk", "sending")
        self.assertEqual(await ws.receive_bytes(timeout=3), b"mock-frame")
        self.desk.desktop_ready.return_value = False
        await ws.send_json({"action": "ack"})
        await self.event(ws, "locked")
        await self.closed(ws)
        self.player.close.assert_called_once()
        self.assertFalse(self.hub.check(hello["resume"]))

    async def test_device_error_does_not_shut_down_host(self):
        self.audio.list_cables.side_effect=OSError("device unplugged")
        self.assertFalse(self.server.details()["voiceReady"])
        ws,_=await self.connect(self.hub.pin)
        await self.command(ws,"ping","pong")
        self.audio.list_cables.side_effect=None
        self.assertTrue(self.server.details()["voiceReady"])

    async def test_tailscale_arrives_after_signin(self):
        report = Mock()
        expected = (HOST, LOGIN, {IP})
        self.server.identity = Mock(side_effect=[RuntimeError("starting"), expected])
        self.assertEqual(await self.server.wait_for_identity(self.hub.exit, report), expected)
        report.assert_called_once()

    async def test_cancel_while_tailscale_is_starting(self):
        self.server.identity = Mock(side_effect=RuntimeError("offline"))
        answer = await self.server.wait_for_identity(self.hub.exit,lambda _:self.hub.exit.set())
        self.assertIsNone(answer)
        self.server.identity.assert_called_once()

    async def test_host_start_only_opens_closed_app_once(self):
        self.desk.toolbar.side_effect=[Mock(phase="closed"), Mock(phase="closed"), Mock(phase="idle")]
        await self.server.prepare_skydive(self.hub)
        self.desk.open_skydive.assert_called_once_with()
        self.assertIn("detected", self.hub.app_status)
        self.voice.start.assert_not_awaited()
        self.audio.CablePlayer.assert_not_called()

    async def test_host_start_leaves_running_skydive_alone(self):
        for phase in ("idle","active"):
            self.desk.toolbar.return_value=Mock(phase=phase)
            await self.server.prepare_skydive(self.hub)
        self.desk.open_skydive.assert_not_called()
        self.voice.start.assert_not_awaited()

    async def test_host_start_waits_for_windows_and_respects_exit(self):
        self.desk.desktop_ready.return_value=False
        task=asyncio.create_task(self.server.prepare_skydive(self.hub))
        await asyncio.sleep(0)
        self.assertIn("unlock",self.hub.app_status)
        self.hub.exit.set()
        await task
        self.desk.open_skydive.assert_not_called()

    async def test_failed_activation_does_not_break_the_remote(self):
        self.desk.toolbar.return_value=Mock(phase="closed")
        self.desk.open_skydive.side_effect=OSError("Unavailable")
        await self.server.prepare_skydive(self.hub)
        self.assertIn("Open Skydive",self.hub.app_status)
        self.assertTrue(self.hub.ready)
        self.voice.start.assert_not_awaited()

    async def test_setup_blocks_startup_and_open_without_touching_audio(self):
        self.desk.toolbar.return_value=Mock(phase="setup")
        self.voice.SETUP="Complete Set Up Skydive on the PC."
        await self.server.prepare_skydive(self.hub)
        self.assertIn("Set Up Skydive",self.hub.app_status)
        ws,_=await self.connect(self.hub.pin)
        response=await self.command(ws,"open","error")
        self.assertTrue(response["openFailed"])
        self.assertEqual(response["message"],self.voice.SETUP)
        self.desk.open_skydive.assert_not_called()
        self.voice.start.assert_not_awaited()
        self.audio.CablePlayer.assert_not_called()
        await ws.close()

    async def test_open_waits_for_toolbar_without_starting_audio(self):
        ws, _ = await self.connect(self.hub.pin)
        view = {"cx": .5, "mic": .57, "y": .04}
        self.desk.skydive_view.side_effect = [None, view]
        response = await self.command(ws, "open", "opened")
        self.assertEqual(response["view"], view)
        self.assertEqual(self.desk.skydive_view.call_count, 2)
        self.desk.open_skydive.assert_called_once_with()
        self.voice.start.assert_not_awaited()
        self.audio.CablePlayer.assert_not_called()

    async def test_open_timeout_reports_failure_and_keeps_link_alive(self):
        ws, _ = await self.connect(self.hub.pin)
        self.desk.skydive_view.return_value = None
        with patch.object(self.server, "OPEN_POLLS", 2):
            response = await self.command(ws, "open", "error")
        self.assertIs(response["openFailed"], True)
        self.assertTrue(response["message"])
        self.assertEqual(self.desk.skydive_view.call_count, 2)
        self.voice.start.assert_not_awaited()
        await self.command(ws, "ping", "pong")

    async def test_stop_and_disconnect_cancel_pending_open(self):
        for action in ("stop", "disconnect"):
            with self.subTest(action=action):
                ws, _ = await self.connect(self.hub.pin)
                self.desk.skydive_view.return_value = None
                self.desk.skydive_view.reset_mock()
                await ws.send_json({"action": "open"})
                async with asyncio.timeout(2):
                    while not self.desk.skydive_view.called:
                        await asyncio.sleep(.01)
                if action == "stop":
                    result = await self.command(ws, "stop", "stopped", attemptId=45)
                    self.assertTrue(result["confirmed"])
                else:
                    await ws.send_json({"action": "disconnect"})
                    await self.closed(ws)
                # A toolbar appearing after cancellation must not trigger another
                # poll or a late "opened" event on a still-connected phone.
                calls = self.desk.skydive_view.call_count
                self.desk.skydive_view.return_value = {"cx": .5, "mic": .57, "y": .04}
                await asyncio.sleep(.45)
                self.assertEqual(self.desk.skydive_view.call_count, calls)
                if action == "stop":
                    await self.command(ws, "ping", "pong")
                    await ws.send_json({"action": "disconnect"})
                    await self.closed(ws)
        self.voice.stop.assert_awaited_once_with()
        self.voice.start.assert_not_awaited()


if __name__ == "__main__":
    unittest.main(verbosity=2)
