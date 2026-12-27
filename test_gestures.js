'use strict';
// Execute the actual app.js gesture handlers in an isolated mocked DOM.
// No physical mouse, browser, audio, network or live session is touched.
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const app=fs.readFileSync('app.js','utf8'),calls=[];
const rect={left:0,top:0,width:800,height:450};
const el={gestureModes:{},waiting:{hidden:true},ring:{style:{}}};
const stage={getBoundingClientRect:()=>rect,setPointerCapture(){}},canvas={width:800,getBoundingClientRect:()=>rect};
let now=0;
const ctx=vm.createContext({stage,canvas,points:new Map(),$:id=>el[id],gestureButtons:[],performance:{now:()=>now},
 send:(action,data)=>calls.push({action,...data}),hint(){},transform(){},setDrawer(){},setTimeout:()=>1,clearTimeout(){},setInterval:()=>1,clearInterval(){},
 window:{addEventListener(){}},Math});
const reset=app.slice(app.indexOf('function resetGesture()'),app.indexOf('function quality('));
const gestures=app.slice(app.indexOf('function xy('),app.indexOf("$('touch').onclick"));
vm.runInContext("let scale=1,dx=0,dy=0,tap=null,prev=null,timeout=0,gesture=null,gestureMode='scroll',gestureVersion=12,dragTimer=0,enabled=true,wide=true,focusView=null,fillMode=false;"+reset+gestures,ctx);
const state=expr=>vm.runInContext(expr,ctx);
function event(kind,x,y,id=1,delay=0){now+=delay;stage['onpointer'+kind]({button:0,pointerId:id,clientX:x,clientY:y,preventDefault(){}});}
function clear(){calls.length=0;state('resetGesture()');calls.length=0;}
function swipe(x,y,dx,dy){event('down',x,y);for(let i=1;i<=12;i++)event('move',x+dx*i/12,y+dy*i/12,1,85);event('up',x+dx,y+dy);}
function only(action){assert(calls.length>0);assert(calls.every(c=>c.action===action));}
event('down',300,200);event('up',300,200,1,120);only('tap');clear();
event('down',300,200);event('up',302,201,1,650);only('rightClick');clear();
swipe(300,200,0,60);only('scroll');assert(calls.every(c=>c.axis==='vertical'&&c.steps>0));assert.equal(calls.reduce((s,c)=>s+c.steps,0),5);clear();
swipe(300,200,60,0);only('scroll');assert(calls.every(c=>c.axis==='horizontal'&&c.steps<0));clear();
state('scale=3');swipe(300,200,0,-60);only('scroll');assert(calls.every(c=>c.steps<0));clear();
state("setGestureMode('drag')");event('down',300,200);event('move',320,200,1,50);event('move',340,220,1,100);event('up',360,230);
assert.equal(calls[0].action,'dragStart');assert.equal(calls.at(-1).action,'dragEnd');assert(calls.some(c=>c.action==='dragMove'));assert.equal(calls.at(-1).x,360/800);clear();
event('down',300,200);event('move',320,220);event('cancel',320,220);assert.equal(calls.at(-1).action,'dragEnd');clear();
event('down',300,200);event('move',320,220);event('down',400,220,2);assert.equal(calls.at(-1).action,'dragEnd');event('move',500,220,2,100);assert(state('scale>3'));event('up',500,220,2);event('up',320,220);assert(!calls.some(c=>c.action==='tap'));clear();
state("scale=2;setGestureMode('pan')");swipe(300,200,0,-60);assert.equal(calls.length,0);assert(state('dy<0'));clear();
state("enabled=false;setGestureMode('scroll')");swipe(300,200,0,60);assert.equal(calls.length,0);clear();
state("enabled=true;scale=2;gestureVersion=0");swipe(300,200,0,-60);assert.equal(calls.length,0);clear();
console.log('PASS: click, long press, slow vertical/horizontal scrolling, zoomed scrolling, drag mapping, cancellation, pinch, Pan, view-only and old-host fallback');
