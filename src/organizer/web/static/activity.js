'use strict';
// Each tab owns its own log cursor. The server owns the task and its bounded history.
const logLines=$('logLines');
let cursor=0,following=true,completed=null,pollTicket=0,waitingForPause=false,polling=false;
function followLog(enabled){
 following=enabled;
 $('follow').setAttribute('aria-pressed',String(enabled));
 $('follow').textContent=enabled?'自动滚动':'回到最新';
 if(enabled)logLines.scrollTop=logLines.scrollHeight;
}
$('follow').onclick=()=>followLog(!following);
logLines.onscroll=()=>{
 if(following&&logLines.scrollHeight-logLines.scrollTop-logLines.clientHeight>12)followLog(false);
};
$('collapseLog').onclick=()=>{
 logLines.hidden=!logLines.hidden;
 $('collapseLog').textContent=logLines.hidden?'展开':'收起';
 $('collapseLog').setAttribute('aria-expanded',String(!logLines.hidden));
 if(following&&!logLines.hidden)followLog(true);
};
function appendEntries(entries){
 if(!entries.length)return;
 const fragment=document.createDocumentFragment();
 for(const entry of entries){
  if(entry.id<=cursor)continue;
  const line=el('div',null,'log-row');
  line.append(el('time',entry.time),el('b',entry.kind),el('span',entry.message));
  fragment.append(line);
  cursor=entry.id;
 }
 logLines.append(fragment);
 while(logLines.childElementCount>300)logLines.firstChild.remove();
 if(following&&!logLines.hidden)logLines.scrollTop=logLines.scrollHeight;
}
function lockWrites(){
 const selectors=['#ai','#organize','#backups','#settings','#manage','#characters','#duplicates',
  '#select','#bulk button','#bulk select','#grid input','#empty button','#detail select',
  '#detail button:not(.similar)','#mode option[value="text"]','#body .write-action'];
 for(const node of document.querySelectorAll(selectors.join(','))){
  const blocked=busy||starting||loadingPage;
  if(node.disabled!==blocked){
   node.disabled=blocked;
   node.title=blocked?(loadingPage?'图库加载中':'后台任务进行中，完成后可用'):'';
  }
 }
 document.body.classList.toggle('working',busy);
}
async function loadWorkspace(){
 if(!taskView)return refresh();
 state=await api('config');
 $('settings').textContent=state.config.roots?'更新索引':'建立索引';
}
let starting=false;
async function startTask(route,data){
 if(starting||busy)return;
 starting=true;
 $('modal').close();
 selected.clear();
 if(!taskView)bulk();
 lockWrites();
 $('job').textContent='正在准备任务，请稍候…';
 try{
  await api(route,data);
  window.checkingDuplicates=route==='duplicates/start';
  busy=true;
 }finally{
  starting=false;
  await poll();
 }
}
$('reloadGallery').onclick=()=>{selected.clear();refresh()};
$('workspace').onclick=()=>window.open('/#'+token+(taskView?'':':tasks'),'_blank','noopener');
$('pause').onclick=async()=>{
 waitingForPause=true;
 $('pause').disabled=true;
 try{await api('pause');await poll()}
 catch(e){waitingForPause=false;$('pause').disabled=false;toast(e.message)}
};
async function poll(){
 const ticket=++pollTicket;
 let status;
 polling=true;
 try{status=await api('status',{after:cursor})}
 finally{if(ticket===pollTicket)polling=false}
 if(ticket!==pollTicket||starting)return;
 appendEntries(status.entries);
 const finished=!status.busy&&(busy||(completed!==null&&completed!==status.finished));
 const changed=busy!==status.busy;
 busy=status.busy;
 completed=status.finished;
 if(!busy)waitingForPause=false;
 const message=waitingForPause?'正在等待当前步骤停止…':status.message;
 if($('job').textContent!==message)$('job').textContent=message;
 $('pause').hidden=!busy;
 $('pause').disabled=waitingForPause;
 $('pause').textContent=status.kind==='重复检查'?'停止检查':'暂停';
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
   if(!$('modal').open)await duplicatesPanel();
  }
 }else if(changed&&busy&&!taskView)bulk();
}
window.addEventListener('DOMContentLoaded',()=>{
 if(taskView){
  document.body.classList.add('tasks-only');
  document.title='拾光 · 任务中心';
  $('workspace').textContent='打开图库 ↗';
  $('reports').before($('duplicates'));
  $('collapseLog').hidden=true;
 }
 poll().then(()=>{
  if(!busy&&['ai','settings','reports','organize','duplicates','characters','backups'].includes(shortcut))$(shortcut).click();
 }).catch(e=>toast(e.message));
 setInterval(()=>{
  if(!polling&&!starting)poll().catch(()=>{$('job').textContent='连接暂时中断，正在重试…'});
 },1200);
});
