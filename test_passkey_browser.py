"""Run with python -B test_passkey_browser.py. Uses an isolated Edge profile,
a disposable platform authenticator, a loopback port and synthetic audio/video.
No PC desktop capture, Tailscale, physical passkey or input device is used.
"""

import asyncio
from contextlib import asynccontextmanager
import importlib.util
import io
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, Mock, patch

sys.path.insert(0, str(Path.home() / "AppData" / "Local" / "Temp" / "SkydiveRemote-qa"))
sys.path.insert(0, str(Path.home() / "AppData" / "Local" / "SkydiveRemote" / "packages"))

from aiohttp import web
from PIL import Image
from playwright.async_api import async_playwright


PEER = "100.64.0.45"
frame = io.BytesIO()
Image.new("RGB", (1024, 576), (20, 39, 63)).save(frame, "JPEG")
desk, audio = Mock(), Mock()
desk.desktop_ready.return_value = True
desk.capture.return_value = frame.getvalue()
audio.default_playback_is_cable.return_value = False
audio.default_mic_is_cable.return_value = True
audio.list_cables.return_value = ["Mock cable"]
audio.CablePlayer.return_value.feed.return_value = True
spec = importlib.util.spec_from_file_location("mock_passkey_server", Path(__file__).with_name("server.py"))
server = importlib.util.module_from_spec(spec)
voice = Mock(start=AsyncMock(return_value="started"), stop=AsyncMock(return_value="idle"),
             StartError=RuntimeError)
reader = Mock()
reader.Replies.return_value.next_events.return_value = []
with patch.dict(sys.modules, win_desktop=desk, win_audio=audio, voice_start=voice, reply_reader=reader):
    spec.loader.exec_module(server)
server.ts = Mock(side_effect=AssertionError("Tailscale is outside the test"))
server.SpeakerFeed = Mock(return_value=Mock(ready=True,failed=False))
server.SpeakerFeed.return_value.pop.return_value = None


@asynccontextmanager
async def mock_host(keyfile):
    # Localhost is the relying party. A new port also isolates page storage.
    host = server.Hub("localhost", "test", {PEER: "test-iphone"}, passkey_path=keyfile)
    host.ready = True
    host.access_failures = host.access_checks = 0
    app = host.app()

    @web.middleware
    async def proxy(req, handler):
        if req.remote != "127.0.0.1" or req.host != authority:
            raise web.HTTPForbidden()
        if req.path == "/access":
            host.access_checks += 1
            if host.access_failures:
                host.access_failures -= 1
                raise web.HTTPServiceUnavailable()
        headers = req.headers.copy()
        headers.update({"Host": "localhost", "X-Forwarded-For": PEER, "Tailscale-User-Login": "test"})
        return await handler(req.clone(headers=headers))

    app.middlewares.append(proxy)
    runner = web.AppRunner(app, access_log=None, shutdown_timeout=1)
    await runner.setup()
    try:
        await web.TCPSite(runner, "127.0.0.1", 0).start()
        authority = f"localhost:{runner.addresses[0][1]}"
        host.url = "http://" + authority
        yield host
    finally:
        if host.ws is not None:
            await host.ws.close()
        await runner.cleanup()


async def disconnected(host):
    async with asyncio.timeout(5):
        while host.ws is not None:
            await asyncio.sleep(.02)
    assert host.audio is None


async def verify_view(page, host):
    await page.locator("#remote").wait_for()
    await page.locator('#screen[width="1024"]').wait_for()
    assert await page.get_attribute("#touch", "aria-pressed") == "false"
    assert await page.get_attribute("#sound", "aria-pressed") == "false"
    assert host.speaker is None
    assert await page.inner_text("#audioState") == "Mic off"
    assert host.audio is None and host.ws is not None
    await page.tap("#stage")
    desk.click.assert_not_called()


async def exercise(page, keyfile):
    cdp = await page.context.new_cdp_session(page)
    await cdp.send("WebAuthn.enable")
    await cdp.send("WebAuthn.addVirtualAuthenticator", {"options": {
        "protocol": "ctap2", "transport": "internal", "hasResidentKey": True,
        "hasUserVerification": True, "isUserVerified": True, "automaticPresenceSimulation": True,
    }})
    assertions = []
    cdp.on("WebAuthn.credentialAsserted", lambda _: assertions.append(True))

    async def unlock(host):
        await page.locator("#unlock").wait_for()
        assert await page.is_hidden("#remote")
        previous = len(assertions)
        await page.tap("#unlock")
        await verify_view(page, host)
        assert len(assertions) > previous, "Expected a new passkey assertion"

    async with mock_host(keyfile) as host:
        await page.goto(host.url)
        await page.fill("#pin", host.pin)
        await page.tap("#join")
        await verify_view(page, host)
        await page.tap("#saveKey")
        await page.locator("#keySaved").wait_for()
        assert keyfile.is_file()
        print("PASS: initial code and virtual platform passkey enrollment")

        await page.tap("#pause")
        await disconnected(host)
        await page.evaluate("() => { sessionStorage.clear(); localStorage.clear(); }")
        await page.goto(host.url+"/?v=11")
        await unlock(host)
        assert "v11" in await page.inner_text("#subtitle")
        assert await page.is_visible("#autoStart") and await page.is_checked("#autoStart")
        print("PASS: unlock after clearing browser storage")

        await page.tap("#touch")
        await page.locator("#stage.enabled").wait_for()
        await page.tap("#sound")
        await page.locator('#sound[aria-pressed="true"]').wait_for()
        voice.start.assert_not_awaited()
        await page.tap("#talk")
        await page.locator("#delivery", has_text="received").wait_for()
        voice.start.assert_awaited_once()
        assert host.audio is not None
        assert host.speaker is not None
        # Headless pages may stay visible when switching tabs. Simulate the
        # browser's visibility events on our own page and inspect both ends.
        await page.evaluate("""() => {
            Object.defineProperty(document, 'hidden', {configurable:true, value:true});
            Object.defineProperty(document, 'visibilityState', {configurable:true, value:'hidden'});
            document.dispatchEvent(new Event('visibilitychange'));
        }""")
        await disconnected(host)
        assert await page.is_hidden("#remote")
        audio.CablePlayer.return_value.close.assert_called()
        server.SpeakerFeed.return_value.close.assert_called()
        assert host.speaker is None
        await page.evaluate("""() => {
            delete document.hidden;
            delete document.visibilityState;
            document.dispatchEvent(new Event('visibilitychange'));
        }""")
        await unlock(host)
        voice.start.assert_awaited_once()
        print("PASS: app switch pauses audio and requires unlock with control and microphone off")

        # Lose the live connection while the host is recovering. The phone
        # should retry just /access and wait for a fresh, user-initiated unlock.
        checks, previous = host.access_checks, len(assertions)
        host.access_failures = 2
        host.revoke()
        await page.locator("#pairMsg", has_text="Retrying in 2 seconds").wait_for()
        assert await page.is_visible("#retryAccess") and await page.is_disabled("#unlock")
        await page.locator("#pairMsg", has_text="Retrying in 4 seconds").wait_for()
        await page.locator("#unlock:enabled").wait_for()
        assert host.access_checks == checks + 3
        assert len(assertions) == previous and await page.is_hidden("#remote")
        assert await page.is_hidden("#retryAccess") and await page.is_hidden("#pin")
        assert host.ws is None and host.audio is None
        voice.start.assert_awaited_once()
        await unlock(host)
        print("PASS: 503 recovery refreshes access without unlocking or resuming voice")

        await page.reload()
        await disconnected(host)
        await unlock(host)
        voice.stop.assert_not_awaited()
        stop_ready = asyncio.Event()
        async def wait_for_idle():
            await stop_ready.wait()
            return "idle"
        voice.stop.side_effect = wait_for_idle
        await page.tap("#halt")
        await page.wait_for_selector('#stopStatus[data-state="pending"]')
        async with asyncio.timeout(4):
            while not voice.stop.await_count:
                await asyncio.sleep(.02)
        await page.tap("#disconnect")
        await page.wait_for_selector('#stopStatus[data-state="unconfirmed"]')
        stop_ready.set()
        await disconnected(host)
        async with asyncio.timeout(4):
            while host.pending_stop is not None:
                await asyncio.sleep(.02)
        assert await page.is_visible('#stopStatus[data-state="unconfirmed"]')
        assert await page.inner_text('#stopTitle') == "Stop unconfirmed"
        desk.key.assert_not_called()
        print("PASS: disconnect during Stop leaves an unconfirmed warning")
        print("PASS: reload and end session")

    async with mock_host(keyfile) as restarted:
        await page.goto(restarted.url)
        await unlock(restarted)
        await page.tap("#disconnect")
        await disconnected(restarted)
        restarted.forget()
        await page.reload()
        await page.locator("#pin").wait_for()
        assert await page.is_hidden("#unlock") and await page.is_hidden("#remote")
        print("PASS: passkey survives host restart and is forgotten on the PC")


async def main():
    with TemporaryDirectory(prefix="skydive-qa-") as tmp:
        async with async_playwright() as automation:
            browser = await automation.chromium.launch(channel="msedge", headless=True, args=[
                "--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream",
                "--disable-background-networking",
            ])
            try:
                page = await browser.new_page(
                    viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True,
                    permissions=["microphone"], extra_http_headers={"X-Forwarded-For": PEER},
                )
                page.set_default_timeout(9000)
                errors = []
                page.on("pageerror", lambda exc: errors.append(str(exc)))
                await exercise(page, Path(tmp) / "test.json")
                assert not errors, errors
            finally:
                await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
