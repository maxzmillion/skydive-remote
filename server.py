"""Single-user, short-lived Skydive remote. No recording and no shell endpoint."""
import asyncio, json, secrets, time, subprocess, threading, os, sys, ipaddress
from pathlib import Path
from collections import deque
import crash_log
import struct
from speaker_feed import SpeakerFeed

if __name__=="__main__":
    crash_log.install("host")
ROOT=Path(__file__).resolve().parent
DEPS=Path(os.environ.get("LOCALAPPDATA","."))/"SkydiveRemote"/"packages"
if DEPS.exists(): sys.path.insert(0,str(DEPS))
from aiohttp import web, WSMsgType
import win_audio as audio
import win_desktop as desk
import voice_start
try:import reply_reader
except ImportError:reply_reader=None
from remote_keys import PhoneKey

TS=Path(os.environ.get("ProgramFiles",r"C:\Program Files"))/"Tailscale"/"tailscale.exe"
PORT, HTTPS=18764,9443
PAIR_TIME=600
LIVE_TIME=1800
START_TIMEOUT=35
OPEN_POLLS=150  # Allow 30 seconds for ChatGPT to load after Windows sign-in.
STOP_TIMEOUT=8
REMEMBER_TIME=8*3600
clock=time.monotonic
NO_WIN=0x08000000
FILES={"":"index.html","style.css":"style.css","app.js":"app.js","mic.js":"mic.js","reader.js":"reader.js","speaker.js":"speaker.js","mark.svg":"mark.svg"}
HEADERS={"Cache-Control":"no-store, private","X-Content-Type-Options":"nosniff",
 "Referrer-Policy":"no-referrer","X-Frame-Options":"DENY",
 "Permissions-Policy":"camera=(), microphone=(self), geolocation=(), display-capture=()",
 "Content-Security-Policy":"default-src 'self'; base-uri 'none'; frame-ancestors 'none'; object-src 'none'; form-action 'none'; script-src 'self' blob:; worker-src 'self' blob:; img-src 'self' blob:; style-src 'self' 'unsafe-inline'; connect-src 'self' wss:"}
def ts(*args):
    return json.loads(subprocess.check_output([str(TS),*args],stderr=subprocess.DEVNULL,
                         creationflags=NO_WIN,timeout=6))
def identity():
    cfg=ts("status","--json")
    if cfg.get("BackendState")!="Running": raise RuntimeError("Connect Tailscale on this PC first.")
    me=cfg["Self"]
    login=cfg["User"][str(me["UserID"])]["LoginName"]
    dns=me["DNSName"].rstrip(".")
    # Both Tailscale addresses for a phone map to the same device identity.
    ips={str(ipaddress.ip_address(ip)):p.get("ID") or str(ipaddress.ip_address(ip))
            for p in cfg.get("Peer",{}).values()
            if p.get("OS")=="iOS" and p["UserID"]==me["UserID"] for ip in p["TailscaleIPs"]}
    if not login or not dns.endswith(".ts.net") or not ips: raise RuntimeError("Connect your iPhone to the same Tailscale account.")
    return f"{dns}:{HTTPS}",login,ips

async def wait_for_identity(cancel,report):
    """Tailscale and Explorer may still be getting ready at sign-in."""
    delay=1
    while not cancel.is_set():
        try:
            result=await asyncio.to_thread(identity)
            return None if cancel.is_set() else result
        except FileNotFoundError as exc:
            crash_log.record("startup-failed",exc)
            report("Tailscale is missing. Install it and reopen Skydive Remote.")
            return None
        except (OSError,subprocess.SubprocessError,RuntimeError,ValueError,KeyError,TypeError):
            report("Waiting for Tailscale. Connect the PC and iPhone to the same account. Retrying automatically.")
        try:await asyncio.wait_for(cancel.wait(),delay)
        except asyncio.TimeoutError:delay=min(10,delay*2)
    return None

async def prepare_skydive(h):
    """One startup check. Never send a shortcut, open audio, or relaunch on exit."""
    try:
        while not h.exit.is_set() and not desk.desktop_ready():
            h.app_status="Waiting for Windows to unlock"
            await asyncio.sleep(1)
        if h.exit.is_set() or h.ws is not None or h.testing:return
        state=desk.toolbar()
        if state.phase=="closed":
            h.app_status="Starting Skydive through ChatGPT"
            desk.open_skydive()
        for _ in range(OPEN_POLLS):
            if h.exit.is_set() or not desk.desktop_ready():return
            phase=desk.toolbar().phase
            if phase=="setup":
                h.app_status="Complete Set Up Skydive on the PC"
                return
            if phase in ("idle","active"):
                h.app_status="Skydive detected at startup"
                return
            await asyncio.sleep(.2)
    except (OSError,RuntimeError):
        pass
    finally:
        if h.app_status not in ("Skydive detected at startup","Complete Set Up Skydive on the PC"):
            h.app_status="Use Open Skydive on your iPhone"
def mapped(cfg):
    return ((cfg.get("TCP") or {}).get(str(HTTPS)) or {}).get("HTTPS") and any(
        h.endswith(f":{HTTPS}") and i.get("Handlers",{}).get("/",{}).get("Proxy")==f"http://127.0.0.1:{PORT}"
        for h,i in (cfg.get("Web") or {}).items())
def unused(cfg):
    return (str(HTTPS) not in (cfg.get("TCP") or {}) and
            not any(h.endswith(f":{HTTPS}") for h in (cfg.get("Web") or {})) and
            not any(v and h.endswith(f":{HTTPS}") for h,v in (cfg.get("AllowFunnel") or {}).items()))
def details():
    try:
        cables=audio.list_cables()
        preferred=audio.default_mic_is_cable() is True
        playback=audio.default_playback_is_cable()
    except Exception:
        # Device enumeration may fail briefly during sign-in or a device change.
        return dict(cable=False,preferred=False,playback=False,voiceReady=False)
    return dict(cable=bool(cables),preferred=preferred,playback=playback is True,
                voiceReady=len(cables)==1 and preferred and playback is False)
def limited(q,n,period):
    now=clock()
    while q and now-q[0]>period: q.popleft()
    if len(q)>=n: return True
    q.append(now)
    return False
def allowed_client(req,host,login,ips):
    if req.remote!="127.0.0.1" or req.headers.get("Host","").lower()!=host: return False
    if req.headers.getall("Tailscale-User-Login",[])!=[login]: return False
    # Serve appends its observed peer. Never rely on a client supplied first entry.
    xff=req.headers.getall("X-Forwarded-For",[])
    if not xff: return False
    try: return str(ipaddress.ip_address(xff[-1].split(",")[-1].strip())) in ips
    except ValueError: return False

class Hub:
    def __init__(self,host,login,ips,passkey_path=None):
        self.host,self.login,self.ips=host,login,ips
        self.key=PhoneKey(passkey_path,host,login)
        self.recovery_path=Path(passkey_path).with_name("rustdesk-recovery.json") if passkey_path else None
        self.key_error=""
        self.key_requests=deque()
        self.url="https://"+host
        self.ws=None
        self.audio=None
        self.speaker=None
        self.pending_talk=None
        self.pending_stop=None
        self.automatic=False
        self.testing=False
        self.mic_test=""
        self.starts=deque()
        self.stops=deque()
        self.exit=asyncio.Event()
        self.ready=False
        self.app_status="Checking Skydive"
        self.status="Starting private connection…"
        self.dev=details()
        self.attempts=deque()
        self.openings=deque()
        self.token=""
        self.expiry=0
        self.rotate()
    def refresh_pairing(self):
        if self.key.enabled:
            self.pin=self.secret=""
            self.until=0
            return
        self.secret=secrets.token_urlsafe(32)
        self.pin=f"{secrets.randbelow(100000000):08d}"
        self.until=clock()+PAIR_TIME
    def rotate(self):
        self.refresh_pairing()
        self.token=""
        self.expiry=0
        self.remember_until=0
        self.peer=""
    def snapshot(self):
        usable=(self.ready and not self.key.enabled and self.ws is None and clock()<self.until)
        remembered=max(0,round(self.remember_until-clock()))
        return dict(ready=self.ready,connected=self.ws is not None,status=self.status,remembered=remembered,
            app_status=self.app_status,
            testing=self.testing,stopping=self.pending_stop is not None,mic_test=self.mic_test,
            mic=self.audio is not None,sound=bool(self.speaker and self.speaker.ready),
            **self.dev,url=self.url,seconds=max(0,int(self.until-clock())),
            secured=self.key.enabled,key_error=self.key_error,
            qr=self.url+"/#"+self.secret if usable else "",pin=self.pin if usable else "")
    def halt_audio(self):
        pending,self.pending_talk=self.pending_talk,None
        if pending is not None:pending.cancel()
        self.automatic=False
        a,self.audio=self.audio,None
        if a:
            try:a.close()
            except Exception:pass
    def revoke(self):
        self.halt_audio()
        if self.speaker:
            self.speaker.close()
            self.speaker=None
        if self.pending_stop is not None:self.pending_stop.cancel()
        self.key.pending.clear()
        old,self.ws=self.ws,None
        self.rotate()
        if old is not None: asyncio.create_task(old.close(code=4001,message=b"Ended at PC"))
    def forget(self):
        self.revoke()
        try:
            self.key.forget()
            self.key_error=""
            self.rotate()
        except OSError:
            self.key_error="Could not forget this device. Stop the server and check the PC's storage."
    def device(self,req):
        peer=req.headers.getall("X-Forwarded-For",[""])[-1].split(",")[-1].strip()
        if isinstance(self.ips,dict):
            return self.ips.get(str(ipaddress.ip_address(peer)),"")
        return peer
    def recovery_address(self,peer):
        """Only the existing enrolled Tailscale device gets the recovery address.
        The local administrator creates this marker after verifying isolation.
        This is configuration, not an authentication token or service health claim.
        """
        if not self.key.matches(peer) or self.recovery_path is None:return None
        try:
            record=json.loads(self.recovery_path.read_text(encoding="utf-8"))
            if record.get("peer")!=peer or record.get("credentialId")!=self.key.record["id"] or record.get("host")!=self.host:return None
            phone=ipaddress.IPv4Address(record["phone"])
            host=ipaddress.IPv4Address(record["address"])
            network=ipaddress.IPv4Network("100.64.0.0/10")
            if phone not in network or host not in network or phone==host:return None
            if not isinstance(self.ips,dict) or self.ips.get(str(phone))!=peer:return None
            if record.get("port")!=21118 or record.get("verified") is not True:return None
            return f"{host}:21118"
        except (OSError,ValueError,KeyError,TypeError,AttributeError):return None
    def check(self,cred):
        if self.key.enabled:return False
        if type(cred)!=str or not cred.isascii() or len(cred)>72: return False
        if self.token and clock()<self.expiry and secrets.compare_digest(cred,self.token): return True
        if limited(self.attempts,6,60) or clock()>=self.until: return False
        return secrets.compare_digest(cred,self.pin) or secrets.compare_digest(cred,self.secret)
    async def request(self,req):
        if not self.ready or not allowed_client(req,self.host,self.login,self.ips):
            raise web.HTTPForbidden(text="Connect your iPhone to the same Tailscale network.",headers=HEADERS)
        path=req.path[1:]
        if path=="access":
            if req.headers.get("X-Remote-Access")!="1" or limited(self.key_requests,30,60):
                raise web.HTTPForbidden()
            peer=self.device(req)
            approved=self.key.matches(peer)
            available=desk.desktop_ready() if approved else None
            return web.json_response(dict(secured=self.key.enabled,
                    options=self.key.options(peer) if available is not False else None,
                    desktopAvailable=available,recoveryEligible=approved,
                    recoveryAddress=self.recovery_address(peer) if approved and available is False else None,
                    version=13),headers=HEADERS)
        if path=="live":
            if req.headers.get("Origin")!=self.url or limited(self.openings,20,60):raise web.HTTPForbidden()
            return await self.socket(req)
        if path not in FILES:raise web.HTTPNotFound()
        typ={"":"text/html","style.css":"text/css","mark.svg":"image/svg+xml"}.get(path,"text/javascript")
        return web.Response(body=(ROOT/FILES[path]).read_bytes(),headers=HEADERS,content_type=typ,charset="utf-8")
    def app(self):
        app=web.Application(client_max_size=16384)
        app.router.add_get("/{page:.*}",self.request,allow_head=False)
        return app
    async def socket(self,req):
        ws=web.WebSocketResponse(heartbeat=8,compress=False,max_msg_size=32768,timeout=1)
        await ws.prepare(req)
        try:
            hello=await ws.receive_json(timeout=10)
            if self.pending_stop is not None:
                await ws.send_json({"event":"denied","busy":True,"message":"The PC is checking whether Skydive stopped. Reconnect in a moment."})
                return ws
            if self.testing or voice_start.bridge.status()=="Waiting for Windows":
                await ws.send_json({"event":"denied","busy":True,"message":"Mic setup is in progress on the PC. Reconnect in a moment."})
                return ws
            peer=self.device(req)
            verified=False
            if self.key.enabled:
                try:
                    verified=type(hello)==dict and self.key.authenticate(hello,self.url,peer)
                except Exception:
                    verified=False
                if not verified:
                    await ws.send_json({"event":"denied","message":"Use the passkey on your paired iPhone to unlock."})
                    return ws
                # A suspended Safari tab can leave a half-open socket. Replace it
                # only after a new, user-verified assertion from this same phone.
                if self.ws is not None:self.revoke()
            elif type(hello)!=dict or not self.check(hello.get("credential")):
                await ws.send_json({"event":"denied","message":"Check the code on the PC. After several misses, wait a minute."})
                return ws
            if self.ws is not None:
                await ws.send_json({"event":"denied","busy":True,"message":"The previous link is closing. Wait a moment and tap Reconnect."})
                return ws
            resumed=not verified and bool(self.token) and secrets.compare_digest(hello["credential"],self.token)
            if resumed:
                if peer!=self.peer:
                    await ws.send_json({"event":"denied","message":"Use the same iPhone or pair again."})
                    return ws
            else:self.remember_until=0
            if not desk.desktop_ready():
                await ws.send_json({"event":"locked","message":"Windows is locked. Use the separate recovery screen to enter your Windows Hello PIN."})
                return ws
            enroll=self.key.create_options() if not resumed and peer else None
            self.peer=peer
            self.ws=ws
            self.token="" if verified else secrets.token_urlsafe(32)
            self.expiry=clock()+LIVE_TIME
            self.until=0
            self.pin=self.secret=""
            self.dev=details()
            await ws.send_json(dict(event="paired",resume=self.token,secured=verified,enroll=enroll,
                remember=max(0,int(self.remember_until-clock())),gestures=12,version=13,**self.dev))
            await self.live(ws,enroll)
        except (asyncio.TimeoutError,ConnectionError,web.HTTPException): pass
        except (RuntimeError,ValueError,TypeError,KeyError) as exc:
            if self.ws is ws:crash_log.record("session",exc)
        except Exception as exc:
            crash_log.record("session",exc)
            raise
        finally:
            if self.ws is ws:
                tok,remembered,peer=self.token,self.remember_until,self.peer
                self.revoke_without_close()
                if tok:
                    self.token=tok
                    self.remember_until=remembered
                    self.peer=peer
                    self.expiry=max(remembered,clock()+180)
            if not ws.closed: await ws.close()
        return ws
    def revoke_without_close(self):
        self.halt_audio()
        self.ws=None
        self.rotate()
    def release_stop(self,task):
        # Also runs if Windows locks before the task starts.
        if self.pending_stop is task:self.pending_stop=None
    async def finish_stop(self,ws,starting,reply):
        # A Stop accepted from the paired phone should finish if Safari closes.
        # Keep ownership at the hub until confirmation so another session cannot
        # start a new task in the middle of this one.
        confirmed=False
        message="Phone muted. Stop unconfirmed. Check Skydive and use its square Stop button if needed."
        try:
            async with asyncio.timeout(STOP_TIMEOUT):
                if starting is not None and not starting.done():
                    await asyncio.gather(starting,return_exceptions=True)
                if not desk.desktop_ready():
                    raise voice_start.StartError("Windows is locked. Check Skydive on the PC.")
                result=await voice_start.stop()
                if result in ("stopped","idle") and desk.desktop_ready():
                    confirmed=True
                    message=("Skydive stopped. Phone muted." if result=="stopped"
                             else "Skydive is already idle. Phone muted.")
        except voice_start.StartError as exc:
            message=f"Phone muted. Stop unconfirmed. {exc}"
        except Exception as exc:
            # Never forward raw Windows errors, or infer success from dispatch.
            crash_log.record("voice-stop",exc)
        if self.ws is ws and not ws.closed:
            try:
                async with asyncio.timeout(1):
                    await ws.send_json(dict(event="stopped",confirmed=confirmed,message=message,**reply))
            except (ConnectionError,RuntimeError,OSError):pass
    async def live(self,ws,enroll=None):
        quality="balanced"
        sizes={"data":(640,45,.38),"balanced":(1024,62,.205),"sharp":(1440,72,.25),"detail":(1920,79,.32)}
        allow=False
        dragging=False
        drag_deadline=0.
        def release_drag():
            nonlocal dragging
            if dragging:
                try:desk.drag_release()
                except (OSError,RuntimeError):return
                dragging=False
        controls,packets,opens=deque(),deque(),deque()
        now=lastheard=lastsound=lastframe=laststat=clock()
        began=now
        lastcheck=now
        acks=asyncio.Event()
        acks.set()
        async def notify(event,**kw): await ws.send_json(dict(event=event,**kw))
        async def desktop_locked():
            if self.ws is not ws or ws.closed:return
            release_drag()
            close_sound()
            self.halt_audio()
            if self.pending_stop is not None:self.pending_stop.cancel()
            self.token=""
            await notify("locked",message="Windows is locked or unavailable. Use Windows recovery to unlock it.")
            await ws.close(code=4003)
        sound=playing=None
        toggles=deque()
        def close_sound():
            nonlocal sound,playing
            source,sound=sound,None
            task,playing=playing,None
            if task and task is not asyncio.current_task():task.cancel()
            if source is not None:
                if self.speaker is source:self.speaker=None
                source.close()
        async def play_sound(source,stream):
            announced=False
            start=clock()
            try:
                while (self.ws is ws and not ws.closed and self.speaker is source
                        and clock()-lastheard<12 and clock()-began<LIVE_TIME):
                    if source.failed or (not source.ready and clock()-start>5):
                        raise RuntimeError("Output unavailable")
                    if not announced and source.ready:
                        announced=True
                        await notify("speakerState",streamId=stream,enabled=True)
                        continue
                    packet=source.pop() if announced else None
                    if packet is None:
                        await asyncio.sleep(.015)
                        continue
                    if not desk.desktop_ready():
                        await desktop_locked()
                        return
                    rate,pcm=packet
                    await ws.send_bytes(struct.pack("<4sII",b"SND1",stream,rate)+pcm)
            except (ConnectionError,asyncio.CancelledError):
                return
            except Exception as exc:
                if not source.failed:crash_log.record("speaker",exc)
                if self.ws is ws and not ws.closed and self.speaker is source:
                    await notify("speakerState",streamId=stream,enabled=False)
            finally:
                if sound is source:close_sound()
        reader=reading=None
        def reader_current(source):
            return (source is reader and self.ws is ws and not ws.closed and
                    clock()-lastheard<12 and clock()-began<LIVE_TIME)
        def close_reader():
            nonlocal reader,reading
            source,reader=reader,None
            task,reading=reading,None
            if task is not None and task is not asyncio.current_task():task.cancel()
            if source is not None:
                try:source.close()
                except Exception:pass
        async def reader_failed(source):
            if not reader_current(source):return
            close_reader()
            if desk.desktop_ready():
                try:await notify("readerError",message="Reply reader unavailable. Use the desktop view.")
                except (ConnectionError,RuntimeError,OSError):pass
            else:await desktop_locked()
        async def read_replies(source):
            # Each enable owns one reader. A slow OCR result must never cross
            # a lock, new connection, or disable/re-enable boundary.
            try:
                while reader_current(source):
                    await asyncio.sleep(.25)
                    if not reader_current(source):return
                    if not desk.desktop_ready():return await desktop_locked()
                    updates=await asyncio.to_thread(source.next_events)
                    for update in updates:
                        if not reader_current(source):return
                        if not desk.desktop_ready():return await desktop_locked()
                        await ws.send_json(update)
            except Exception as exc:
                if not isinstance(exc,ConnectionError):crash_log.record("reader",exc)
                await reader_failed(source)
            finally:
                if source is reader:close_reader()
        async def verify_open():
            try:
                for _ in range(OPEN_POLLS):
                    if self.ws is not ws or ws.closed or not desk.desktop_ready():return
                    state=desk.toolbar()
                    if state.phase=="setup":
                        await notify("error",openFailed=True,message=voice_start.SETUP)
                        return
                    view=desk.skydive_view(state)
                    if view:
                        await notify("opened",view=view)
                        return
                    await asyncio.sleep(.2)
                await notify("error",openFailed=True,message="Skydive did not appear. Check ChatGPT sign-in on the PC, then try Open Skydive again.")
            except (ConnectionError,RuntimeError):pass
        opening=None
        async def frames():
            nonlocal lastframe
            told=False
            try:
                while self.ws is ws and not ws.closed:
                    await acks.wait()
                    w,q,interval=sizes[quality]
                    await asyncio.sleep(max(0,lastframe+interval-clock()))
                    if self.ws is not ws:break
                    if not desk.desktop_ready():
                        await desktop_locked()
                        return
                    source=reader
                    try:
                        if source is None:data=await asyncio.to_thread(desk.capture,w,q)
                        else:data=await asyncio.to_thread(desk.capture,w,q,source.sample)
                    except Exception as exc:
                        crash_log.record("capture",exc)
                        if source is not None:
                            await reader_failed(source)
                            continue
                        if not told: await notify("error",message="Desktop capture paused. Check the PC display.")
                        told=True
                        await asyncio.sleep(1)
                        continue
                    if self.ws is not ws: break
                    told=False
                    lastframe=clock()
                    acks.clear()
                    await asyncio.wait_for(ws.send_bytes(data),5)
            except (ConnectionError,asyncio.TimeoutError,RuntimeError):
                await ws.close()
        pump=asyncio.create_task(frames())
        samples=dropped=0
        starting=None
        async def begin_talk(automatic,reply):
            nonlocal lastsound,samples,dropped
            task=asyncio.current_task()
            player=None
            def current():
                return (self.ws is ws and not ws.closed and not ws.exception()
                        and (not automatic or self.pending_talk is task)
                        and clock()-lastheard<12 and clock()-began<LIVE_TIME)
            try:
                if not current() or not desk.desktop_ready():return
                self.dev=details()
                if not self.dev["cable"] or self.dev["playback"]:
                    await notify("mute",message="Select physical speakers and check VB-CABLE on the PC.",**reply)
                    return
                if automatic and not self.dev["voiceReady"]:
                    await notify("mute",message="Check Windows Sound. Select CABLE Output as the PC microphone and physical speakers for playback.",**reply)
                    return
                # Verify the cable can open before starting Skydive. Keep it private
                # to this task so even early PCM packets cannot be forwarded.
                try:player=audio.CablePlayer()
                except Exception as exc:
                    crash_log.record("audio",exc)
                    await notify("mute",message="Cannot open CABLE Input. Check Windows Sound.",**reply)
                    return
                if automatic:
                    try:
                        async with asyncio.timeout(min(START_TIMEOUT,began+LIVE_TIME-clock())):
                            state=await voice_start.start()
                        if state not in ("started","active"):
                            raise RuntimeError("Unconfirmed startup")
                    except Exception as exc:
                        if not isinstance(exc,voice_start.StartError):crash_log.record("voice-start",exc)
                        if current():
                            message=str(exc) if isinstance(exc,voice_start.StartError) else "Could not confirm Skydive. Check the PC before trying again."
                            await notify("mute",message=message,**reply)
                        return
                    if not current() or not desk.desktop_ready():return
                    self.dev=details()
                    if not self.dev["voiceReady"]:
                        await notify("mute",message="PC audio routing changed. Check Windows Sound and Skydive.",**reply)
                        return
                    reply["skydive"]=state
                self.audio,player=player,None
                self.automatic=automatic
                lastsound=clock()
                samples=dropped=0
                await notify("sending",**self.dev,**reply)
            except (ConnectionError,RuntimeError,OSError):
                if self.ws is ws:await ws.close()
            finally:
                if self.pending_talk is task:self.pending_talk=None
                if player is not None:
                    try:player.close()
                    except Exception:pass
        try:
            while self.ws is ws and not ws.closed:
                now=clock()
                if dragging and now>=drag_deadline:release_drag()
                if now-lastheard>12 or now-began>LIVE_TIME:
                    if self.remember_until<=now:self.token=""
                    break
                if now-lastcheck>1:
                    lastcheck=now
                    if not desk.desktop_ready():
                        self.halt_audio()
                        if self.pending_stop is not None:self.pending_stop.cancel()
                        self.token=""
                        await notify("locked",message="Windows is locked. Use Windows recovery before reconnecting.")
                        break
                    if self.audio and now-lastsound>2:
                        self.halt_audio()
                        await notify("mute",message="Audio paused after a gap. Tap to talk again.")
                    if self.audio:
                        await notify("flow",samples=samples,dropped=dropped)
                    if now-laststat>=6 or self.pending_talk is not None:
                        laststat=now
                        self.dev=details()
                        if (((self.pending_talk is not None or self.automatic) and not self.dev["voiceReady"])
                                or (self.audio and (not self.dev["cable"] or self.dev["playback"]))):
                            self.halt_audio()
                            await notify("mute",message="Audio routing changed. Check Windows Sound.")
                        await notify("devices",**self.dev)
                try: m=await ws.receive(timeout=min(1,max(.05,drag_deadline-clock())) if dragging else 1)
                except asyncio.TimeoutError:continue
                if self.ws is not ws:break
                if m.type==WSMsgType.BINARY:
                    if not self.audio or len(m.data)!=1920 or limited(packets,40,1): continue
                    try:
                        if self.audio.feed(bytes(m.data)): samples+=len(m.data)//2
                        else:dropped+=1
                        lastsound=clock()
                    except Exception as exc:
                        self.halt_audio()
                        crash_log.record("audio",exc)
                        await notify("mute",message="VB-CABLE stopped. Check the PC audio settings.")
                    continue
                if m.type!=WSMsgType.TEXT:break
                msg=json.loads(m.data)
                if type(msg)!=dict:break
                action=msg.get("action")
                if action=="ack": acks.set();continue
                if action=="ping":
                    lastheard=clock()
                    await notify("pong")
                    continue
                if action=="disconnect":
                    self.token=""
                    break
                if action=="pause":break
                if action=="speaker":
                    if msg.get("enabled") is not True:
                        close_sound()
                        continue
                    stream=msg.get("streamId")
                    if type(stream) is not int or not 0<stream<2**32:continue
                    if not desk.desktop_ready():
                        await desktop_locked()
                        break
                    close_sound()
                    if limited(toggles,5,3) or audio.default_playback_is_cable() is not False:
                        await notify("speakerState",streamId=stream,enabled=False)
                        continue
                    try:
                        sound=self.speaker=SpeakerFeed()
                        playing=asyncio.create_task(play_sound(sound,stream))
                    except Exception as exc:
                        close_sound()
                        crash_log.record("speaker",exc)
                        await notify("speakerState",streamId=stream,enabled=False)
                    continue
                if action=="reader":
                    if msg.get("enabled") is not True:
                        close_reader()
                    elif not desk.desktop_ready():
                        await desktop_locked()
                        break
                    elif reader is None and not limited(controls,25,1):
                        try:
                            reader=reply_reader.Replies()
                            reading=asyncio.create_task(read_replies(reader))
                        except Exception as exc:
                            crash_log.record("reader",exc)
                            await reader_failed(reader)
                    continue
                if action=="enroll":
                    self.halt_audio()
                    options,enroll=enroll,None
                    if not options or now-began>300 or not desk.desktop_ready():
                        await notify("enrollError",message="Start a fresh QR or PIN session to set up a passkey.")
                        continue
                    try:
                        self.key.register(options,msg.get("registration"),self.url,self.peer)
                    except Exception:
                        await notify("enrollError",message="Could not save the passkey on the PC. Pair again to retry.")
                        continue
                    self.token=""
                    self.expiry=self.remember_until=0
                    allow=False
                    release_drag()
                    await notify("enrolled")
                    continue
                if action=="remember":
                    self.remember_until=clock()+REMEMBER_TIME if not self.key.enabled and msg.get("enabled") is True else 0
                    await notify("remember",seconds=max(0,int(self.remember_until-clock())))
                    continue
                if action in ("mute","stop"):
                    self.halt_audio()
                    if action=="stop":
                        allow=False
                        release_drag()
                        if opening is not None:opening.cancel()
                        if self.pending_stop is not None:continue
                        attempt=msg.get("attemptId")
                        reply={"attemptId":attempt} if type(attempt) is int and 0<attempt<2**53 else {}
                        if (self.stops and clock()-self.stops[-1]<.7) or limited(self.stops,4,12):
                            await notify("stopped",confirmed=False,message="Phone muted. Stop unconfirmed. Check the PC and wait a few seconds before trying again.",**reply)
                            continue
                        self.pending_stop=asyncio.create_task(self.finish_stop(ws,starting,reply))
                        self.pending_stop.add_done_callback(self.release_stop)
                    else: await notify("muted")
                    continue
                # Release and disable are never discarded by the rate limiter.
                if action=="dragEnd":
                    if dragging:
                        try:
                            if allow and "x" in msg and "y" in msg:desk.drag_move(msg["x"],msg["y"])
                        except (ValueError,TypeError,OSError,RuntimeError):pass
                        finally:release_drag()
                    continue
                if action=="control" and msg.get("enabled") is not True:
                    allow=False
                    release_drag()
                    await notify("control",enabled=False)
                    continue
                if self.pending_stop is not None and action in ("talk","open","control","tap","scroll","text","key","rightClick","dragStart","dragMove"):
                    continue
                if self.pending_talk is not None and action in ("talk","open","tap","scroll","text","key","rightClick","dragStart","dragMove"):
                    continue
                if limited(controls,25,1):continue
                if not desk.desktop_ready():break
                try:
                    if action=="talk":
                        release_drag()
                        attempt=msg.get("attemptId")
                        reply={"attemptId":attempt} if type(attempt) is int and 0<attempt<2**53 else {}
                        if msg.get("startSkydive") is True:
                            if self.audio:continue
                            if (self.starts and clock()-self.starts[-1]<1.5) or limited(self.starts,4,12):
                                await notify("mute",message="Wait a few seconds and check Skydive before trying again.",**reply)
                                continue
                            starting=self.pending_talk=asyncio.create_task(begin_talk(True,reply))
                        else:
                            self.halt_audio()
                            await begin_talk(False,reply)
                    elif action=="quality" and msg.get("value") in sizes:
                        quality=msg["value"]
                    elif action=="open":
                        release_drag()
                        if opening is None or opening.done():
                            if limited(opens,2,3):
                                await notify("error",openFailed=True,message="Wait a few seconds before opening Skydive again.")
                                continue
                            if desk.toolbar().phase!="setup":desk.open_skydive()
                            opening=asyncio.create_task(verify_open())
                    elif action=="control":
                        allow=msg.get("enabled") is True
                        await notify("control",enabled=allow)
                    elif allow and action in ("tap","scroll","text","key","rightClick","dragStart","dragMove"):
                        if action=="dragStart":
                            if not dragging:
                                desk.drag_start(msg["x"],msg["y"])
                                dragging=True
                                drag_deadline=clock()+2
                            continue
                        if action=="dragMove":
                            if dragging:
                                desk.drag_move(msg["x"],msg["y"])
                                drag_deadline=clock()+2
                            continue
                        if dragging:continue
                        if action=="rightClick":
                            desk.right_click(msg["x"],msg["y"])
                            continue
                        if action=="tap":desk.click(msg["x"],msg["y"])
                        elif action=="scroll":
                            axis=msg.get("axis","vertical")
                            if axis=="vertical":desk.scroll(msg["x"],msg["y"],msg["steps"])
                            elif axis=="horizontal":desk.scroll(msg["x"],msg["y"],msg["steps"],axis)
                            else:raise ValueError()
                        elif action=="text":desk.type_text(msg["text"])
                        else:desk.key(msg["key"])
                except (ValueError,TypeError,KeyError,OSError,RuntimeError,OverflowError):
                    await notify("error",openFailed=action=="open",message="Windows could not accept that input. Check the active window.")
        finally:
            release_drag()
            close_sound()
            close_reader()
            if self.ws is ws:self.halt_audio()
            pump.cancel()
            if opening is not None:opening.cancel()
            if starting is not None:await asyncio.gather(starting,return_exceptions=True)
            await asyncio.gather(pump,return_exceptions=True)

def run(at_signin=False,supervised=False):
    import panel
    import ctypes
    import supervisor
    u=ctypes.windll.user32
    u.FindWindowW.restype=ctypes.c_void_p
    other=u.FindWindowW("TkTopLevel","Skydive Remote")
    if other:
        if not at_signin:
            u.ShowWindow(ctypes.c_void_p(other),9)
            u.SetForegroundWindow(ctypes.c_void_p(other))
        return 0
    loop=asyncio.new_event_loop()
    loop.set_exception_handler(crash_log.async_error)
    cancel=asyncio.Event()
    h=None
    startup={"status":"Checking Tailscale on the PC."}
    def report(message):startup["status"]=message
    def snapshot():
        state=h.snapshot() if h is not None else startup.copy()
        if supervised and not t.is_alive():state["worker_failed"]=True
        return state
    def stop():
        cancel.set()
        if h is not None:h.exit.set()
    async def local_test():
        if h.testing or h.pending_stop is not None or h.ws is not None or not h.ready or not details()["voiceReady"]:return
        h.testing=True
        h.mic_test="Checking Skydive. The iPhone microphone is off."
        try:
            async with asyncio.timeout(START_TIMEOUT):
                started=await voice_start.start()
            if started=="started":
                h.mic_test="Test started Skydive. Checking Stop now."
                await asyncio.sleep(1.25)
                async with asyncio.timeout(STOP_TIMEOUT):
                    result=await voice_start.stop()
                h.mic_test=("Test passed. Skydive started and stopped." if result=="stopped" else
                            "Skydive returned to idle before the Stop test.")
            else:
                h.mic_test="Test skipped. Skydive already has an active task."
        except voice_start.StartError as e:
            h.mic_test=str(e)
        except Exception:
            h.mic_test="Could not confirm the shortcut. Check Skydive."
        finally:
            h.testing=False
        await asyncio.sleep(10)
        h.mic_test=""
    async def serve():
        nonlocal h
        try:
            address=await wait_for_identity(cancel,report)
            if address is None or cancel.is_set():return
            h=Hub(*address,passkey_path=Path(os.environ["LOCALAPPDATA"])/"SkydiveRemote"/"phone.json")
        except Exception as exc:
            crash_log.record("startup-failed",exc)
            report("Could not initialize the PC host. Check Windows Sound and Tailscale, then reopen the remote.")
            return
        runner=web.AppRunner(h.app(),access_log=None,shutdown_timeout=2)
        child=preparing=None
        reason="serve-failed"
        try:
            cfg=await asyncio.to_thread(ts,"serve","status","--json")
            if not unused(cfg) or any(not unused(v) for v in (cfg.get("Foreground") or {}).values()):
                raise RuntimeError("Port 9443 is already in use. Close the previous remote.")
            await runner.setup()
            await web.TCPSite(runner,"127.0.0.1",PORT).start()
            child=subprocess.Popen([str(TS),"serve",f"--https={HTTPS}",f"http://127.0.0.1:{PORT}"],
                 stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=NO_WIN)
            if supervised:supervisor.guard_serve(child)
            for _ in range(20):
                await asyncio.sleep(.35)
                if child.poll() is not None:raise RuntimeError("Tailscale Serve could not start on port 9443.")
                c=await asyncio.to_thread(ts,"serve","status","--json")
                if mapped(c) or any(mapped(x) for x in (c.get("Foreground") or {}).values()):break
            else: raise RuntimeError("Could not verify the private connection.")
            h.status="Ready on Tailscale"
            h.ready=True
            if supervised:supervisor.log_event("host-ready")
            reason="server-error"
            preparing=asyncio.create_task(prepare_skydive(h))
            while not h.exit.is_set():
                if child.poll() is not None:
                    reason="tailscale-exit"
                    raise RuntimeError("Tailscale stopped. Please relaunch the remote.")
                voice_start.bridge.maintain(h.key.enabled)
                if h.ws is None and not h.key.enabled and clock()>h.until: h.refresh_pairing()
                if h.ws is None:h.dev=details()
                try:await asyncio.wait_for(h.exit.wait(),1)
                except asyncio.TimeoutError:pass
        except Exception as e:
            crash_log.record(reason,e,code=child.returncode if child else None)
            if supervised:supervisor.log_event(reason)
            h.status=str(e) if isinstance(e,RuntimeError) else "Could not start the server. Check Tailscale and local ports."
        finally:
            h.ready=False
            if preparing is not None:
                preparing.cancel()
                await asyncio.gather(preparing,return_exceptions=True)
            h.revoke()
            if h.pending_stop is not None:await asyncio.gather(h.pending_stop,return_exceptions=True)
            if child and child.poll() is None:
                child.terminate()
                try:child.wait(3)
                except subprocess.TimeoutExpired:pass
            await runner.cleanup()
    def worker():
        try:loop.run_until_complete(serve())
        except Exception as exc:
            crash_log.record("worker-exit",exc)
            if supervised:supervisor.log_event("worker-exit")
    t=threading.Thread(target=worker,daemon=True)
    t.start()
    def call(f):
        if t.is_alive():loop.call_soon_threadsafe(f)
    def revoke():
        if h is not None and h.ready:call(h.revoke)
    def forget():
        if h is not None and h.ready:call(h.forget)
    requested=threading.Event()
    def user_stop():
        if supervised:
            supervisor.set_recovery(False)
            supervisor.log_event("stop-requested")
        requested.set()
        call(stop)
    try:panel.run(snapshot,revoke,revoke,user_stop,forget,
                  voice_start.bridge,lambda:call(lambda:asyncio.create_task(local_test())),supervised=supervised)
    finally:
        voice_start.bridge.close()
        call(stop)
        t.join(8)
    return 0 if requested.is_set() else 2

if __name__=="__main__":
    managed="--supervised" in sys.argv[1:]
    try:sys.exit(run("--startup" in sys.argv[1:],managed))
    except Exception as e:
        crash_log.record("host-error",e)
        if not managed:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None,str(e)[:275],"Skydive Remote startup",16)
        sys.exit(3)
