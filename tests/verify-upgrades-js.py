#!/usr/bin/env python3
"""Upgrade controls, refresh persistence and consent, in an isolated JS runtime."""
import sys
sys.dont_write_bytecode=True
from pathlib import Path
from js_runner import run_node
script=r'''
const vm=require('vm'),assert=require('assert'),fs=require('fs'),source=JSON.parse(fs.readFileSync(0,'utf8'));
const requests=[],elements=[];
function node(tag,text=''){const n={tag,textContent:text,children:[],disabled:false,hidden:false,checked:false,value:'',setAttribute(){},append(...v){this.children.push(...v)},replaceChildren(...v){this.children=v},querySelector(){return node('h4')}};elements.push(n);return n}
const ctx={setFeedback(el,text,kind){el.setAttribute("data-feedback",kind);el.textContent=text},node,detailSection(){return {section:node('section'),content:node('div')}},spinner:()=>node('spinner'),appViews:{},setInterval(){},confirm:()=>true,request:async(path,data)=>{requests.push(data);return {upgrade:{id:'one',state:'checking',phase:'准备'}}}};
vm.createContext(ctx);vm.runInContext(source,ctx);
const run=s=>vm.runInContext(s,ctx);
(async()=>{
run("attachUpgrade(node('body'),{id:'git'});attachUpgrade(node('body'),{id:'joplin',upgrade:{release_url:'https://example.invalid'}})");
assert(run("!upgradeViews.has('git')"));
run("const view=upgradeViews.get('joplin');setUpgrade(view,{id:'one',state:'ready',plan:{target:'3.7.4',current:['3.7.3']}})");
assert(!run('view.apply.disabled'));assert(!run("'checkbox' in view"));
run("setUpgrade(view,{id:'one',state:'applying',phase:'等待就绪'})");assert(run('view.check.disabled'));
run("setUpgrade(view,{id:'one',state:'failed',committing:true,error:'检查恢复'})");assert(run('view.check.disabled'));
run("setUpgrade(view,{id:'two',state:'ready'})");assert(!run('view.apply.disabled'));
run("setUpgrade(view,{id:'latest',state:'current',latest:'3.7.4'})");assert(run('view.apply.hidden'));assert.equal(run('view.plan.textContent'),'最新版本 3.7.4');assert.equal(run('view.status.textContent'),'已是最新版本');
run("setUpgrade(view,{id:'blocked',state:'failed',latest:'4.0.0',error:'跨主版本升级需要单独迁移评估'})");assert(run('view.apply.hidden'));assert.equal(run('view.plan.textContent'),'最新版本 4.0.0');assert(run("view.status.textContent.includes('跨主版本')"));
assert.equal(run('view.link.textContent'),'发布日志');assert.equal(run('view.apply.textContent'),'升级');
// Only an explicit click on the warning can accept the bound risk token.
run("setUpgrade(view,{id:'risk',state:'awaiting_backup_confirmation',backup:{reason:'Cloud incomplete'},backup_confirmation:'nonce'});confirm=()=>false");
assert.equal(run('view.apply.textContent'),'仍然升级');run('view.apply.onclick()');assert.equal(requests.length,0);
run('confirm=()=>true;view.apply.onclick()');await new Promise(r=>setImmediate(r));
assert.equal(requests[0].backup_confirmation,'nonce');assert.equal(requests[0].plan_id,'risk');assert(!('backup_confirmed' in requests[0]));
// Late status replies must not overwrite a newly submitted task.
run("view.row={};let resolveOld;request=async()=>new Promise(r=>resolveOld=r)");const pending=run('view.load()');
run("view.generation++;view.row={id:'new',state:'checking'};resolveOld({upgrade:{id:'old',state:'ready'}})");await pending;
assert.equal(run('view.row.id'),'new');
console.log('PASS: conditional backup risk confirmation, omitted unsupported capability, latest version, blocked upgrade and stale reply protection');
})().catch(e=>{console.error(e);process.exit(1)});
'''
print(run_node(script,(Path(__file__).resolve().parents[1]/'web/upgrades.js').read_text()).strip())
