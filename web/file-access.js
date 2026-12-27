(()=>{
 const toggle=document.querySelector('#smb-toggle'),label=document.querySelector('#smb-state'),loading=document.querySelector('#smb-loading'),error=document.querySelector('#smb-error'),url=document.querySelector('#smb-url'),copy=document.querySelector('#smb-copy'),address=document.querySelector('#smb-address'),copyNote=document.querySelector('#smb-copy-note');
 let current=null,pending=false,generation=0,timer;
 function feedback(message){error.textContent=message;error.hidden=!message}
 function render(){
  const item=current?.capabilities?.smb,operation=item?.operation,busy=pending||!!operation;
  toggle.checked=!!item?.ready;toggle.disabled=!item||busy||!!current?.storage_blocked&&!item.running;
  toggle.title=item?.running&&!item.ready?'服务未就绪，点击停止后可重新启用':item?.ready?'停止 SMB 网络共享':'启用 SMB 网络共享';
  toggle.setAttribute('aria-busy',String(busy));loading.hidden=!busy&&!!item;
  label.textContent=busy?(operation?.enabled===false||pending==='stop'?'停止中':'启动中'):!item?'状态未知':item.ready?'已启用':item.state==='stopped'?'已停用':'未就绪';
  address.hidden=!item?.ready;copy.disabled=!item?.ready;
  if(item?.ready){let host=item.host||current.host||location.hostname;if(host.includes(':')&&!host.startsWith('['))host='['+host+']';url.textContent='smb://'+host+(item.port===445?'':':'+item.port)+'/'+encodeURIComponent(item.share);url.href=url.textContent}
  else{url.textContent='';url.removeAttribute('href');copyNote.textContent='';delete copy.dataset.copied}
 }
 async function refresh(){
  const version=++generation;
  try{const value=await request('/api/file-access');if(version!==generation)return;current=value;render()}
  catch(e){if(version!==generation)return;current=null;render();loading.hidden=true;feedback(e.message)}
 }
 toggle.onchange=async()=>{
  if(pending)return;
  const enabled=!current.capabilities.smb.running;pending=enabled?'start':'stop';++generation;feedback('');render();
  try{await request('/api/action',{action:'builtin-power',capability:'smb',enabled})}
  catch(e){feedback(e.message)}
  finally{pending=false;await refresh()}
 };
 copy.onclick=async()=>{try{await navigator.clipboard.writeText(url.textContent);copy.dataset.copied='true';copyNote.textContent='地址已复制';setTimeout(()=>{delete copy.dataset.copied;copyNote.textContent=''},1500)}catch(e){feedback('复制失败，请选择并复制连接地址')}};
 async function poll(){await refresh();timer=setTimeout(poll,5000)}
 window.addEventListener('pagehide',()=>{clearTimeout(timer);++generation});poll();
})();
