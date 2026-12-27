'use strict';
const $=id=>document.getElementById(id);
const stage=$('stage'),canvas=$('screen'),ctx=canvas.getContext('2d',{alpha:false});
let ws,paired=false,enabled=false,manualHold=false,micOn=false,routing=false,flowing=false,ok=false;
let startingSkydive=false,talkTimer=0;
let pendingStop=null,stopTimer=0;
let pin=location.hash.slice(1),ticker=0,lastPong=0,frames=0,frameTime=0,activeKey=null;
let scale=1,dx=0,dy=0,tap=null,prev=null,timeout=0,gen=0,holdPointer=-1;
let gesture=null,gestureMode='scroll',gestureVersion=0,dragTimer=0;
const gestureButtons=[...document.querySelectorAll('[data-gesture]')];
// The original PC position is a fallback for older hosts. These are view anchors only.
// The user's actual tap always determines the Windows input coordinates.
const anchors={mic:{x:1087/1920,y:45/1080,scale:10},bar:{x:.5,y:45/1080,scale:4.5}};
let focusView=null,returnQuality=null,awaitingOpen=false;
const points=new Map();
const sideways=matchMedia('(orientation:landscape) and (max-height:620px), (orientation:landscape) and (pointer:coarse)');
let wide=false,fillMode=false,fadeTimer=0,noticeTimer=0,stopFade=0;
const placements=[];
if(pin)history.replaceState({},'',location.pathname);
let secured=false,enrollOptions=null,requestOptions=null,fetchId=0,accessTimer=0,authenticating=false;
let retrySeconds=2,windowsLocked=false,recoveryAddress=null;
const canUseKey=!!(window.isSecureContext&&window.PublicKeyCredential&&navigator.credentials);
const fromURL=s=>Uint8Array.from(atob(s.replace(/-/g,'+').replace(/_/g,'/')),c=>c.charCodeAt(0));
const asURL=buffer=>btoa(String.fromCharCode(...new Uint8Array(buffer))).replace(/\+/g,'-').replace(/\//g,'_').replace(/=+$/,'');
function publicOptions(raw){
 const opts={...raw,challenge:fromURL(raw.challenge)};
 if(raw.user)opts.user={...raw.user,id:fromURL(raw.user.id)};
 for(const field of ['allowCredentials','excludeCredentials']){
  if(raw[field])opts[field]=raw[field].map(c=>({...c,id:fromURL(c.id)}));
 }
 return {publicKey:opts};
}
function credentialResult(key){
 const response={};
 for(const field of ['clientDataJSON','attestationObject','authenticatorData','signature','userHandle']){
  if(key.response[field])response[field]=asURL(key.response[field]);
 }
 return {id:key.id,rawId:asURL(key.rawId),type:key.type,response};
}
const cache=x=>{
 try{
  if(x===undefined){
   const temp=sessionStorage.getItem('resume');
   const saved=JSON.parse(localStorage.getItem('remoteLink')||'null');
   if(saved&&saved.until>Date.now())return saved.token;
   localStorage.removeItem('remoteLink');return temp;
  }
  if(x)sessionStorage.setItem('resume',x);
  else{sessionStorage.removeItem('resume');localStorage.removeItem('remoteLink');}
 }catch{}
};
function remember(seconds){
 $('remember').checked=seconds>0;$('pause').hidden=!seconds;
 try{
  if(seconds>0)localStorage.setItem('remoteLink',JSON.stringify({token:activeKey,until:Date.now()+seconds*1000}));
  else localStorage.removeItem('remoteLink');
 }catch{
  if(seconds>0){send('remember',{enabled:false});hint('Safari storage unavailable. Keep this tab open.',true);}
  return;
 }
 $('rememberInfo').textContent=seconds?'Use Pause to come back in this browser. End or Stop server forgets this pairing.':'Optional. Return in this browser without another PIN while the PC host is running. End forgets this device.';
}
$('remember').onchange=()=>send('remember',{enabled:$('remember').checked});
$('pause').onclick=()=>end(secured?'Use your passkey to return. Skydive may still be listening on the PC.':'Remote paused. Tap Reconnect when ready. Skydive may still be listening on the PC.');
function trustUI(saved,options=null){
 secured=saved;enrollOptions=options;
 $('keyOffer').hidden=!options||saved;
 $('keySaved').hidden=!saved;
 $('temporary').hidden=saved;
 $('saveKey').disabled=!canUseKey;
 $('keyMessage').textContent=canUseKey?'':'Open this link in Safari to set up a passkey.';
 if(saved){
  cache('');activeKey=null;$('remember').checked=false;
  $('pause').hidden=false;$('pause').textContent='Lock remote';
 }else $('pause').textContent='Pause & return later';
}
$('saveKey').onclick=async()=>{
 const s=ws;
 if(!enrollOptions||!paired||!s||!canUseKey||authenticating)return;
 speaker.close();mute();inputs(false);send('control',{enabled:false});
 $('saveKey').disabled=true;$('keyMessage').textContent='Approve the passkey on your iPhone.';
 authenticating=true;
 try{
  const key=await navigator.credentials.create(publicOptions(enrollOptions));
  if(ws!==s||!paired||document.hidden)return;
  $('keyMessage').textContent='Confirming with the PC…';
  send('enroll',{registration:credentialResult(key)});
 }catch{
  if(ws===s){
   $('saveKey').disabled=false;
   $('keyMessage').textContent='Try again with Apple Passwords. Check Settings → General → AutoFill & Passwords, or use the temporary option below.';
  }
 }finally{authenticating=false;if(!ws&&!document.hidden)checkAccess();}
};
function clearAccess(){
 ++fetchId;clearTimeout(accessTimer);requestOptions=null;
 $('unlock').disabled=true;
}
function showWindowsRecovery(address=null){
 windowsLocked=true;recoveryAddress=typeof address==='string'&&/^100\.\d{1,3}\.\d{1,3}\.\d{1,3}:21118$/.test(address)?address:null;
 $('pairTitle').textContent='Unlock Windows on your PC';
 $('pairMsg').textContent='Windows is locked or unavailable. Skydive Remote cannot type on the Windows sign-in screen.';
 $('auth').hidden=true;$('unlock').hidden=true;$('retryAccess').hidden=true;
 if(!$('windowsRecovery'))return;
 $('windowsRecovery').hidden=false;$('recoveryReady').hidden=!recoveryAddress;
 $('recoveryStatus').textContent=recoveryAddress?'Use the separate RustDesk connection to enter your Windows Hello PIN.':'Remote PIN entry is not yet configured for this iPhone. Unlock Windows locally until the private RustDesk setup is verified.';
 $('recoveryAddress').value=recoveryAddress||'';
}
function hideWindowsRecovery(){
 const wasLocked=windowsLocked;windowsLocked=false;recoveryAddress=null;
 if($('windowsRecovery')){$('windowsRecovery').hidden=true;$('recoveryReady').hidden=true;$('recoveryAddress').value='';$('recoveryFeedback').textContent='';}
 return wasLocked;
}
if($('checkWindows'))$('checkWindows').onclick=()=>{ $('recoveryFeedback').textContent='Checking Windows...';checkAccess(); };
if($('copyRecovery'))$('copyRecovery').onclick=async()=>{
 if(!recoveryAddress)return;
 try{await navigator.clipboard.writeText(recoveryAddress);$('recoveryFeedback').textContent='Address copied. Open RustDesk and paste it into the connection field.';}
 catch{$('recoveryAddress').select();$('recoveryFeedback').textContent='Select and copy the address manually.';}
};
async function checkAccess(){
 if(ws||document.hidden||authenticating)return;
 clearAccess();
 const id=fetchId;
 const ctrl=new AbortController(),cutoff=setTimeout(()=>ctrl.abort(),8000);
 try{
  const res=await fetch('/access',{headers:{'X-Remote-Access':'1'},cache:'no-store',signal:ctrl.signal});
  if(!res.ok)throw new Error();
  const info=await res.json();
  if(typeof info?.secured!=='boolean')throw new Error();
  if(id!==fetchId||ws||document.hidden)return;
  retrySeconds=2;
  const wasSecured=secured;
  secured=!!info.secured;
  if(info.desktopAvailable===false&&info.recoveryEligible===true){
   showWindowsRecovery(info.recoveryAddress);
   if($('recoveryFeedback'))$('recoveryFeedback').textContent='Still waiting for Windows. This page checks automatically.';
   accessTimer=setTimeout(checkAccess,5000);
   return;
  }
  const wasLocked=hideWindowsRecovery();
  if(wasLocked){$('pairMsg').textContent='Windows is available. Use Face ID to reconnect safely.'; $('pairMsg').dataset.notice='1';}
  $('auth').hidden=secured;
  $('retryAccess').hidden=true;
  $('unlock').hidden=!secured;
  $('pairTitle').textContent=secured?'Unlock your PC remote':'Connect to your PC';
  if(secured){
   cache('');$('pin').value='';
   requestOptions=info.options;
   $('unlock').disabled=!canUseKey||!requestOptions;
   if(!requestOptions)$('pairMsg').textContent='Use the original iPhone on Tailscale. To change phones, choose Forget iPhone on the PC.';
   else if(!canUseKey)$('pairMsg').textContent='Open this address in Safari to use your passkey.';
   else if(!wasSecured||!$('pairMsg').dataset.notice)$('pairMsg').textContent='Use Face ID or your device passcode to return. The phone mic will stay off.';
   if(!requestOptions)$('retryAccess').hidden=false;
   // Keep a fresh challenge ready so Safari can prompt directly from the tap.
   accessTimer=setTimeout(checkAccess,90000);
  }else{
   if(wasSecured||$('pairMsg').dataset.retry)$('pairMsg').textContent=cache()?'Tap Reconnect to resume.':'Enter the code shown on the PC or scan its QR code.';
   $('join').textContent=cache()?'Reconnect':'Connect';
  }
  delete $('pairMsg').dataset.retry;
 }catch{
  if(id!==fetchId||ws||document.hidden||authenticating)return;
  if(windowsLocked){
   if($('recoveryFeedback'))$('recoveryFeedback').textContent='PC not reachable. If RustDesk is configured, open its saved PC connection; otherwise check Tailscale or unlock locally.';
   $('retryAccess').hidden=false;
   accessTimer=setTimeout(checkAccess,retrySeconds*1000);retrySeconds=Math.min(30,retrySeconds*2);
   return;
  }
  // Only refresh the access challenge. Unlock and microphone use require a tap.
  $('pairMsg').textContent='Can’t reach the PC. Check Tailscale. Retrying in '+retrySeconds+' seconds.';
  $('pairMsg').dataset.retry='1';delete $('pairMsg').dataset.notice;
  $('retryAccess').hidden=false;
  accessTimer=setTimeout(checkAccess,retrySeconds*1000);
  retrySeconds=Math.min(30,retrySeconds*2);
 }finally{clearTimeout(cutoff);}
}
$('retryAccess').onclick=checkAccess;
$('unlock').onclick=async()=>{
 if(windowsLocked||!requestOptions||ws||authenticating||document.hidden)return;
 const opts=requestOptions;
 clearAccess();authenticating=true;
 $('pairMsg').textContent='Confirm on your iPhone…';
 try{
  const key=await navigator.credentials.get(publicOptions(opts));
  if(!document.hidden)connect(null,{assertion:credentialResult(key),challenge:opts.challenge});
 }catch{
  $('pairMsg').textContent='Still locked. Tap Unlock with passkey to try again.';
  $('pairMsg').dataset.notice='1';
 }finally{authenticating=false;if(!ws&&!document.hidden)checkAccess();}
};
function send(action,data={}){
 if(pendingStop&&!['stop','ack','ping','quality','pause','disconnect','reader','speaker'].includes(action))return;
 if(paired&&ws?.readyState===1)ws.send(JSON.stringify({action,...data}));
}
function hint(s,warn=false){
 if(pendingStop)return;
 $('feedback').textContent=s;$('feedback').classList.toggle('warn',warn);
 clearTimeout(noticeTimer);
 $('feedback').classList.toggle('flash',wide);
 if(wide)noticeTimer=setTimeout(()=>$('feedback').classList.remove('flash'),warn?6500:2800);
}
function inputs(on){
 if(!on)resetGesture();
 enabled=on;updateGestureModes();$('touch').setAttribute('aria-pressed',on);stage.classList.toggle('enabled',on);
 if(!on){$('keys').hidden=true;$('text').value='';}
}
function devices(d){
 ok=d.cable&&!d.playback;
 $('talk').disabled=!ok||!!pendingStop;
 if(!micOn)$('delivery').textContent=d.playback?'Check PC speakers':!d.cable?'No VB-CABLE':d.preferred?'VB-CABLE ready':'Check PC input';
 if(!ok||!d.preferred)hint(d.playback?'On the PC select physical speakers for playback.':!d.cable?'VB-CABLE is unavailable. Check the PC.':'Select CABLE Output as the PC microphone before speaking.',true);
}
const speaker=createSpeaker($('sound'),send,hint);
$('sound').onclick=()=>{if(paired)speaker.toggle();};
const mic=new PhoneMic({
 onPCM:b=>{if(paired&&routing&&ws?.readyState===1&&ws.bufferedAmount<24000)ws.send(b);},
 onLevel:l=>{[...$('meter').children].forEach((e,i)=>e.style.height=l?Math.round(4+Math.min(l*1.6,1)*[9,17,23,15,7][i])+'px':'');},
 onError:m=>{mute();hint(m,true);}
});
function label(){
 $('talkLabel').textContent=micOn?(manualHold?'Release to mute':routing?'Tap to mute':'Tap to cancel'):(manualHold?'Hold to talk':'Tap to talk');
 $('talk').setAttribute('aria-label',$('talkLabel').textContent);
 $('talk').title=$('talkLabel').textContent;
 $('talk').classList.toggle('pending',micOn&&!routing);
 $('talk').classList.toggle('active',micOn);
 $('audioState').textContent=micOn?(routing?'Sending audio':startingSkydive?'Starting Skydive':'Requesting mic'):'Mic off';
 $('autoStart').disabled=micOn||!!pendingStop;
 $('launch').disabled=startingSkydive||!!pendingStop;
}
function mute(tell=true){
 ++gen;clearTimeout(talkTimer);mic.stop();if(micOn&&tell)send('mute');
 if(tell&&startingSkydive)hint('Phone muted. Check the toolbar in case Skydive already started.');
 else if(tell&&routing)hint('Phone muted. Skydive may still be listening on the PC.');
 micOn=routing=flowing=startingSkydive=false;
 speaker.speaking(false);
 $('delivery').textContent=ok?'VB-CABLE ready':'Check PC sound';label();
}
function talkHint(){
 hint(!manualHold&&$('autoStart').checked?'Tap to talk starts Skydive. Wait for Listening before speaking.':'Start Skydive with Stream Deck first. Look for Listening before speaking.');
}
async function talk(){
 if(!ok||!paired||micOn||pendingStop||document.hidden)return;
 if(wide&&!$('drawer').hidden)setDrawer(false);
 $('stopStatus').hidden=true;
 const version=++gen,auto=!manualHold&&$('autoStart').checked;
 micOn=true;speaker.speaking(true);label();
 try{
  await mic.start();if(version!==gen||!paired||document.hidden)return;
  if(auto){
   startingSkydive=true;awaitingOpen=false;label();
   $('delivery').textContent='Waiting for PC';
   hint('Starting Skydive. Wait for Listening before speaking.');
  }
  send('talk',{attemptId:version,startSkydive:auto});
  talkTimer=setTimeout(()=>{
   if(version!==gen||flowing)return;
   const pending=startingSkydive;
   mute();hint(pending?'No start confirmation. Check the toolbar. Turn off Auto-start Skydive to use Stream Deck.':'No audio confirmation from the PC. Check your connection.',true);
  },auto?38000:4600);
 }catch(e){if(version===gen){mute();hint(e.message,true);}}
}
function setMode(hold){
 mute();manualHold=hold;$('toggle').setAttribute('aria-pressed',!hold);$('hold').setAttribute('aria-pressed',hold);
 $('autoOption').hidden=hold;$('holdNote').hidden=!hold;label();talkHint();
}
$('autoStart').onchange=talkHint;
$('toggle').onclick=()=>setMode(false);$('hold').onclick=()=>setMode(true);
$('talk').onclick=()=>{if(!manualHold)micOn?mute():talk();};
$('talk').oncontextmenu=e=>e.preventDefault();
$('talk').onpointerdown=e=>{if(manualHold&&e.isPrimary){e.preventDefault();holdPointer=e.pointerId;e.currentTarget.setPointerCapture(e.pointerId);talk();}};
for(const k of ['pointerup','pointercancel','lostpointercapture'])$('talk').addEventListener(k,e=>{
 if(manualHold&&e.pointerId===holdPointer){holdPointer=-1;mute();}
});
// In landscape the stage covers the viewport. The canvas itself keeps the
// desktop's aspect ratio so Windows input maps to the image, never a gutter.
function transform(){
 const r=stage.getBoundingClientRect();
 if(!r.width||!r.height)return;
 const ratio=canvas.width&&canvas.height?canvas.width/canvas.height:16/9;
 const w=wide?Math.min(r.width,r.height*ratio):r.width,h=wide?w/ratio:r.height;
 canvas.style.width=wide?w+'px':'';
 canvas.style.height=wide?h+'px':'';
 if(wide&&fillMode)scale=Math.max(r.width/w,r.height/h);
 const clamp=(offset,room)=>room>=0?room/2:Math.max(room,Math.min(0,offset));
 dx=clamp(dx,r.width-w*scale);dy=clamp(dy,r.height-h*scale);
 canvas.style.transform='translate('+dx+'px,'+dy+'px) scale('+scale+')';
}
function resetGesture(){
 finishDrag();points.clear();tap=prev=gesture=null;clearTimeout(timeout);$('ring').style.display='none';
}
function quality(value){
 if($('quality').value===value)return;
 $('quality').value=value;send('quality',{value});
}
function fit(fill=false){
 awaitingOpen=false;focusView=null;resetGesture();scale=1;dx=dy=0;
 fillMode=wide&&fill;
 if(fillMode){
  const r=stage.getBoundingClientRect(),ratio=canvas.width&&canvas.height?canvas.width/canvas.height:16/9;
  dx=(r.width-Math.max(r.width,r.height*ratio))/2;
  dy=(r.height-Math.max(r.height,r.width/ratio))/2;
 }
 transform();
 if(returnQuality!==null){quality(returnQuality);returnQuality=null;}
}
function positionView(){
 if(!focusView)return;
 const a=anchors[focusView],r=stage.getBoundingClientRect();
 if(!r.width||!r.height)return;
 resetGesture();scale=a.scale;dx=(.5-a.x*scale)*r.width;dy=(.5-a.y*scale)*r.height;transform();
}
function focusToolbar(mode,reveal=true){
 awaitingOpen=false;
 if(wide){hint('Skydive is ready. Tap the microphone to talk.');return;}
 if(returnQuality===null)returnQuality=$('quality').value;
 quality('detail');focusView=mode;positionView();
 if(mode==='mic'){
  hint('Skydive detected. Use Tap to talk with Auto-start Skydive, or start it with Stream Deck.');
 }else hint('Full toolbar. Tap Open Skydive to zoom to the mic or Fit to see the desktop.');
 const r=stage.getBoundingClientRect();
 if(reveal&&(r.top<0||r.bottom>innerHeight))stage.scrollIntoView({block:'nearest',behavior:'instant'});
}
$('fit').onclick=()=>{replies.desktop();fit();if(gestureVersion>=12)setGestureMode('scroll');setDrawer(false);hint(enabled?'Full desktop. Control is on.':'Full desktop.');};
$('fill').onclick=()=>{replies.desktop();fit(true);if(gestureVersion>=12)setGestureMode('pan');setDrawer(false);hint('Pan to see the edges. Choose Scroll for Windows scrolling.');};
function resizeView(){if(focusView)positionView();else transform();}
window.addEventListener('resize',resizeView);
if(window.ResizeObserver)new ResizeObserver(resizeView).observe(stage);
function xy(x,y){
 const r=canvas.getBoundingClientRect();return {x:Math.max(0,Math.min(1,(x-r.left)/r.width)),y:Math.max(0,Math.min(1,(y-r.top)/r.height))};
}
function pinch(){
 let [a,b]=points.values();return {x:(a.x+b.x)/2,y:(a.y+b.y)/2,d:Math.max(1,Math.hypot(b.x-a.x,b.y-a.y))};
}
function updateGestureModes(){
 if($('gestureModes'))$('gestureModes').hidden=gestureVersion<12;
 for(const b of gestureButtons){b.disabled=!enabled;b.setAttribute('aria-pressed',String(b.dataset.gesture===gestureMode));}
}
function setGestureMode(mode){resetGesture();gestureMode=mode;updateGestureModes();}
for(const b of gestureButtons)b.onclick=()=>{setGestureMode(b.dataset.gesture);setDrawer(false);hint(gestureMode==='drag'?'Drag mode: touch and move to drag Windows items.':gestureMode==='pan'?'Pan mode: move the zoomed view.':'Scroll mode: swipe vertically or horizontally.');};
function finishDrag(p){
 clearInterval(dragTimer);dragTimer=0;
 if(gesture?.dragging){gesture.dragging=false;send('dragEnd',p?xy(p.x,p.y):{});}
}
function dragUpdate(force=false){
 if(!gesture?.dragging)return;
 const now=performance.now();
 if(force||now-gesture.sent>=70){gesture.sent=now;send('dragMove',xy(gesture.last.x,gesture.last.y));}
}
function flushScroll(force=false){
 if(!gesture||!gesture.axis)return;
 const now=performance.now();
 if(!force&&now-gesture.sent<70)return;
 const unit=gestureVersion>=12?12:24;
 let steps=Math.max(-6,Math.min(6,Math.trunc(gesture.delta/unit)));
 if(!steps)return;
 gesture.delta-=steps*unit;gesture.sent=now;
 const axis=gesture.axis;
 // Finger-left moves content left, so wheel-right reveals the area to its right.
 if(axis==='horizontal')steps=-steps;
 send('scroll',{...xy(gesture.start.x,gesture.start.y),steps,...(gestureVersion>=12?{axis}:{})});
}
stage.oncontextmenu=e=>e.preventDefault();
stage.onpointerdown=e=>{
 if(e.button!==0)return;
 if(wide){
  const r=canvas.getBoundingClientRect();
  if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)return;
 }
 e.preventDefault();stage.setPointerCapture(e.pointerId);const p={x:e.clientX,y:e.clientY};points.set(e.pointerId,p);
 if(points.size===1){
  tap=p;gesture={start:p,last:p,began:performance.now(),sent:-Infinity,delta:0,axis:null,dragging:false};
 }else{finishDrag();tap=null;gesture=null;}
 prev=points.size===2?pinch():null;
};
stage.onpointermove=e=>{
 const old=points.get(e.pointerId);if(!old)return;
 const x=e.clientX,y=e.clientY;points.set(e.pointerId,{x,y});
 const distance=tap?Math.hypot(x-tap.x,y-tap.y):0;
 if(tap&&distance>7)tap=null;
 if(points.size===2&&prev){
  focusView=null;fillMode=false;
  let p=pinch(),r=stage.getBoundingClientRect(),s=Math.max(1,Math.min(16,scale*p.d/prev.d));
  dx=(p.x-r.left)-(prev.x-r.left-dx)*s/scale;dy=(p.y-r.top)-(prev.y-r.top-dy)*s/scale;
  scale=s;prev=p;transform();
 }else if(points.size===1&&gesture&&!tap){
  const g=gesture,first=!g.moving;g.moving=true;g.last={x,y};
  const mode=gestureVersion>=12?gestureMode:(scale>1.01?'pan':'scroll');
  if(!enabled||mode==='pan'){
   focusView=null;dx+=x-(first?g.start.x:old.x);dy+=y-(first?g.start.y:old.y);transform();
  }else if(canvas.width&&$('waiting').hidden){
   if(mode==='drag'){
    if(first){g.dragging=true;send('dragStart',xy(g.start.x,g.start.y));dragTimer=setInterval(()=>dragUpdate(true),500);}
    dragUpdate();
   }else{
    if(!g.axis)g.axis=gestureVersion>=12&&Math.abs(x-g.start.x)>Math.abs(y-g.start.y)?'horizontal':'vertical';
    g.delta+=g.axis==='horizontal'?x-(first?g.start.x:old.x):y-(first?g.start.y:old.y);
    flushScroll();
   }
  }
 }
};
stage.onpointerup=e=>{
 if(!points.has(e.pointerId))return;
 if(gesture?.dragging)finishDrag({x:e.clientX,y:e.clientY});
 else if(gesture?.moving)flushScroll(true);
 if(tap&&points.size===1&&Math.hypot(e.clientX-tap.x,e.clientY-tap.y)<8){
  if(enabled&&canvas.width&&$('waiting').hidden){
   const right=gestureVersion>=12&&performance.now()-gesture.began>=550;
   send(right?'rightClick':'tap',xy(e.clientX,e.clientY));let r=stage.getBoundingClientRect();
   if(!right&&focusView==='mic')hint('Check for Listening. If the tap has no effect, use Tap to talk with Auto-start Skydive.');
   Object.assign($('ring').style,{left:(e.clientX-r.left)+'px',top:(e.clientY-r.top)+'px',display:'block'});
   clearTimeout(timeout);timeout=setTimeout(()=>$('ring').style.display='none',240);
  }else hint('View only. Tap Control to use your PC’s mouse and keyboard.');
 }
 points.delete(e.pointerId);prev=tap=gesture=null;
};
stage.onpointercancel=stage.onlostpointercapture=e=>{if(points.has(e.pointerId))resetGesture();};
window.addEventListener('blur',resetGesture);
$('touch').onclick=()=>{replies.desktop();send('control',{enabled:!enabled});setDrawer(false);};
$('keyboard').onclick=()=>{
 replies.desktop();
 if(!enabled){send('control',{enabled:true});}
 $('keys').hidden=!$('keys').hidden;
 if(!$('keys').hidden){$('text').focus();sizeDrawer();}
};
$('compose').onsubmit=e=>{e.preventDefault();if(enabled&&$('text').value){send('text',{text:$('text').value});$('text').value='';setDrawer(false);}};
document.querySelectorAll('[data-key]').forEach(b=>b.onclick=()=>{if(enabled)send('key',{key:b.dataset.key});});
$('quality').onchange=()=>{returnQuality=null;send('quality',{value:$('quality').value});};
// Reuse the paired controls and their event handlers. The floating mic and
// Stop stay outside the scrollable sheet, including when the keyboard is up.
function wakeControls(){
 if(!wide)return;
 document.body.classList.remove('resting');
 clearTimeout(fadeTimer);
 if($('drawer').hidden)fadeTimer=setTimeout(()=>document.body.classList.add('resting'),2700);
}
function sizeDrawer(){
 if(!wide)return;
 const v=window.visualViewport;
 const root=document.body.style;
 root.setProperty('--visible-h',(v?.height||innerHeight)+'px');
 root.setProperty('--visible-y',(v?.offsetTop||0)+'px');
 if(!$('drawer').hidden&&document.activeElement===$('text')){
  const box=$('drawer'),field=$('compose').getBoundingClientRect();
  const r=box.getBoundingClientRect();
  if(field.top<r.top+6||field.bottom>r.bottom-6)box.scrollTop+=field.top-r.top-10;
 }
}
function setDrawer(open){
 if(!wide)return;
 resetGesture();
 const drawer=$('drawer');
 if(!open){
  if(drawer.contains(document.activeElement))document.activeElement.blur();
  $('keys').hidden=true;
 }
 drawer.hidden=$('veil').hidden=!open;
 $('edge').setAttribute('aria-expanded',String(open));
 $('edge').setAttribute('aria-label',open?'Close remote controls':'Open remote controls');
 $('viewer').inert=open;
 if(open){drawer.scrollTop=0;sizeDrawer();}
 wakeControls();
}
function layout(landscape){
 if(wide===landscape)return;
 if(holdPointer!==-1){holdPointer=-1;mute();}
 if(wide)setDrawer(false);
 if(document.activeElement===$('text'))$('text').blur();
 $('keys').hidden=true;
 clearTimeout(fadeTimer);clearTimeout(noticeTimer);
 $('feedback').classList.remove('flash');
 document.body.classList.remove('resting');
 wide=landscape;
 document.body.classList.toggle('immersive',wide);
 $('landscapeUI').hidden=!wide;
 if(wide){
  function place(id,parent){
   const node=$(id),anchor=document.createComment(id);
   node.before(anchor);placements.push({node,anchor});$(parent).append(node);
  }
  for(const id of ['halt','talk'])place(id,'floatDock');
  for(const id of ['brand','tools','gestureModes','keys','viewBar','commands','voice','trustBox','privacy'])if($(id))place(id,'drawer');
  replies.desktop();sizeDrawer();wakeControls();
 }else{
  for(const {node,anchor} of placements.reverse())anchor.replaceWith(node);
  placements.length=0;
  canvas.style.width=canvas.style.height='';
 }
 fit();window.scrollTo(0,0);
}
sideways.addEventListener('change',()=>{if(paired)layout(sideways.matches);});
window.visualViewport?.addEventListener('resize',sizeDrawer);
window.visualViewport?.addEventListener('scroll',sizeDrawer);
window.addEventListener('resize',sizeDrawer);
document.addEventListener('pointerdown',wakeControls,{passive:true});
document.addEventListener('keydown',e=>{if(e.key==='Escape'&&wide&&!$('drawer').hidden){setDrawer(false);$('edge').focus();}});
$('edge').onclick=()=>setDrawer($('drawer').hidden);
$('veil').onclick=()=>setDrawer(false);
$('backDesk').onclick=()=>replies.desktop();
const replies=createReplyPanel(send,
 ()=>!enabled&&!points.size&&!awaitingOpen&&$('keys').hidden&&$('drawer').hidden,
 reading=>{
  if(reading){
   awaitingOpen=false;resetGesture();
   if(enabled||!$('keys').hidden){inputs(false);send('control',{enabled:false});}
  }else resizeView();
 });
for(const id of ['desktopTab','replyTab'])$(id).addEventListener('click',()=>setDrawer(false));
$('launch').onclick=()=>{
 replies.desktop();setDrawer(false);
 if($('stopStatus').dataset.state==='confirmed')$('stopStatus').hidden=true;
 awaitingOpen=true;send('open');hint('Opening Skydive. Starting ChatGPT can take up to 30 seconds.');
};
function showStop(state,message){
 const notice=$('stopStatus');
 clearTimeout(stopFade);notice.classList.remove('quiet');
 if(state==='confirmed')stopFade=setTimeout(()=>notice.classList.add('quiet'),3600);
 notice.dataset.state=state;
 $('stopTitle').textContent={pending:'Stopping Skydive',confirmed:'Stop confirmed',unconfirmed:'Stop unconfirmed'}[state];
 $('stopDetail').textContent=message.replace('Phone muted. Stop unconfirmed. ', 'Phone muted. ');
 $('feedback').textContent='';notice.hidden=false;
}
function stopControls(){
 const busy=!!pendingStop;
 for(const id of ['touch','keyboard','halt','hold','toggle','remember'])$(id).disabled=busy;
 $('halt').setAttribute('aria-busy',String(busy));
 $('haltLabel').textContent=busy?'Stopping…':'Stop';
 $('saveKey').disabled=busy||!canUseKey||authenticating;
 $('talk').disabled=busy||!ok;label();
}
function finishStop(confirmed,message){
 clearTimeout(stopTimer);pendingStop=null;stopControls();
 showStop(confirmed?'confirmed':'unconfirmed',message);
}
$('halt').onclick=()=>{
 if(!paired||pendingStop)return;
 setDrawer(false);
 awaitingOpen=false;holdPointer=-1;resetGesture();mute(false);inputs(false);
 pendingStop={attemptId:gen};
 stopControls();
 showStop('pending','Phone muted. Waiting for the PC to verify that Skydive stopped.');
 send('stop',pendingStop);
 stopTimer=setTimeout(()=>{
  if(pendingStop)finishStop(false,'The PC did not reply. Skydive may still be listening. Check the toolbar.');
 },12000);
};
function end(reason,forget=false){
 layout(false);
 speaker.close(false);
 replies.clear();
 if(pendingStop)finishStop(false,'The connection closed before the PC could confirm. Skydive may still be listening.');
 if($('stopStatus').dataset.state==='unconfirmed')$('pair').before($('stopStatus'));
 else $('stopStatus').hidden=true;
 clearAccess();enrollOptions=null;holdPointer=-1;resetGesture();
 if(forget)cache('');
 clearInterval(ticker);mute();inputs(false);fit();
 if(ws){send(forget?'disconnect':'pause');ws.close();ws=null;}
 paired=false;activeKey=null;canvas.width=canvas.height=0;$('waiting').hidden=false;$('fps').textContent='';
 $('pair').hidden=false;$('remote').hidden=$('sound').hidden=$('disconnect').hidden=true;
 $('subtitle').textContent='Private connection / v13';$('join').disabled=false;
 $('pairMsg').textContent=reason;$('join').textContent=cache()?'Reconnect':'Connect';
 $('pairMsg').dataset.notice='1';
 $('auth').hidden=secured;$('unlock').hidden=!secured;
 if(windowsLocked)showWindowsRecovery(recoveryAddress);
 if(!document.hidden)checkAccess();
}
$('disconnect').onclick=()=>end('Phone disconnected. Skydive may still be listening on the PC. '+(secured?'Use your passkey to return.':'Scan the new code to reconnect.'),true);
function background(){
 clearAccess();
 if(ws)end(secured?'Remote locked. Unlock to return with the phone mic off.':$('remember').checked?'Session paused. Tap Reconnect when ready.':'Session paused. Reconnect within three minutes or use a fresh code.');
}
document.addEventListener('visibilitychange',()=>document.hidden?background():checkAccess());
window.addEventListener('pagehide',background);
window.addEventListener('pageshow',e=>{if(e.persisted)checkAccess();});
window.addEventListener('online',checkAccess);
function frame(blob,s){
 const url=URL.createObjectURL(blob),image=new Image();
 image.onload=()=>{
  URL.revokeObjectURL(url);if(s!==ws||!paired)return;
  if(canvas.width!==image.width||canvas.height!==image.height){
   canvas.width=image.width;canvas.height=image.height;stage.style.aspectRatio=image.width+'/'+image.height;resizeView();
  }
  ctx.drawImage(image,0,0);$('waiting').hidden=true;send('ack');frames++;
  let t=performance.now();
  if(t-frameTime>=1500){$('fps').textContent=(frames*1000/(t-frameTime)).toFixed(1)+' fps';frameTime=t;frames=0;}
 };
 image.onerror=()=>{URL.revokeObjectURL(url);if(s===ws)send('ack');};image.src=url;
}
function connect(key,auth=null){
 if((!key&&!auth)||ws||document.hidden)return;
 clearAccess();delete $('pairMsg').dataset.notice;
 $('join').disabled=true;$('pairMsg').textContent='Checking your connection…';
 const s=ws=new WebSocket((location.protocol==='https:'?'wss://':'ws://')+location.host+'/live');
 s.binaryType='arraybuffer';
 lastPong=Date.now();
 s.onopen=()=>{if(ws===s)s.send(JSON.stringify(auth||{credential:key}));};
 s.onclose=()=>{if(ws===s)end('Connection closed. Check Tailscale and the PC panel, then reconnect.');};
 ticker=setInterval(()=>{if(Date.now()-lastPong>11500)end('PC stopped responding. Check the connection.');else send('ping');},2400);
 s.onmessage=e=>{
  if(ws!==s)return;
  if(typeof e.data!=='string'){
   if(!paired||document.hidden)return;
   if(e.data.byteLength>=4&&new DataView(e.data).getUint32(0)===0x534e4431)speaker.receive(e.data);
   else frame(new Blob([e.data],{type:'image/jpeg'}),s);
   return;
  }
  const d=JSON.parse(e.data);
  switch(d.event){
   case 'denied':hideWindowsRecovery();end(d.message,!d.busy);break;
   case 'locked':windowsLocked=true;end(d.message,true);break;
   case 'paired':
    if(document.hidden){background();break;}
    hideWindowsRecovery();gestureVersion=$('gestureModes')?(d.gestures||0):0;gestureMode='scroll';activeKey=d.resume;cache(d.resume);$('pin').value='';paired=true;frameTime=performance.now();frames=0;
    $('trustBox').hidden=typeof d.remember!=='number';remember(d.remember||0);
    trustUI(!!d.secured,d.enroll);
    $('pair').hidden=true;$('remote').hidden=$('sound').hidden=$('disconnect').hidden=false;
    $('feedback').before($('stopStatus'));
    $('subtitle').textContent='Tailscale / v'+(d.version===13?'13':gestureVersion>=12?'12':'11');inputs(false);setMode(false);
    replies.begin();layout(sideways.matches);devices(d);send('quality',{value:$('quality').value});send('ping');break;
   case 'reply':case 'replyText':case 'readerError':replies.receive(d);break;
   case 'speakerState':speaker.confirm(d);break;
   case 'pong':lastPong=Date.now();break;
   case 'remember':remember(d.seconds);break;
   case 'enrolled':
    trustUI(true);mute(false);inputs(false);hint('Passkey saved. Unlock with it after switching apps.');break;
   case 'enrollError':$('keyMessage').textContent=d.message;break;
   case 'devices':devices(d);break;
   case 'control':
    if(pendingStop)break;
    if(replies.reading()){if(d.enabled)send('control',{enabled:false});break;}
    inputs(d.enabled);hint(enabled?(gestureVersion>=12?'Control on. Tap to click; choose Scroll, Drag or Pan.':'Control on. Tap to click. Pinch to zoom and drag to pan.'):'View only. Pinch to zoom.');break;
   case 'opened':{
    const v=d.view;
    if(v&&[v.cx,v.mic,v.y].every(n=>Number.isFinite(n)&&n>=0&&n<=1)){
     anchors.mic.x=v.mic;anchors.bar.x=v.cx;anchors.mic.y=anchors.bar.y=v.y;
    }
    if(awaitingOpen)focusToolbar('mic');
    break;
   }
   case 'stopped':
    if(!pendingStop||d.attemptId!==pendingStop.attemptId)break;
    finishStop(d.confirmed===true,d.message||(d.confirmed===true?'The PC reports Skydive is idle.':'Check Skydive on the PC. It may still be listening.'));
    break;
   case 'mute':
    if(d.attemptId!=null&&d.attemptId!==gen)break;
    mute(false);hint(d.message,true);break;
   case 'sending':{
    if(!micOn||routing||document.hidden||(d.attemptId!=null&&d.attemptId!==gen))break;
    if(startingSkydive&&d.skydive!=='started'&&d.skydive!=='active'){
     mute();hint('The PC did not confirm Skydive. Turn off Auto-start Skydive to use Stream Deck.',true);break;
    }
    if(startingSkydive&&focusView==='mic')focusToolbar('bar',false);
    startingSkydive=false;routing=true;label();$('delivery').textContent='Checking delivery…';
    const status=d.skydive==='active'?'Skydive session already open. ':d.skydive==='started'?'Skydive started. ':'';
    hint(status+'Look for Listening on the PC before speaking.');break;
   }
   case 'flow':if(micOn&&routing&&d.samples>0){flowing=true;$('delivery').textContent='PC received '+(d.samples/24000).toFixed(1)+' s'+(d.dropped?' · gaps':'');}break;
   case 'error':if(d.openFailed)awaitingOpen=false;hint(d.message,true);break;
  }
 };
}
$('auth').onsubmit=e=>{e.preventDefault();const k=$('pin').value.replace(/\s/g,'');if(k&&!/^\d{8}$/.test(k)){$('pairMsg').textContent='Enter all eight digits.';return;}connect(k||cache());};
function initialAccess(){
 if(document.hidden)return;
 if(pin){connect(pin);pin='';}
 else{if(cache())$('join').textContent='Reconnect';checkAccess();}
}
if(document.hidden)document.addEventListener('visibilitychange',initialAccess,{once:true});else initialAccess();
