'use strict';
// Session only. Recognition is done on the PC. No reply content goes to storage.
function createReplyPanel(send,canFollow,onView){
 const el=id=>document.getElementById(id),follow=el('followReplies'),pane=el('replyPanel');
 const img=el('readImage'),label=el('readText'),empty=el('readEmpty');
 let active=false,subscribed=false,history=[],selected=-1,original=false;
 let font=21,zoom=1,failed=false,preview='';
 let retries=0,retryTimer=0;
 function sync(){
  const need=active&&(follow.checked||!pane.hidden);
  if(!need){clearTimeout(retryTimer);retries=0;}
  if(need!==subscribed){
   subscribed=need;failed=false;
   if(need)history.forEach(x=>{x.id=null;});
   if(active)send('reader',{enabled:need});
  }
 }
 function sizes(){
  label.style.fontSize=font+'px';
  img.style.width=(100*zoom)+'%';
  const showingText=!label.hidden;
  el('smaller').disabled=selected<0||(showingText?font<=16:zoom<=1);
  el('larger').disabled=selected<0||(showingText?font>=35:zoom>=3);
 }
 function counts(){
  const n=history.length;
  el('replyCount').hidden=!n;
  el('replyCount').textContent=n||'';
  el('readIndex').textContent=n?(selected+1)+' / '+n:'0 / 0';
  el('older').disabled=selected<=0;
  el('newer').disabled=selected<0||selected>=n-1;
 }
 function render(){
  counts();
  const item=history[selected];
  const text=!!item?.text&&!original;
  el('readout').scrollTop=el('readout').scrollLeft=0;
  empty.hidden=!!item;
  empty.textContent=failed?'Reader paused. Tap Replies to retry.':'Waiting for a Skydive reply';
  label.hidden=!text;
  label.textContent=text?item.text:'';
  img.hidden=!item||text;
  if(preview){URL.revokeObjectURL(preview);preview='';}
  img.removeAttribute('src');
  if(!img.hidden){
   const bytes=Uint8Array.from(atob(item.png),c=>c.charCodeAt(0));
   preview=URL.createObjectURL(new Blob([bytes],{type:'image/png'}));
   img.src=preview;
  }
  el('changeSource').disabled=!item?.text;
  el('changeSource').textContent=text?'Original':'Text';
  el('readSource').textContent=failed?'Reader paused':!item?'':text?'Recognized text':item.text===null?'Reading on PC…':'Original image';
  sizes();
 }
 function view(read){
  const changed=read===pane.hidden;
  el('deskPanel').hidden=read;pane.hidden=!read;
  el('desktopTab').setAttribute('aria-pressed',String(!read));
  el('replyTab').setAttribute('aria-pressed',String(read));
  if(changed&&active)onView(read);
  sync();
  if(read)render();
 }
 function clear(){
  active=false;subscribed=false;failed=false;
  history=[];selected=-1;original=false;zoom=1;
  view(false);render();
 }
 function choose(index){
  if(index<0||index>=history.length)return;
  selected=index;original=false;zoom=1;render();
 }
 function receive(d){
  if(!active||!subscribed||document.hidden)return;
  if(d.event==='readerError'){
   subscribed=false;failed=true;render();
   clearTimeout(retryTimer);
   if(retries<3)retryTimer=setTimeout(()=>{
    if(active&&failed&&!document.hidden){sync();if(!pane.hidden)render();}
   },1000*2**retries++);
   return;
  }
  if(!Number.isSafeInteger(d.id))return;
  if(d.event==='replyText'){
   const item=history.find(x=>x.id===d.id);
   if(item&&typeof d.text==='string'){
    item.text=d.text.trim();
    if(item===history[selected]&&!pane.hidden)render();
   }
   return;
  }
  if(d.event!=='reply'||typeof d.png!=='string'||d.png.length>260000||!d.png.startsWith('iVBORw0KGgo'))return;
  retries=0;
  // Reopening a manual subscription can resend a bubble still visible on the PC.
  const match=history.find(x=>x.png===d.png);
  if(match){match.id=d.id;return;}
  const browsing=!pane.hidden&&selected>=0&&selected<history.length-1;
  history.push({id:d.id,png:d.png,text:null});
  if(history.length>12){history.shift();selected=Math.max(0,selected-1);}
  if(browsing){counts();return;}
  selected=history.length-1;original=false;zoom=1;
  counts();
  if(!pane.hidden)render();
  else if(follow.checked&&canFollow())view(true);
 }
 el('desktopTab').onclick=()=>view(false);
 el('replyTab').onclick=()=>view(true);
 follow.onchange=sync;
 el('older').onclick=()=>choose(selected-1);
 el('newer').onclick=()=>choose(selected+1);
 el('changeSource').onclick=()=>{original=!original;render();};
 function resize(step){
  if(!label.hidden)font=Math.min(35,Math.max(16,font+step*2));
  else zoom=Math.min(3,Math.max(1,zoom+step*.5));
  sizes();
 }
 el('smaller').onclick=()=>resize(-1);
 el('larger').onclick=()=>resize(1);
 return {begin(){clear();active=true;sync();},clear,receive,desktop:()=>view(false),reading:()=>!pane.hidden};
}
