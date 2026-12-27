// Account capabilities are declared by the application registry; drafts survive status refresh.
const accountViews=new Map();
function attachAccounts(body,app){
 if(!app.accounts)return;
 const block=detailSection('账号管理'),list=node('div','','account-list'),form=node('form','','account-create detail-form'),input=node('input'),create=node('button','创建账号'),message=node('p','','account-message'),help=node('p','每个账号拥有独立照片库；相册共享在应用内设置。删除包含该账号的照片库，按应用配置延迟清理。','detail-note');
 input.type='text';input.required=true;input.maxLength=64;input.placeholder='账号名称';input.setAttribute('aria-label','新账号名称');create.type='submit';message.setAttribute('role','status');input.id='account-name-'+app.id;const label=node('label','账号名称'),actions=node('div','','detail-actions');label.htmlFor=input.id;actions.append(create);form.append(label,input,actions);block.content.append(list,form,help,message);body.append(block.section);
 const view={app:app.id,block,list,form,input,create,message,busy:false,loaded:false,loading:false,generation:0,rows:[],requestId:null};accountViews.set(app.id,view);
 form.onsubmit=e=>{e.preventDefault();if(!view.requestId)view.requestId=crypto.randomUUID();accountAction(view,'create',{name:input.value,request_id:view.requestId})};
 view.load=async()=>{if(view.busy||view.loading)return;view.loading=true;const generation=++view.generation;view.message.setAttribute('data-feedback','info');view.message.replaceChildren(spinner(),node('span','正在读取账号…'));try{const result=await request('/api/action',{action:'app-account',app:app.id,operation:'list'});if(generation!==view.generation)return;view.rows=result.accounts;view.loaded=true;view.message.textContent='';drawAccounts(view)}catch(error){if(generation===view.generation)setFeedback(view.message,error.message,'error')}finally{view.loading=false;if(generation!==view.generation&&!view.busy)view.load()}};
 const reload=iconButton('sync','刷新账号',()=>view.load());view.reload=reload;block.tools.append(reload);
}
function drawAccounts(view){
 view.list.replaceChildren();const unavailable=!window.viewStatus?.apps?.[view.app]?.running;
 for(const row of view.rows){const item=node('div','','account-row detail-item'),identity=node('div','','account-identity detail-item-info'),tools=node('div','','detail-actions');identity.append(node('strong',row.name));let state=({creating:'创建未完成',deleting:'删除未完成',deleted:'回收中',removed:'已清理'})[row.state]||(row.protected?'受保护账号':'统一登录');identity.append(node('small',state+(Number.isFinite(row.used_bytes)?' · '+byteSize(row.used_bytes):'')));if(row.error)identity.append(node('p',row.error,'app-action-error'));
  const enter=iconButton('open','以 '+row.name+' 进入相册',()=>accountAction(view,'enter',{id:row.id}));enter.disabled=view.busy||unavailable||!row.can_enter;tools.append(enter);
  if(row.state==='deleted'){const restore=node('button','恢复','secondary');restore.type='button';restore.disabled=view.busy||unavailable;restore.onclick=()=>accountAction(view,'restore',{id:row.id});tools.append(restore)}
  if(row.state==='creating'){const retry=node('button','继续创建','secondary');retry.type='button';retry.disabled=view.busy||unavailable;retry.onclick=()=>accountAction(view,'retry',{id:row.id});tools.append(retry)}
  const remove=iconButton('close','删除 '+row.name,()=>{if(confirm('删除“'+row.name+'”？\n该账号将无法登录，它拥有的照片、相册及关联数据会按 Immich 设置延迟清理。其他账号的数据不会删除。'))accountAction(view,'delete',{id:row.id,confirmed:true})});remove.disabled=view.busy||unavailable||row.protected||['deleted','removed'].includes(row.state);tools.append(remove);item.append(identity,tools);view.list.append(item)
 }
 if(view.reload)view.reload.disabled=view.busy||unavailable;view.form.querySelectorAll('input,button').forEach(x=>x.disabled=view.busy||!window.viewStatus?.apps?.[view.app]?.running);
}
async function accountAction(view,operation,data){
 if(view.busy)return;
 let popup=operation==='enter'?window.open('about:blank','_blank'):null;
 if(popup){popup.opener=null;popup.document.title='正在进入相册';popup.document.body.textContent='正在切换账号…'}
 view.busy=true;view.generation++;drawAccounts(view);view.message.setAttribute('data-feedback','info');view.message.replaceChildren(spinner(),node('span',operation==='enter'?'正在进入相册…':'正在处理…'));
 try{
  const result=await request('/api/action',{action:'app-account',app:view.app,operation,...data});
  if(operation==='enter'){if(popup)popup.location.replace(result.redirect_url);else location.assign(result.redirect_url);view.message.textContent='已打开相册登录';return}
  if(operation==='create'){view.input.value='';view.requestId=null}
  view.message.textContent='';
 }catch(error){if(popup)popup.close();setFeedback(view.message,error.message,'error')}
 finally{view.busy=false;drawAccounts(view);if(operation!=='enter'){let error=view.message.textContent;await view.load();if(error)setFeedback(view.message,error,'error')}}
}
function updateAccounts(app){const view=accountViews.get(app.id);if(!view)return;view.create.disabled=view.busy||!app.running;view.input.disabled=view.busy||!app.running;if(view.available!==app.running){view.available=app.running;drawAccounts(view)}const card=appViews[app.id]?.card;if(card&&!view.bound){view.bound=true;card.addEventListener('toggle',()=>{if(card.open&&!view.loaded)view.load()})}}
