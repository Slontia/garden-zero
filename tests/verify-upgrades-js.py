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
const ctx={node,detailSection(){return {section:node('section'),content:node('div')}},spinner:()=>node('spinner'),appViews:{},setInterval(){},confirm:()=>true,request:async(path,data)=>{requests.push(data);return {upgrade:{id:'one',state:'checking',phase:'准备'}}}};
vm.createContext(ctx);vm.runInContext(source,ctx);
const run=s=>vm.runInContext(s,ctx);
(async()=>{
run("attachUpgrade(node('body'),{id:'git'});attachUpgrade(node('body'),{id:'joplin',upgrade:{release_url:'https://example.invalid'}})");
assert(run("upgradeViews.get('git').check.disabled"));
run("const view=upgradeViews.get('joplin');view.input.value='3.7.4';setUpgrade(view,{id:'one',state:'ready',plan:{target:'3.7.4',current:['3.7.3']}})");
assert(run('view.apply.disabled'));run('view.checkbox.checked=true;drawUpgrade(view)');assert(!run('view.apply.disabled'));
run("setUpgrade(view,{id:'one',state:'applying',phase:'等待就绪'})");assert(run('view.check.disabled'));assert(run('view.input.disabled'));assert.equal(run('view.input.value'),'3.7.4');
run("setUpgrade(view,{id:'one',state:'failed',committing:true,error:'检查恢复'})");assert(run('view.check.disabled'));
run("setUpgrade(view,{id:'two',state:'ready'})");assert(!run('view.checkbox.checked'));
// Late status replies must not overwrite a newly submitted task.
run("view.row={};let resolveOld;request=async()=>new Promise(r=>resolveOld=r)");const pending=run('view.load()');
run("view.generation++;view.row={id:'new',state:'checking'};resolveOld({upgrade:{id:'old',state:'ready'}})");await pending;
assert.equal(run('view.row.id'),'new');
console.log('PASS: backup consent, disabled unsupported app, refresh state, draft and stale reply protection');
})().catch(e=>{console.error(e);process.exit(1)});
'''
print(run_node(script,(Path(__file__).resolve().parents[1]/'web/upgrades.js').read_text()).strip())
