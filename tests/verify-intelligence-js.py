#!/usr/bin/env python3
"""Model controls: consent, drafts, truthful counts and stale response protection."""
import sys
sys.dont_write_bytecode=True
from pathlib import Path
from js_runner import run_node
script=r'''
const vm=require('vm'),assert=require('assert'),fs=require('fs'),source=JSON.parse(fs.readFileSync(0,'utf8'));
function node(tag,text=''){return {tag,textContent:text,children:[],value:'',setAttribute(){},append(...v){this.children.push(...v)},insertBefore(v){this.children.push(v)},replaceChildren(...v){this.children=v}}}
const ctx={setFeedback(el,text,kind){el.setAttribute("data-feedback",kind);el.textContent=text},node,detailRows(root,rows){root.replaceChildren(...rows.map(([label,value])=>node('div',label+' '+value)))},detailSection:()=>({section:node('section'),content:node('div')}),spinner:()=>node('spinner'),appViews:{},appOperation:()=>null,window:{viewStatus:{apps:{immich:{running:true}}}},document:{hidden:false},setInterval(){},confirm:()=>false,request:async()=>{throw Error('unexpected mutation')}};
vm.createContext(ctx);vm.runInContext(source,ctx);const run=s=>vm.runInContext(s,ctx);
(async()=>{
run("attachIntelligence(node('body'),{id:'git'});attachIntelligence(node('body'),{id:'immich',intelligence:{}});const view=intelligenceViews.get('immich')");assert.equal(run('intelligenceViews.size'),1);assert(run('view.apply.disabled'));
run("view.data={state:'ready',current_model:'old',models:['old','new'].map(id=>({id,name:id,dimensions:512,languages:'Chinese',description:'fixture',memory_mib:1024,chinese_recall:65})),search:{total:4153,done:4152,remaining:1,state:'incomplete'},detection:{total:4153,done:4152,remaining:1,state:'incomplete'},recognition:{state:'idle',pending:0}};drawIntelligence(view)");assert(run('view.apply.disabled'));
run("view.select.value='new';drawIntelligence(view)");assert(!run('view.apply.disabled'));await run('switchIntelligence(view)');assert.equal(run('view.select.value'),'new');
run("view.data.operation={state:'validating',model:'new'};drawIntelligence(view)");assert(run('view.apply.disabled&&view.select.disabled'));
run("view.data.operation={state:'interrupted',committing:true,model:'new'};view.data.current_model='new';drawIntelligence(view)");assert(!run('view.apply.disabled'));
run("view.data.search.state='running';drawIntelligence(view)");assert(run('view.apply.disabled'));
run("view.data.search.state='incomplete';view.data.operation={};drawIntelligence(view)");assert.equal(run('view.select.value'),'new');
run("let resolveOld;request=async()=>new Promise(r=>resolveOld=r)");const pending=run('view.load()');run("view.generation++;view.data.operation={state:'validating',id:'new'};resolveOld({intelligence:{operation:{id:'old'}}})");await pending;assert.equal(run('view.data.operation.id'),'new');
run("request=async()=>{throw Error('offline')}");await run('view.load()');assert.equal(run('view.error'),'offline');assert(run("view.progress.children[0].textContent.includes('不能确认')"));
run("view.error='';view.data.operation={};view.data.face_model='buffalo_l';view.data.face_models=['buffalo_l','antelopev2'].map(id=>({id,name:id,description:'fixture',dimensions:512,detector:'SCRFD',recognizer:'ResNet'}));drawIntelligence(view);view.face.select.value='antelopev2';drawIntelligence(view)");assert(!run('view.face.apply.disabled'));
run("const sent=[];confirm=message=>{if(!message.includes('命名可能丢失'))throw Error('Missing reset warning');return true};request=async(p,d)=>{sent.push(d);return {intelligence:{operation:{kind:'face',model:'antelopev2',state:'validating'}}}};");await run("switchIntelligence(view,'face')");assert(run("sent.some(d=>d.kind==='face'&&d.reset_faces_confirmed===true)"));assert(run('view.select.disabled&&view.face.select.disabled'));
console.log('PASS: model controls, confirmation, drafts, interruption, unknown progress and stale replies');
})().catch(e=>{console.error(e);process.exit(1)});
'''
print(run_node(script,(Path(__file__).resolve().parents[1]/'web/intelligence.js').read_text()).strip())
