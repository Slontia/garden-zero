// Upgrade to the newest compatible stable release discovered by the backend.
const upgradeViews=new Map();
function attachUpgrade(body,app){
 if(!app.upgrade)return;
 const block=detailSection('版本升级'),controls=node('div','','detail-form upgrade-controls'),check=node('button','检查版本','secondary'),apply=node('button','升级'),status=node('p','','detail-note'),plan=node('p','','detail-note'),link=node('a','发布日志','button secondary');
 link.target='_blank';link.rel='noopener noreferrer';
 check.type=apply.type='button';check.title='查询最新稳定版并检查升级条件，不切换应用';const actions=node('div','','detail-actions');actions.append(check,link,apply);controls.append(actions);block.content.append(plan,controls,status);body.append(block.section);
 const view={app:app.id,block,check,apply,status,plan,link,row:{},busy:false,operation:null,loading:false,generation:0};upgradeViews.set(app.id,view);
 link.href=app.upgrade.release_url;check.onclick=()=>upgradeAction(view,'check',{});
 apply.onclick=()=>{
  const data={plan_id:view.row.id};
  if(view.row.state==='awaiting_backup_confirmation'){
   if(!confirm((view.row.backup?.reason||'无法确认云端备份完整。')+'\n继续升级可能导致未备份数据无法恢复。仍然升级？'))return;
   data.backup_confirmation=view.row.backup_confirmation;
  }
  upgradeAction(view,'apply',data);
 };
 view.load=async()=>{if(view.loading||view.busy)return;view.loading=true;const generation=view.generation;try{const data=await request('/api/action',{action:'app-upgrade',app:app.id,operation:'status'});if(generation===view.generation)setUpgrade(view,data.upgrade)}catch(error){if(generation===view.generation)setFeedback(status,error.message,'error')}finally{view.loading=false}};
 drawUpgrade(view);
}
function setUpgrade(view,row){view.row=row;drawUpgrade(view)}
function drawUpgrade(view){
 const row=view.row,active=view.busy||['checking','applying'].includes(row.state),blocked=!!row.committing;
 view.check.disabled=active||blocked;view.apply.disabled=active||blocked||!['ready','awaiting_backup_confirmation'].includes(row.state);view.apply.hidden=!['ready','applying','awaiting_backup_confirmation'].includes(row.state);
 const latest=row.latest||row.plan?.target;
 view.plan.textContent=latest?'最新版本 '+latest:'';view.plan.hidden=!latest;
 view.link.href=row.plan?.release_url||view.link.href;
 const checking=(view.busy&&view.operation==='check')||row.state==='checking';
 view.check.replaceChildren();if(checking)view.check.append(spinner());view.check.append(node('span',checking?'检查中':'检查版本'));
 view.check.setAttribute('aria-busy',String(checking));
 view.apply.textContent=(view.operation==='apply'&&view.busy)||row.state==='applying'?'升级中':row.state==='awaiting_backup_confirmation'?'仍然升级':'升级';
 const message=row.error||(active?(checking?'正在检查升级条件…':row.phase||'正在升级…'):row.state==='awaiting_backup_confirmation'?row.backup?.reason||'无法确认云端备份完整。':row.state==='current'?'已是最新版本':row.state==='succeeded'?row.phase||'升级完成':'');
 view.status.hidden=!message;setFeedback(view.status,message,row.error?'error':'info');
}
async function upgradeAction(view,operation,data){
 if(view.busy)return;view.busy=true;view.operation=operation;view.row={...view.row,error:null};view.generation++;drawUpgrade(view);
 try{const result=await request('/api/action',{action:'app-upgrade',app:view.app,operation,...data});setUpgrade(view,result.upgrade)}catch(error){view.row={...view.row,error:error.message}}finally{view.busy=false;view.operation=null;drawUpgrade(view)}
}
function updateUpgrade(app){const view=upgradeViews.get(app.id);if(!view?.load)return;const card=appViews[app.id]?.card;if(card&&!view.bound){view.bound=true;card.addEventListener('toggle',()=>{if(card.open)view.load()})}if(card?.open)view.load()}
setInterval(()=>{for(const view of upgradeViews.values())if(view.load&&(['checking','applying'].includes(view.row.state)||appViews[view.app]?.card.open))view.load()},3000);
