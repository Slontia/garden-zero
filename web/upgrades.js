// One backend workflow for CLI and browser. Version inputs stay local until submitted.
const upgradeViews=new Map();
function attachUpgrade(body,app){
 const block=detailSection('版本升级',true),controls=node('div','','detail-actions upgrade-controls'),input=node('input'),check=node('button','准备升级','secondary'),apply=node('button','确认升级'),status=node('p','','detail-note'),plan=node('p','','detail-note'),ack=node('label','','upgrade-ack'),checkbox=node('input'),link=node('a','查看发布说明');
 input.type='text';input.placeholder='目标版本，留空检查最新稳定版';input.setAttribute('aria-label','目标版本');input.maxLength=32;checkbox.type='checkbox';ack.append(checkbox,node('span','我已阅读发布说明，并保存可恢复的升级前备份'));link.target='_blank';link.rel='noopener noreferrer';
 check.type=apply.type='button';check.title='查询版本并下载、锁定目标镜像，不切换应用';controls.append(input,check,apply);block.content.append(controls,plan,link,ack,status);body.append(block.section);
 const view={app:app.id,block,input,check,apply,status,plan,ack,checkbox,link,row:{},busy:false,loading:false,generation:0};upgradeViews.set(app.id,view);
 if(!app.upgrade){input.hidden=apply.hidden=ack.hidden=link.hidden=true;check.disabled=true;status.textContent='此应用由庭院部署统一维护，暂不支持独立升级。';return}
 link.href=app.upgrade.release_url;check.onclick=()=>upgradeAction(view,'check',{version:input.value.trim()});checkbox.onchange=()=>drawUpgrade(view);
 apply.onclick=()=>{if(confirm('将短暂中断此应用。升级可能迁移数据库，失败后不能直接切回旧镜像。确认继续？'))upgradeAction(view,'apply',{plan_id:view.row.id,confirmed:true,backup_confirmed:checkbox.checked})};
 view.load=async()=>{if(view.loading||view.busy)return;view.loading=true;const generation=view.generation;try{const data=await request('/api/action',{action:'app-upgrade',app:app.id,operation:'status'});if(generation===view.generation)setUpgrade(view,data.upgrade)}catch(error){if(generation===view.generation)status.textContent=error.message}finally{view.loading=false}};
 drawUpgrade(view);
}
function setUpgrade(view,row){if(view.row.id!==row.id){view.checkbox.checked=false}view.row=row;drawUpgrade(view)}
function drawUpgrade(view){
 const row=view.row,active=view.busy||['checking','applying'].includes(row.state),blocked=!!row.committing;
 view.input.disabled=view.check.disabled=active||blocked;view.apply.disabled=active||blocked||row.state!=='ready'||!view.checkbox.checked;view.checkbox.disabled=active||blocked;view.ack.hidden=row.state!=='ready';view.apply.hidden=row.state!=='ready';
 view.plan.textContent=row.plan?'当前 '+row.plan.current.join(' / ')+' → '+row.plan.target:'';
 view.status.replaceChildren();if(active)view.status.append(spinner());view.status.append(node('span',row.error||row.phase||'先准备目标镜像，再确认升级。升级前备份需要自行完成。'));view.status.setAttribute('role','status');
}
async function upgradeAction(view,operation,data){
 if(view.busy)return;view.busy=true;view.generation++;drawUpgrade(view);
 try{const result=await request('/api/action',{action:'app-upgrade',app:view.app,operation,...data});setUpgrade(view,result.upgrade)}catch(error){view.row={...view.row,error:error.message}}finally{view.busy=false;drawUpgrade(view)}
}
function updateUpgrade(app){const view=upgradeViews.get(app.id);if(!view?.load)return;const card=appViews[app.id]?.card;if(card&&!view.bound){view.bound=true;card.addEventListener('toggle',()=>{if(card.open)view.load()})}if(card?.open)view.load()}
setInterval(()=>{for(const view of upgradeViews.values())if(view.load&&(['checking','applying'].includes(view.row.state)||appViews[view.app]?.card.open))view.load()},3000);
