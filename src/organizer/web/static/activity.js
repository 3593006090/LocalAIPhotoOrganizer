'use strict';
// Each tab owns its own log cursor. The server owns the task and its bounded history.
const logLines=$('logLines');
let cursor=0,following=true,completed=null,pollTicket=0,waitingForPause=false,polling=false;
let unread=0,animation=0,expectedTop=0;
function showUnread(count){
 unread=count;
 $('unread').hidden=!count;
 $('unread').textContent=count?'新 '+count+' 条':'';
}
function scrollLatest(smooth=false){
 cancelAnimationFrame(animation);
 animation=0;
 if(!following||logLines.hidden)return;
 const from=logLines.scrollTop,to=logLines.scrollHeight-logLines.clientHeight;
 if(!smooth||to<=from||matchMedia('(prefers-reduced-motion: reduce)').matches){
  logLines.scrollTop=to;
  expectedTop=logLines.scrollTop;
  return;
 }
 const start=performance.now();
 expectedTop=from;
 function advance(now){
  if(Math.abs(logLines.scrollTop-expectedTop)>1){followLog(false);return}
  const t=Math.max(0,Math.min(1,(now-start)/220));
  logLines.scrollTop=from+(to-from)*(1-(1-t)**3);
  expectedTop=logLines.scrollTop;
  animation=t<1?requestAnimationFrame(advance):0;
 }
 animation=requestAnimationFrame(advance);
}
function followLog(enabled){
 following=enabled;
 $('follow').setAttribute('aria-pressed',String(enabled));
 $('follow').textContent=enabled?'自动滚动':'回到最新';
 if(enabled)showUnread(0);
 scrollLatest(enabled);
}
$('follow').onclick=()=>{
 if(!following&&logLines.hidden)$('collapseLog').click();
 followLog(!following);
};
logLines.onscroll=()=>{
 if(logLines.hidden||!following)return;
 if(animation&&Math.abs(logLines.scrollTop-expectedTop)<=1)return;
 if(logLines.scrollHeight-logLines.scrollTop-logLines.clientHeight>12)followLog(false);
};
new ResizeObserver(()=>{if(following)scrollLatest()}).observe(logLines);
$('collapseLog').onclick=()=>{
 logLines.hidden=!logLines.hidden;
 $('collapseLog').textContent=logLines.hidden?'展开':'收起';
 $('collapseLog').setAttribute('aria-expanded',String(!logLines.hidden));
 if(following&&!logLines.hidden)showUnread(0);
 scrollLatest();
};
function appendEntries(entries){
 if(!entries.length)return;
 const fragment=document.createDocumentFragment();
 const prior=cursor;
 for(const entry of entries){
  if(entry.id<=cursor)continue;
  const line=el('div',null,'log-row');
  line.append(el('time',entry.time),el('b',entry.kind),el('span',entry.message));
  fragment.append(line);
  cursor=entry.id;
 }
 logLines.append(fragment);
 while(logLines.childElementCount>300)logLines.firstChild.remove();
 if(!following||logLines.hidden)showUnread(unread+cursor-prior);
 else scrollLatest(prior>0);
}
function lockWrites(){
 $('singleStart').disabled=busy||starting||actionPending||loadingPage||!state?.items?.length||filter.status==='hidden';
 $('immersiveStart').disabled=$('singleStart').disabled||filter.status==='confirmed'||!state?.statuses.pending;
 const selectors=['#ai','#plans','#groupConfirm','#organize','#backups','#settings','#manage','#cleanCatalog','#clearTags','#characters','#duplicates',
  '#select','#filteredBatch','#rejectSection','#rejectList','#bulk button','#bulk select','#grid input','#empty button','#detail select',
  '#detail button:not(.similar)','#mode option[value="text"]','#body .write-action'];
 for(const node of document.querySelectorAll(selectors.join(','))){
  const blocked=busy||starting||loadingPage||actionPending||(node.id==='select'&&!state?.items?.length);
  if(node.disabled!==blocked){
   node.disabled=blocked;
   node.title=blocked?(loadingPage?'图库加载中':actionPending?'正在处理，请稍候':'后台任务进行中，完成后可用'):'';
  }
 }
 document.body.classList.toggle('working',busy);
}
async function loadWorkspace(){
 if(!taskView)return refresh();
 state=await api('config');
 indexLabel(state.config);
}
let starting=false;
async function startTask(route,data,stage){
 if(starting||busy)return;
 starting=true;
 selected.clear();
 if(!taskView)bulk();
 lockWrites();
 $('job').textContent='正在准备任务，请稍候…';
 try{
  await api(route,data);
  $('modal').close();
  stage('读取任务进度','任务已提交');
  window.checkingDuplicates=route==='duplicates/start';
  busy=true;
 }finally{
  starting=false;
  await poll();
 }
}
$('reloadGallery').onclick=()=>perform('刷新图库',refresh,'图库已刷新');
$('workspace').onclick=()=>window.open('/#'+token+(taskView?'':':tasks'),'_blank','noopener');
$('pause').onclick=async()=>{
 waitingForPause=true;
 $('pause').disabled=true;
 $('pause').textContent='正在暂停…';
 try{await api('pause');await poll()}
 catch(e){waitingForPause=false;$('pause').disabled=false;toast(e.message,'error')}
};
async function poll(){
 const ticket=++pollTicket;
 let status;
 polling=true;
 try{status=await api('status',{after:cursor})}
 finally{if(ticket===pollTicket)polling=false}
 if(ticket!==pollTicket)return;
 appendEntries(status.entries);
 if(starting)return;
 const finished=!status.busy&&(busy||(completed!==null&&completed!==status.finished));
 const changed=busy!==status.busy;
 busy=status.busy;
 completed=status.finished;
 if(!busy)waitingForPause=false;
 const message=waitingForPause?'正在等待当前步骤停止…':status.message;
 if($('job').textContent!==message)$('job').textContent=$('job').title=message;
 $('resources').textContent=busy?(status.resources||''):'';
 $('elapsed').hidden=!busy;
 if(busy){
  const seconds=status.elapsed||0;
  $('elapsed').textContent='已用 '+Math.floor(seconds/60)+' 分 '+seconds%60+' 秒';
 }
 $('pause').hidden=!busy;
 $('pause').disabled=waitingForPause;
 $('pause').textContent=waitingForPause?'等待停止…':status.kind==='重复检查'?'停止检查':'暂停';
 lockWrites();
 if(busy&&$('mode').value==='text'){
  clearTimeout(searchTimer);
  $('mode').value='name';$('search').value='';$('search').placeholder='搜索文件名';
  filter.semantic='';
  if(state&&!taskView)reset();
 }
 if(!state||finished){
  selected.clear();
  await loadWorkspace();
  if(finished&&window.checkingDuplicates){
   window.checkingDuplicates=false;
   if(!$('modal').open)await showDuplicates(0,0);
  }
 }else if(changed&&busy&&!taskView)bulk();
}
window.addEventListener('DOMContentLoaded',async()=>{
 if(taskView){
  document.body.classList.add('tasks-only');
  document.title='LPO · 任务中心';
  $('workspace').textContent='打开图库 ↗';
  $('reports').before($('duplicates'));
  $('collapseLog').hidden=true;
 }
 try{
  if(!await startProjects()){$('projectBoot').hidden=true;return}
 }catch(error){
  $('projectBoot').replaceChildren(error.message,button('重新载入',()=>location.reload()));
  return;
 }
 $('projectBoot').textContent='正在载入工作台…';
 history.replaceState({taskView},'','/');
 poll().then(()=>{
  if(!busy&&['ai','settings','plans','manage','reports','organize','duplicates','characters','backups'].includes(shortcut))$(shortcut).click();
 }).catch(e=>toast(e.message)).finally(()=>{$('projectBoot').hidden=true});
 let nextIdle=0;
 setInterval(()=>{
  if(projectFrozen||projectChanged||polling||(!busy&&!starting&&performance.now()<nextIdle))return;
  nextIdle=performance.now()+1200;
  poll().catch(()=>{$('job').textContent='连接暂时中断，正在重试…'});
 },400);
});
