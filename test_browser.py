"""Disposable browser smoke test. Mock desk, audio, and identity on an ephemeral loopback port."""
from pathlib import Path
import io, os, sys, asyncio, base64
from unittest.mock import AsyncMock, Mock, patch
sys.path.insert(0,str(Path.home()/"AppData"/"Local"/"Temp"/"SkydiveRemote-qa"))
sys.path.insert(0,str(Path.home()/"AppData"/"Local"/"SkydiveRemote"/"packages"))
from PIL import Image
from playwright.async_api import async_playwright
from aiohttp import web
frame=io.BytesIO()
Image.new("RGB",(1024,576),(20,39,63)).save(frame,"JPEG")
desk=Mock()
desk.desktop_ready.return_value=True
desk.skydive_view.return_value=dict(cx=.5,mic=1087/1920,y=45/1080)
desk.capture.return_value=frame.getvalue()
audio=Mock()
audio.default_playback_is_cable.return_value=False
audio.default_mic_is_cable.return_value=True
audio.list_cables.return_value=['Mock cable']
audio.CablePlayer.return_value.feed.return_value=True
voice=Mock(start=AsyncMock(return_value="started"),stop=AsyncMock(return_value="stopped"),
           StartError=RuntimeError)
reader=Mock()
reader.Replies.return_value.next_events.return_value=[]
with patch.dict(sys.modules,win_desktop=desk,win_audio=audio,voice_start=voice,reply_reader=reader):
    import server
async def main():
    # Eight 40 ms blocks of a synthetic 500 Hz square wave. Keep the mock in
    # place even through reconnects, so a regression can't open real speakers.
    packet=(24000,(b'\x00\x10'*24+b'\x00\xf0'*24)*20)
    packets=iter([packet]*8)
    feed=Mock(ready=True,failed=False)
    feed.pop.side_effect=lambda:next(packets,None)
    with patch.object(server,'SpeakerFeed',return_value=feed) as speakers:
        await exercise(speakers)

async def exercise(speakers):
    host=server.Hub('localhost','test',set())
    host.ready=True
    server.allowed_client=lambda *a:True
    runner=web.AppRunner(host.app())
    await runner.setup()
    site=web.TCPSite(runner,'127.0.0.1',0)
    await site.start()
    host.url="http://127.0.0.1:"+str(runner.addresses[0][1])
    errors=[]
    try:
        async with async_playwright() as automation:
            browser=await automation.chromium.launch(channel="msedge",headless=True,
                args=['--mute-audio','--use-fake-device-for-media-stream','--use-fake-ui-for-media-stream','--disable-background-networking'])
            page=await browser.new_page(viewport={'width':428,'height':830},has_touch=True,is_mobile=True,permissions=['microphone'])
            page.set_default_timeout(6000)
            page.on('pageerror',lambda ex:errors.append(str(ex)))
            page.on('console',lambda msg: print(msg.type,msg.text[:145]) if msg.type=='error' else None)
            try:
                await page.add_init_script("""{
                    window.scheduledSound = window.micRequests = 0;
                    const start = AudioBufferSourceNode.prototype.start;
                    AudioBufferSourceNode.prototype.start = function(...args) {
                        const result = start.apply(this,args);
                        if (this.buffer?.getChannelData(0).some(v=>Math.abs(v)>.001))
                            window.scheduledSound++;
                        return result;
                    };
                    const getMic = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
                    navigator.mediaDevices.getUserMedia = (...args) => {
                        window.micRequests++;
                        return getMic(...args);
                    };
                }""")
                await page.goto(host.url)
                await page.fill('#pin',host.pin)
                await page.tap('#join')
                await page.wait_for_selector('#waiting',state='hidden')
                await page.wait_for_selector('#talk',state='visible')
                await page.wait_for_selector('canvas[width="1024"]')
                speakers.assert_not_called()
                assert await page.get_attribute('#sound','aria-pressed')=='false'
                await page.set_viewport_size({'width':320,'height':670})
                await page.tap('#sound')
                await page.wait_for_selector('#sound[aria-pressed="true"]')
                await page.wait_for_function('window.scheduledSound > 0')
                speakers.assert_called_once_with()
                sound=await page.locator('#sound').bounding_box()
                end=await page.locator('#disconnect').bounding_box()
                assert 0 <= sound['x'] and sound['x']+sound['width'] <= end['x']
                assert end['x']+end['width'] <= 320
                await page.tap('#sound')
                await page.wait_for_selector('#sound[aria-pressed="false"]')
                async with asyncio.timeout(3):
                    while not speakers.return_value.close.called:await asyncio.sleep(.02)
                assert await page.evaluate('window.micRequests === 0')
                assert host.audio is None and await page.inner_text('#audioState')=='Mic off'
                audio.CablePlayer.assert_not_called()
                voice.start.assert_not_awaited()
                await page.set_viewport_size({'width':428,'height':830})
                print('PASS: PC sound schedules non-silent audio, leaves mic off and closes cleanly')
                def sample(n):
                    buf=io.BytesIO()
                    Image.new('L',(180+n,32),255).save(buf,"PNG")
                    return dict(event="reply",id=n,png=base64.b64encode(buf.getvalue()).decode())
                assert await page.is_checked('#followReplies')
                # A recoverable error must not leave the reader quietly off.
                reader.Replies.return_value.next_events.side_effect=RuntimeError("temporary")
                await page.locator('#readSource',has_text='Reader paused').wait_for(state='attached')
                reader.Replies.return_value.next_events.side_effect=None
                async with asyncio.timeout(4):
                    while reader.Replies.call_count<2:await asyncio.sleep(.05)
                print('PASS: reader reconnects after a temporary failure')
                async def shot(name):
                    if os.getenv('SKY_TEST_SCREEN'):
                        await page.wait_for_timeout(230)
                        await page.screenshot(path=str(Path(os.environ['SKY_TEST_SCREEN'])/f'check-{name}.png'))
                await host.ws.send_json(sample(1))
                await page.wait_for_selector('#readImage')
                await page.wait_for_function('document.getElementById("readImage").naturalWidth===181')
                if os.getenv('SKY_TEST_SCREEN'):
                    await host.ws.send_json(dict(event="replyText",id=1,text="I don't drink coffee, but a latte sounds nice"))
                    await page.wait_for_selector('#readText')
                    await page.screenshot(path=str(Path(os.environ['SKY_TEST_SCREEN'])/'check-reader.png'))
                await host.ws.send_json(dict(event="replyText",id=1,text="First answer <b>from Skydive</b>"))
                await page.locator('#readText',has_text="First answer").wait_for()
                assert not await page.locator('#readText b').count()
                size=await page.locator('#readText').evaluate("e=>parseFloat(getComputedStyle(e).fontSize)")
                await page.tap('#larger')
                assert await page.locator('#readText').evaluate("e=>parseFloat(getComputedStyle(e).fontSize)")>size
                await page.tap('#changeSource')
                await page.wait_for_selector('#readImage')
                await page.wait_for_function('document.getElementById("readImage").naturalWidth===181')
                await host.ws.send_json(sample(2))
                await host.ws.send_json(dict(event='replyText',id=2,text="Second answer. "*40))
                await page.locator('#readText',has_text="Second answer").wait_for()
                for width,height in [(320,670),(375,700),(844,390),(428,830)]:
                    await page.set_viewport_size({'width':width,'height':height})
                    await page.wait_for_timeout(120)
                    if width>height:
                        await page.wait_for_selector('#deskPanel')
                        await page.tap('#edge')
                        await page.tap('#replyTab')
                        await page.wait_for_selector('#backDesk')
                        assert await page.is_hidden('#drawer')
                        await shot('wide-reader')
                        await page.tap('#backDesk')
                        await page.wait_for_selector('#stage')
                        await page.tap('#edge')
                        await page.tap('#replyTab')
                    assert await page.evaluate("document.documentElement.scrollWidth<=innerWidth"),width
                    assert (await page.locator('#halt').bounding_box())['y']<height-48
                await page.tap('#older')
                assert "First answer" in await page.inner_text('#readText')
                await page.tap('#newer')
                await page.tap('#desktopTab')
                await page.uncheck('#followReplies')
                await page.wait_for_timeout(200)
                assert reader.Replies.return_value.close.called
                await page.check('#followReplies')
                print('PASS: auto-open, image, literal text, size, history, layout and disable')
                for width,height in [(428,830),(375,700),(844,390),(390,740)]:
                    await page.set_viewport_size({'width':width,'height':height})
                    await page.wait_for_timeout(160)
                    assert await page.evaluate("document.documentElement.scrollWidth<=innerWidth")
                    print('layout',width,height,'talk bottom',await page.evaluate('document.getElementById("talk").getBoundingClientRect().bottom'))
                    if os.getenv('SKY_TEST_SCREEN'):
                        await page.screenshot(path=str(Path(os.environ['SKY_TEST_SCREEN'])/f'check-{width}.png'))
                await page.tap('#stage')
                assert desk.click.call_count==0
                # The landscape drawer never forwards gestures to the PC.
                await page.set_viewport_size({'width':844,'height':390})
                await page.wait_for_selector('#edge')
                await page.evaluate("""() => {
                    for(const [k,v] of Object.entries({left:47,right:47,bottom:21}))
                        document.body.style.setProperty('--'+k,v+'px');
                }""")
                for selector in ['#talk','#halt','#edge']:
                    b=await page.locator(selector).bounding_box()
                    assert b['x']>=47 and b['x']+b['width']<=844-47 and b['width']>=44
                    assert b['y']>=0 and b['y']+b['height']<=390-21 and b['height']>=44
                await page.tap('#edge')
                await shot('drawer')
                assert await page.is_visible('#sound') and await page.is_visible('#launch')
                assert await page.evaluate('drawer.scrollWidth===drawer.clientWidth')
                await page.tap('#touch')
                await page.wait_for_selector('#stage.enabled')
                assert await page.is_hidden('#drawer')
                await page.tap('#edge')
                await page.touchscreen.tap(231,112)
                await page.wait_for_selector('#drawer',state='hidden')
                await page.touchscreen.tap(22,113)  # Left gutter
                await page.tap('#edge')
                await page.tap('#keyboard')
                await page.fill('#text','Landscape typing')
                await shot('type')
                await page.tap('#compose button')
                await page.wait_for_selector('#drawer',state='hidden')
                async with asyncio.timeout(2):
                    while not desk.type_text.called:await asyncio.sleep(.02)
                desk.type_text.assert_called_once_with('Landscape typing')
                assert desk.click.call_count==0
                # Real Chromium touch events (not synthetic JS pointer events).
                cdp=await page.context.new_cdp_session(page)
                async def touch(kind,xy=None):
                    await cdp.send('Input.dispatchTouchEvent',dict(type=kind,touchPoints=[] if xy is None else [dict(x=xy[0],y=xy[1],id=1)]))
                async def stroke(start,end,slow=.09):
                    await touch('touchStart',start)
                    for j in range(1,9):
                        await page.wait_for_timeout(slow*1000)
                        await touch('touchMove',tuple(a+(b-a)*j/8 for a,b in zip(start,end)))
                    await touch('touchEnd')
                    await page.wait_for_timeout(140)
                await stroke((400,140),(400,200))
                assert desk.scroll.called and all(c.args[2]>0 for c in desk.scroll.call_args_list)
                desk.scroll.reset_mock()
                await stroke((400,140),(460,140))
                assert desk.scroll.called and all(c.args[-1]=='horizontal' and c.args[2]<0 for c in desk.scroll.call_args_list)
                desk.scroll.reset_mock()
                await touch('touchStart',(400,140))
                await page.wait_for_timeout(620)
                await touch('touchEnd')
                await page.wait_for_timeout(150)
                assert desk.right_click.call_count==1 and desk.click.call_count==0
                await page.tap('#edge')
                await page.tap('[data-gesture="drag"]')
                await page.wait_for_selector('#drawer',state='hidden')
                await stroke((400,140),(455,190))
                assert desk.drag_start.call_count==1 and desk.drag_move.called and desk.drag_release.call_count==1
                assert desk.click.call_count==0
                await touch('touchStart',(400,140))
                await touch('touchMove',(430,160))
                await page.wait_for_timeout(100)
                await touch('touchCancel')
                await page.wait_for_timeout(150)
                assert desk.drag_release.call_count==2
                await page.tap('#edge')
                await page.tap('[data-gesture="scroll"]')
                await page.wait_for_selector('#drawer',state='hidden')
                # Pinch while in Scroll, then swipe; must scroll, not pan.
                await cdp.send('Input.dispatchTouchEvent',dict(type='touchStart',touchPoints=[dict(x=350,y=155,id=1),dict(x=450,y=155,id=2)]))
                await cdp.send('Input.dispatchTouchEvent',dict(type='touchMove',touchPoints=[dict(x=300,y=155,id=1),dict(x=500,y=155,id=2)]))
                await cdp.send('Input.dispatchTouchEvent',dict(type='touchEnd',touchPoints=[]))
                await page.wait_for_timeout(100)
                assert await page.evaluate('scale>1.2')
                await stroke((400,140),(400,190))
                assert desk.scroll.called
                await page.tap('#edge')
                await page.tap('[data-gesture="pan"]')
                await page.wait_for_selector('#drawer',state='hidden')
                desk.scroll.reset_mock()
                await stroke((400,140),(400,190))
                assert not desk.scroll.called
                await page.tap('#edge')
                await page.tap('#fit')
                await page.wait_for_selector('#drawer',state='hidden')
                assert await page.evaluate("scale===1 && gestureMode==='scroll'")
                await cdp.detach()
                print('PASS: slow vertical and horizontal scrolling, right-click, real drag and cancellation, pinch, zoomed scrolling and Pan')
                await page.tap('#edge')
                await page.tap('#touch')
                await page.wait_for_selector('#touch[aria-pressed="false"]',state='attached')
                await page.evaluate("['left','right','bottom'].forEach(key=>document.body.style.removeProperty('--'+key))")
                await page.set_viewport_size({'width':390,'height':740})
                await page.wait_for_selector('#edge',state='hidden')
                print('PASS: right drawer, safe areas, Type, no click-through or gutter input')
                await page.select_option('#quality','data')
                await page.tap('#launch')
                await page.locator('#feedback',has_text='Skydive detected').wait_for()
                assert await page.input_value('#quality')=='detail'
                assert await page.get_attribute('#touch','aria-pressed')=='false'
                assert desk.click.call_count==0
                for n,(width,height) in enumerate([(428,812),(844,390),(375,700)]):
                    await page.set_viewport_size({'width':width,'height':height})
                    await page.wait_for_timeout(240)
                    stage=await page.locator('#stage').bounding_box()
                    desktop=await page.locator('#screen').bounding_box()
                    x=desktop['x']+desktop['width']*1087/1920
                    y=desktop['y']+desktop['height']*45/1080
                    if n==0:
                        assert abs(desktop['width']/stage['width']-10)<.02
                        assert abs(x-stage['x']-stage['width']/2)<1
                        assert abs(y-stage['y']-stage['height']*45/108)<1
                        await page.tap('#touch')
                        await page.wait_for_selector('#stage.enabled')
                        await host.ws.send_json(sample(3))
                        await page.locator('#replyCount',has_text='3').wait_for()
                        assert await page.is_visible('#deskPanel')
                        assert await page.get_attribute('#touch','aria-pressed')=='true'
                    else:
                        assert abs(desktop['width']-min(width-28 if width<height else width,height*16/9))<1
                        assert abs(desktop['x']+desktop['width']/2-width/2)<1
                    await page.touchscreen.tap(round(x),round(y))
                    await page.wait_for_timeout(130)
                    assert desk.click.call_count==n+1
                    ux,uy=desk.click.call_args.args
                    assert abs(ux*1920-1087)<3 and abs(uy*1080-45)<3
                print('PASS: mic position and click mapping in both orientations')
                assert await page.is_checked('#autoStart')
                voice.start.assert_not_awaited()
                started,ready=asyncio.Event(),asyncio.Event()
                async def wait_for_skydive(*args,**kwargs):
                    started.set()
                    await ready.wait()
                    return 'started'
                voice.start.side_effect=wait_for_skydive
                await page.tap('#talk')
                await asyncio.wait_for(started.wait(),5)
                await page.locator('#audioState',has_text='Starting Skydive').wait_for()
                await page.wait_for_timeout(250)
                audio.CablePlayer.return_value.feed.assert_not_called()
                ready.set()
                await page.locator('#delivery',has_text='received').wait_for()
                voice.start.assert_awaited_once()
                assert 'Listening' in await page.inner_text('#feedback')
                # The first delivery notice can arrive before seven audio packets.
                async with asyncio.timeout(4):
                    while audio.CablePlayer.return_value.feed.call_count<=6:
                        await asyncio.sleep(.04)
                assert desk.click.call_count==3 and desk.open_skydive.call_count==1
                stopping,stopped=asyncio.Event(),asyncio.Event()
                async def wait_for_stop():
                    stopping.set()
                    await stopped.wait()
                    return "stopped"
                voice.stop.side_effect=wait_for_stop
                await page.tap('#halt')
                await asyncio.wait_for(stopping.wait(),5)
                await page.wait_for_selector('#stopStatus[data-state="pending"]')
                assert host.audio is None and await page.inner_text('#audioState')=='Mic off'
                assert await page.get_attribute('#touch','aria-pressed')=='false'
                await host.ws.send_json(sample(4))
                await host.ws.send_json(dict(event="replyText",id=4,text="A reply as the microphone stops"))
                await page.locator('#readText',has_text="microphone stops").wait_for()
                assert await page.is_visible('#stopStatus')
                for control in ['talk','toggle','hold','touch','keyboard','halt','launch','autoStart']:
                    assert await page.is_disabled('#'+control),control
                await host.ws.send_json(dict(event='stopped',confirmed=True,attemptId=999,message='Wrong attempt'))
                await page.wait_for_timeout(130)
                assert await page.get_attribute('#stopStatus','data-state')=='pending'
                stopped.set()
                await page.wait_for_selector('#stopStatus[data-state="confirmed"]')
                assert await page.inner_text('#stopTitle')=='Stop confirmed'
                assert await page.is_visible('#readText')
                await page.tap('#desktopTab')
                print('PASS: replies respect active control and stay readable after Stop')
                assert await page.is_enabled('#talk') and await page.is_enabled('#touch')
                assert await page.is_enabled('#halt') and await page.is_enabled('#launch')
                voice.stop.assert_awaited_once()
                desk.key.assert_not_called()
                print('PASS: Stop mutes immediately, locks controls and waits for matching PC confirmation')
                await page.uncheck('#autoStart')
                await page.tap('#talk')
                await page.locator('#audioState',has_text='Sending audio').wait_for()
                assert await page.is_hidden('#stopStatus')
                await page.set_viewport_size({'width':812,'height':375})
                await page.wait_for_selector('#floatDock #talk.active')
                assert await page.get_attribute('#talk','aria-label')=='Tap to mute'
                assert host.audio is not None
                await shot('wide-live')
                await page.tap('#talk')
                await page.wait_for_selector('#talk[aria-label="Tap to talk"]')
                async with asyncio.timeout(2):
                    while host.audio is not None:await asyncio.sleep(.02)
                await page.set_viewport_size({'width':375,'height':700})
                await page.wait_for_selector('#voice #talk')
                print('PASS: live voice survives rotation and floating mute stops transmission')
                await page.check('#autoStart')
                await page.tap('#hold')
                assert await page.is_hidden('#autoStart')
                await page.locator('#talk').scroll_into_view_if_needed()
                button=await page.locator('#talk').bounding_box()
                await page.mouse.move(button['x']+button['width']/2,button['y']+button['height']/2)
                await page.mouse.down()
                await page.locator('#audioState',has_text='Sending audio').wait_for()
                await page.mouse.up()
                await page.locator('#audioState',has_text='Mic off').wait_for()
                await page.tap('#toggle')
                voice.start.assert_awaited_once()
                voice.stop.assert_awaited_once()
                print('PASS: automatic start gates audio, manual Tap and Hold skip the shortcut')
                assert await page.locator('#barZoom').count()==0
                await page.tap('#fit')
                assert await page.input_value('#quality')=='data'
                assert await page.evaluate('document.getElementById("screen").getBoundingClientRect().width===document.getElementById("stage").getBoundingClientRect().width')
                desk.skydive_view.return_value=dict(cx=175/1920,mic=302/1920,y=45/1080)
                await page.tap('#launch')
                await page.locator('#feedback',has_text='Skydive detected').wait_for()
                for width,height in [(428,812),(844,390)]:
                    await page.set_viewport_size({'width':width,'height':height})
                    await page.wait_for_timeout(240)
                    stage=await page.locator('#stage').bounding_box()
                    desktop=await page.locator('#screen').bounding_box()
                    if width<height:
                        x=desktop['x']+desktop['width']*302/1920
                        assert abs(x-stage['x']-stage['width']/2)<1
                    else:
                        assert abs(desktop['height']-height)<1
                        assert abs(desktop['width']-height*16/9)<1
                assert desk.click.call_count==3
                assert await page.is_hidden('#drawer') and await page.is_visible('#edge')
                await page.tap('#edge')
                await page.tap('#fill')
                desktop=await page.locator('#screen').bounding_box()
                assert abs(desktop['width']-width)<1 and desktop['y']<0
                await page.mouse.move(400,190)
                await page.mouse.down()
                await page.mouse.move(400,310,steps=6)
                await page.mouse.up()
                assert abs((await page.locator('#screen').bounding_box())['y'])<1
                assert desk.click.call_count==3
                await page.tap('#edge')
                await page.tap('#fit')
                assert await page.is_hidden('#drawer')
                assert (await page.locator('#screen').bounding_box())['x']>0
                print('PASS: shifted toolbar and mic with no automatic clicks')
                voice.stop.side_effect=voice.StartError("Check the PC toolbar.")
                await page.tap('#halt')
                await page.wait_for_selector('#stopStatus[data-state="unconfirmed"]')
                assert await page.inner_text('#stopTitle')=='Stop unconfirmed'
                assert 'Check the PC toolbar.' in await page.inner_text('#stopDetail')
                assert await page.is_enabled('#halt') and await page.is_enabled('#talk')
                await page.tap('#edge')
                await page.tap('#fit')
                assert await page.is_visible('#stopStatus')
                desk.key.assert_not_called()
                print('PASS: unconfirmed Stop stays visible when changing views')
                await page.tap('#edge')
                await page.check('#remember')
                await page.wait_for_selector('#pause',state='visible')
                await page.tap('#pause')
                await page.wait_for_selector('#pair')
                assert await page.is_visible('#stopStatus')
                assert await page.is_hidden('#landscapeUI')
                assert not await page.inner_text('#readText')
                assert await page.get_attribute('#readImage','src') is None
                await page.reload()
                await page.tap('#join')
                await page.wait_for_selector('#edge')
                await page.tap('#edge')
                await page.wait_for_selector('#pause',state='visible')
                assert await page.is_checked('#remember')
                assert await page.get_attribute('#touch','aria-pressed')=='false'
                await page.tap('#disconnect')
                await page.wait_for_selector('#pair')
                assert not await page.evaluate("document.body.classList.contains('immersive')")
                assert not errors,errors
                print("PASS: phone layout, PIN, stream, tap gate, shortcut, synthetic mic to mock cable, stop, disconnect")
            finally:
                if errors: print(errors)
                await browser.close()
    finally:await runner.cleanup()
if __name__=="__main__":asyncio.run(main())
