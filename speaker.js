'use strict';

// Receive-only Web Audio. Start from a real tap, never from a reconnect.
function createSpeaker(button,send,hint){
 let session=null,serial=0,duck=false;
 function render(){
  const on=!!session?.live,busy=!!session&&!on;
  button.setAttribute('aria-pressed',String(on));
  button.setAttribute('aria-busy',String(busy));
  button.title=busy?'Cancel PC sound':on?'Mute PC sound':'Listen to PC sound';
  button.querySelector('span').textContent=busy?'Wait…':'Sound';
  button.querySelector('use').setAttribute('href',on?'#loud':'#quiet');
 }
 function close(tell=true){
  const s=session;
  if(!s)return;
  session=null;
  clearTimeout(s.timer);clearTimeout(s.interrupted);
  s.ctx.onstatechange=null;
  s.gain.disconnect();
  s.ctx.close().catch(()=>{});
  if(tell&&s.requested)send('speaker',{enabled:false,streamId:s.id});
  render();
 }
 function fail(s){
  if(s!==session)return;
  close();
  hint('PC sound stopped. Check the PC speaker output, then tap Sound again.',true);
 }
 async function toggle(){
  if(session){close();hint('PC sound off.');return;}
  if(document.hidden)return;
  let s;
  try{
   const Context=window.AudioContext||window.webkitAudioContext;
   const ctx=new Context();
   s=session={id:++serial,ctx,gain:ctx.createGain(),next:0,live:false};
   s.gain.gain.value=duck?.25:1;
   s.gain.connect(ctx.destination);
   render();
   s.timer=setTimeout(()=>fail(s),8000);
   ctx.onstatechange=()=>{
    if(s!==session)return;
    clearTimeout(s.interrupted);
    if(ctx.state!=='running')s.interrupted=setTimeout(()=>fail(s),1500);
   };
   await ctx.resume();
   if(s!==session)return;
   if(document.hidden){close();return;}
   s.requested=true;
   send('speaker',{enabled:true,streamId:s.id});
  }catch{
   if(s)fail(s);
   else hint('Open the remote in Safari to play PC sound.',true);
  }
 }
 function confirm(d){
  const s=session;
  if(!s||d.streamId!==s.id)return;
  if(!d.enabled){fail(s);return;}
  clearTimeout(s.timer);
  s.live=true;render();
  hint('PC sound on. Use the iPhone volume buttons. Headphones help prevent echo.');
 }
 function receive(data){
  const s=session;
  if(!s?.live||document.hidden||s.ctx.state!=='running')return;
  const view=new DataView(data);
  if(view.byteLength<=12||view.byteLength%2||view.getUint32(4,true)!==s.id)return;
  const rate=view.getUint32(8,true),count=(data.byteLength-12)/2;
  if(rate<8000||rate>192000||count>rate/4)return;
  try{
   const ctx=s.ctx,now=ctx.currentTime;
   if(s.next-now>.22)return;  // Do not queue a long replay after congestion.
   const buffer=ctx.createBuffer(1,count,rate),out=buffer.getChannelData(0);
   for(let i=0;i<count;i++)out[i]=view.getInt16(12+2*i,true)/32768;
   const source=ctx.createBufferSource();
   source.buffer=buffer;source.connect(s.gain);
   if(s.next<now+.005)s.next=now+.085;
   source.start(s.next);s.next+=buffer.duration;
  }catch{fail(s);}
 }
 function speaking(active){
  duck=active;
  if(session)session.gain.gain.setTargetAtTime(active?.25:1,session.ctx.currentTime,.025);
 }
 return {toggle,close,confirm,receive,speaking};
}
