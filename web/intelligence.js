// Optional application capability. Only expanded panels poll; model drafts survive refresh.
const intelligenceViews=new Map();
const intelligenceActive=operation=>['validating','switching','queueing'].includes(operation?.state);
function attachIntelligence(body,app){
 if(!app.intelligence)return;
 const block=detailSection('智能索引'),grid=node('div','','intelligence-grid'),model=node('div','','intelligence-model'),progress=node('div','','intelligence-progress'),current=node('div','','detail-current'),select=node('select'),description=node('div','','intelligence-model-info'),apply=node('button','应用模型并重建','secondary'),message=node('p','','intelligence-message'),label=node('label','图片搜索模型');
 select.id='intelligence-model-'+app.id;label.htmlFor=select.id;select.setAttribute('aria-label','图片搜索模型');apply.type='button';message.setAttribute('role','status');const searchForm=node('div','','detail-form'),searchActions=node('div','','detail-actions');searchActions.append(apply);searchForm.append(current,label,select,description,searchActions);model.append(searchForm,message);grid.append(model,progress);block.content.append(grid);body.append(block.section);
 const faceCurrent=node('div','','detail-current'),faceSelect=node('select'),faceDescription=node('div','','intelligence-model-info'),faceApply=node('button','切换并重建人脸','secondary'),faceLabel=node('label','人脸检测与识别模型'),faceBox=node('div','','intelligence-face-editor detail-form');
 faceSelect.id='intelligence-face-'+app.id;faceLabel.htmlFor=faceSelect.id;faceSelect.setAttribute('aria-label','人脸检测与识别模型');faceApply.type='button';const faceActions=node('div','','detail-actions');faceActions.append(faceApply);faceBox.append(faceCurrent,faceLabel,faceSelect,faceDescription,faceActions);model.insertBefore(faceBox,message);
 const view={app:app.id,block,current,select,description,apply,message,progress,face:{current:faceCurrent,select:faceSelect,description:faceDescription,apply:faceApply},data:{},loaded:false,loading:false,busy:false,generation:0};intelligenceViews.set(app.id,view);
 select.onchange=()=>drawIntelligence(view);apply.onclick=()=>switchIntelligence(view);faceSelect.onchange=()=>drawIntelligence(view);faceApply.onclick=()=>switchIntelligence(view,'face');
 view.load=async()=>{if(view.loading||view.busy)return;view.loading=true;const generation=++view.generation;try{const result=await request('/api/action',{action:'app-intelligence',app:app.id,operation:'status'});if(generation!==view.generation)return;view.data=result.intelligence;view.loaded=true;view.error='';drawIntelligence(view)}catch(error){if(generation===view.generation){view.error=error.message;view.progress.replaceChildren(node('p','进度读取失败，不能确认当前完成情况','detail-note'));drawIntelligence(view)}}finally{view.loading=false}};
 drawIntelligence(view);
}
function drawIntelligence(view){
 const d=view.data,op=d.operation||{},active=intelligenceActive(op),models=d.models||[],current=d.current_model||d.configured_model;
 const draft=view.select.value,choices=models.map(m=>m.id).join('|');
 if(view.choices!==choices){view.select.replaceChildren();for(const m of models){let option=node('option',m.name);option.value=m.id;view.select.append(option)}view.choices=choices;view.select.value=models.some(m=>m.id===draft)?draft:((op.kind!=='face'?op.model:null)||current||models[0]?.id||'')}
 if(active&&op.model&&op.kind!=='face')view.select.value=op.model;
 detailRows(view.current,[['当前搜索模型',current||'读取中…']]);
 const chosen=models.find(m=>m.id===view.select.value);view.description.replaceChildren();
 if(chosen){detailRows(view.description,[['模型 ID',chosen.id],['向量维度',chosen.dimensions+' 维'],['语言',chosen.languages],['基准内存',(chosen.memory_mib/1024).toFixed(1)+' GiB'],['中文检索评分',chosen.chinese_recall.toFixed(2)]]);view.description.append(node('p',chosen.description,'detail-note'),node('p','基准数值不代表本机资源占用或查询耗时；切换后会重新处理全部搜索索引。','detail-note'))}
 const unavailable=!window.viewStatus?.apps?.[view.app]?.running||window.viewStatus?.storage_blocked||d.state!=='ready';
 const app=window.viewStatus?.apps?.[view.app],feature=app?.features?.find(f=>f.id===app.intelligence?.feature),operation=appOperation(view.app),rebuilding=[d.search?.state,d.detection?.state,d.recognition?.state].some(s=>s==='running'||s==='paused');
 view.select.disabled=view.busy||active;view.apply.disabled=view.busy||active||unavailable||!!operation||(feature&&!feature.effective)||rebuilding||!chosen||(chosen.id===current&&!op.committing&&!['failed','interrupted'].includes(op.state));
 view.apply.replaceChildren(...(active&&op.kind!=='face'?[spinner(),node('span',op.phase||'处理中')]:[node('span','应用模型并重建')]));
 const face=view.face,faceModels=d.face_models||[],faceDraft=face.select.value,faceChoices=faceModels.map(m=>m.id).join('|');
 if(face.choices!==faceChoices){face.select.replaceChildren();for(const m of faceModels){let option=node('option',m.name);option.value=m.id;face.select.append(option)}face.choices=faceChoices;face.select.value=faceModels.some(m=>m.id===faceDraft)?faceDraft:(op.kind==='face'?op.model:d.face_model)||faceModels[0]?.id||''}
 if(active&&op.kind==='face')face.select.value=op.model;
 detailRows(face.current,[['当前人脸模型',d.face_model||'读取中…']]);face.description.replaceChildren();const selectedFace=faceModels.find(m=>m.id===face.select.value);
 if(selectedFace){detailRows(face.description,[['向量维度',selectedFace.dimensions+' 维'],['检测模型',selectedFace.detector],['识别模型',selectedFace.recognizer]]);face.description.append(node('p',selectedFace.description,'detail-note'),node('p','全量重建会清除自动检测的人脸，人物分组及命名可能丢失；照片保留。','detail-warning'))}
 face.select.disabled=view.busy||active;face.apply.disabled=view.busy||active||unavailable||!!operation||(feature&&!feature.effective)||rebuilding||!selectedFace||(selectedFace.id===d.face_model&&!(op.kind==='face'&&(op.committing||['failed','interrupted'].includes(op.state))));
 face.apply.replaceChildren(...(active&&op.kind==='face'?[spinner(),node('span',op.phase||'处理中')]:[node('span','切换并重建人脸')]));
 setFeedback(view.message,view.error||d.error||op.error||(op.committing&&!active?'模型切换未完成，请确认继续重建':op.state==='submitted'?'模型已应用；下方显示实际索引进度':''),view.error||d.error||op.error?'error':op.committing&&!active?'warning':'info');
 if(view.error)return;
 view.progress.replaceChildren(node('h5','构建进度'));
 if(d.state!=='ready'){view.progress.append(node('p',d.error||'正在读取进度…','detail-note'));return}
 const uncertain=op.committing||['switching','queueing'].includes(op.state);
 for(const [key,title] of [['search','图片搜索索引'],['detection','人脸检测']]){
  const p=d[key];if(!p)continue;const row=node('div','','intelligence-progress-row'),heading=node('div','','intelligence-progress-heading');heading.append(node('strong',title),node('span',((op.kind==='face'&&key==='detection')||(op.kind!=='face'&&key==='search'))&&uncertain?'切换中，待重新统计':p.done.toLocaleString()+' / '+p.total.toLocaleString()));row.append(heading);
  if(!(((op.kind==='face'&&key==='detection')||(op.kind!=='face'&&key==='search'))&&uncertain)){const bar=node('progress');bar.max=Math.max(1,p.total);bar.value=p.total===0?1:Math.min(p.done,p.total);bar.setAttribute('aria-label',title);row.append(bar)}
  const state=({complete:'已完成',running:'处理中',paused:'已暂停',incomplete:'有未完成项'})[p.state]||'未知';row.append(node('p',state+' · 剩余 '+p.remaining.toLocaleString()+(p.failed?' · 队列失败 '+p.failed:'')+(p.state==='incomplete'?'，请查看相册任务日志':''),'detail-note'));view.progress.append(row)
 }
 const rec=d.recognition||{};view.progress.append(node('p','人物归类：'+(rec.state==='idle'?'队列已处理完':rec.state==='paused'?'已暂停':rec.state==='incomplete'?'有失败任务':'处理中')+' · 待处理 '+(rec.pending??'—')+(rec.failed?' · 失败 '+rec.failed:''),'intelligence-recognition'));
 view.progress.append(node('p','人脸模型：'+(d.face_model||'未知')+'；未归类人脸不等于任务失败。','detail-note'));
 if(d.sampled_at)view.progress.append(node('small','更新于 '+new Date(d.sampled_at*1000).toLocaleTimeString(),'detail-note'));
}
async function switchIntelligence(view,kind='search'){
 const editor=kind==='face'?view.face:view;
 const notice=kind==='face'?'切换人脸模型并全量重建？\n这会清除自动检测的人脸，现有人物分组、关联及命名可能丢失，需要重新整理。照片不会删除。':'应用所选模型并重建全部图片搜索索引？\n会先下载并验证模型，再短暂重启相册服务。照片、相册和人物命名保留；重建期间搜索结果可能不完整。';
 if(editor.apply.disabled||!confirm(notice))return;
 view.busy=true;view.generation++;view.error='';drawIntelligence(view);
 try{const result=await request('/api/action',{action:'app-intelligence',app:view.app,operation:'switch-model',model:editor.select.value,kind,confirmed:true,reset_faces_confirmed:kind==='face'});view.data={...view.data,...result.intelligence}}
 catch(error){view.error=error.message}
 finally{view.busy=false;drawIntelligence(view);if(!view.error)view.load()}
}
function updateIntelligence(app){const view=intelligenceViews.get(app.id);if(!view)return;const card=appViews[app.id]?.card;if(card&&!view.bound){view.bound=true;card.addEventListener('toggle',()=>{if(card.open)view.load()});if(card.open)view.load()}drawIntelligence(view)}
setInterval(()=>{if(document.hidden)return;for(const view of intelligenceViews.values())if(appViews[view.app]?.card.open)view.load()},10000);
