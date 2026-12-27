#!/usr/bin/env python3
"""Deferred file-page requests and errors, with no production mutation."""
import sys
sys.dont_write_bytecode=True
from pathlib import Path
from js_runner import run_node
root=Path(__file__).resolve().parents[1]
script=r'''
const vm=require('vm'),assert=require('assert/strict'),fs=require('fs'),p=JSON.parse(fs.readFileSync(0,'utf8'));
(async()=>{
const elements={},calls=[],timers=[];
function element(){return {checked:false,disabled:false,hidden:false,textContent:'',attrs:{},dataset:{},removeAttribute(k){delete this.attrs[k]},setAttribute(k,v){this.attrs[k]=v}}}
const ctx={document:{querySelector:s=>elements[s]??=element()},location:{hostname:'::1'},navigator:{clipboard:{writeText:async()=>{}}},window:{addEventListener(){}},setTimeout:f=>(timers.push(f),timers.length),clearTimeout(){},request:(path,body)=>new Promise((resolve,reject)=>calls.push({path,body,resolve,reject}))};
vm.createContext(ctx);vm.runInContext(p.script,ctx);
const flush=async()=>{for(let i=0;i<8;i++)await Promise.resolve()},state=(ready=false,running=ready)=>({capabilities:{smb:{ready,running,state:ready?'ready':running?'unavailable':'stopped',port:1445,share:'nas'}},storage_blocked:false});
calls.shift().resolve(state());await flush();const toggle=elements['#smb-toggle'];assert(!toggle.checked);assert(!toggle.disabled);assert.equal(elements['#smb-url'].textContent,'');assert(elements['#smb-address'].hidden);assert(elements['#smb-copy'].disabled);
// An old GET must not undo a new action's state.
timers.shift()();const old=calls.shift();toggle.checked=true;const action=toggle.onchange();const post=calls.shift();assert.equal(post.body.action,'builtin-power');assert.equal(post.body.capability,'smb');assert.equal(post.body.enabled,true);assert(!toggle.checked);assert(toggle.disabled);assert.equal(elements['#smb-state'].textContent,'启动中');
old.resolve(state(true));await flush();assert(!toggle.checked);post.resolve({ok:true});await flush();calls.shift().resolve(state(true));await action;assert(toggle.checked);assert(!toggle.disabled);assert(elements['#smb-loading'].hidden);assert(!elements['#smb-address'].hidden);assert.equal(elements['#smb-url'].textContent,'smb://[::1]:1445/nas');
// Failure preserves feedback and refreshes actual state.
toggle.checked=false;const failed=toggle.onchange();calls.shift().reject(Error('fixture failure'));await flush();calls.shift().resolve(state(true));await failed;assert(toggle.checked);assert.equal(elements['#smb-error'].textContent,'fixture failure');assert(!toggle.disabled);
// Unhealthy running service remains stoppable; never masquerades as healthy.
timers.shift()();calls.shift().resolve(state(false,true));await flush();assert(!toggle.checked);toggle.checked=true;const stop=toggle.onchange();const req=calls.shift();assert.equal(req.body.enabled,false);req.resolve({});await flush();calls.shift().resolve(state());await stop;
timers.shift()();let external=state(true);external.capabilities.smb.host='smb.example.test';external.capabilities.smb.port=445;calls.shift().resolve(external);await flush();assert.equal(elements['#smb-url'].textContent,'smb://smb.example.test/nas');assert(!elements['#smb-address'].hidden);
timers.shift()();calls.shift().resolve(state());await flush();assert(elements['#smb-address'].hidden);assert.equal(elements['#smb-url'].textContent,'');
console.log('PASS: file access state, deferred responses, failures and unhealthy stop');
})().catch(e=>{console.error(e);process.exit(1)});
'''
print(run_node(script,{'script':(root/'web/file-access.js').read_text()}))
