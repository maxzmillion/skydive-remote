'use strict';
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const src=fs.readFileSync('app.js','utf8');
const els={};const $=id=>els[id]??=( {hidden:false,disabled:false,value:'',textContent:'',dataset:{}} );
let answer, copied='',timer=0;
const ctx=vm.createContext({$,console,document:{hidden:false},navigator:{clipboard:{writeText:async s=>{copied=s}}},AbortController,
 fetch:async()=>({ok:true,json:async()=>answer}),setTimeout:(_,ms)=>{timer=ms;return 1},clearTimeout(){},cache:()=>'',});
const block=src.slice(src.indexOf('function clearAccess()'),src.indexOf("$('retryAccess').onclick"));
vm.runInContext("let ws,authenticating=false,secured=true,requestOptions=null,fetchId=0,accessTimer=0,retrySeconds=2,windowsLocked=false,recoveryAddress=null;const canUseKey=true;"+block,ctx);
(async()=>{
 answer={secured:true,recoveryEligible:true,desktopAvailable:false,recoveryAddress:null};await vm.runInContext('checkAccess()',ctx);
 assert.equal($('pairTitle').textContent,'Unlock Windows on your PC');assert($('unlock').hidden);assert(!$('windowsRecovery').hidden);assert($('recoveryReady').hidden);assert.equal(timer,5000);
 answer.recoveryAddress='100.65.0.1:21118';await vm.runInContext('checkAccess()',ctx);
 assert(!$('recoveryReady').hidden);assert.equal($('recoveryAddress').value,answer.recoveryAddress);await $('copyRecovery').onclick();assert.equal(copied,answer.recoveryAddress);
 answer.recoveryAddress='https://untrusted.test';await vm.runInContext('checkAccess()',ctx);assert($('recoveryReady').hidden);
 answer={secured:true,recoveryEligible:true,desktopAvailable:true,options:{challenge:'test'}};await vm.runInContext('checkAccess()',ctx);
 assert($('windowsRecovery').hidden);assert(!$('unlock').hidden);assert(!$('unlock').disabled);assert.match($('pairMsg').textContent,/Windows is available/);assert.equal($('recoveryAddress').value,'');
 console.log('PASS: locked screen stays distinct, setup gated, copy safe address, invalid address rejected, unlock returns to Face ID');
})().catch(e=>{console.error(e);process.exitCode=1});
