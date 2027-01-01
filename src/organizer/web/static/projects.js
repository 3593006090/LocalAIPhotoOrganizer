'use strict';

let projectPage=null, projectFrozen=false, projectChanged=false, projectPolling=false;
let projectSwitch=null, acceptedDrafts=false, schemeDraft=null, singleDraft=null;
let projectWrites=0;
const projectRequest=route=>route.startsWith('projects/');
const projectMutations=new Set(['sources/save','board','edit','review/tags','review/options','schemes/save',
 'schemes/cleanup','schemes/import','organize/confirm','start','ai/start','cancel','oc/change','subjects',
 'power/apply','rejections','sample/analyze','sample/history/save','sample/history/delete','duplicates/start','report/write','organize/register-legacy']);
function projectHeaders(){
 if(!projectPage?.page)return {};
 return {'X-LPO-Project':projectPage.current?.id||'','X-LPO-Generation':projectPage.generation,
         'X-LPO-Page':projectPage.page};
}
function draftReason(){
 if(actionPending||starting||projectWrites)return '正在保存或处理操作';
 if(acceptedDrafts)return '';
 return singleDraft?.()||(schemeDraft?.()?'未保存的分类方案':'')||
        (drafts.size?'尚未确认的图片标签和目标':'');
}
function freezeProject(value){
 projectFrozen=value;
 for(const id of ['layout','panes','activity','modal','single']){
  const n=$(id);if(n)n.inert=value;
 }
 for(const n of document.querySelectorAll('header button'))n.inert=value&&n.id!=='projectMenu';
}
function changedProject(){
 if(projectChanged)return;
 projectChanged=true;
 freezeProject(true);
 for(const entry of photos.values())entry.then(url=>{if(url)URL.revokeObjectURL(url)});
 photos.clear();
 for(const id of ['single','modal','projectDialog'])if($(id)?.open)$(id).close();
 $('projectSplash').hidden=false;
 $('projectSplash').replaceChildren(el('h2','当前工程已切换'),
  button('重新载入',()=>location.reload(),'primary'));
 for(const id of ['layout','panes','activity','projectMenu'])$(id).hidden=true;
}
async function syncProject(){
 if(!projectPage?.page||projectChanged||projectPolling||projectSwitch||loadingWorkspace)return;
 projectPolling=true;
 try{
  const data=await api('projects/state',{dirty:draftReason()});
  if(projectSwitch||loadingWorkspace||projectChanged)return;
  projectPage=data;
  if(!data.switching){
   freezeProject(false);
  }else if(!draftReason()){
   freezeProject(true);
   await api('projects/ready',{switching:data.switching});
  }else freezeProject(false);
 }finally{projectPolling=false}
}
function showProjectDialog(title){
 $('projectError').textContent='';
 $('projectTitle').textContent=title;
 $('projectBody').replaceChildren();
 if(!$('projectDialog').open)$('projectDialog').showModal();
 return $('projectBody');
}
function projectError(error){
 $('projectError').textContent=error.message;
}
let projectTimer=null, loadingWorkspace=false;
function projectStage(message,canCancel=false){
 if(projectTimer===null){
  const start=performance.now();
  $('projectTime').textContent='';
  projectTimer=setInterval(()=>{
   $('projectTime').textContent='已等待 '+Math.floor((performance.now()-start)/1000)+' 秒';
  },1000);
 }
 $('projectStage').textContent=message;
 $('projectProgress').hidden=false;
 $('projectBody').inert=true;
 $('projectBody').setAttribute('aria-busy','true');
 $('projectClose').disabled=!canCancel;
 $('projectDialog').scrollTop=0;
}
function finishProjectStage(){
 clearInterval(projectTimer);
 projectTimer=null;
 $('projectProgress').hidden=true;
 $('projectBody').inert=false;
 $('projectBody').removeAttribute('aria-busy');
 $('projectClose').disabled=false;
}
function pickerStage(){
 projectStage('请在系统窗口选择文件夹。若窗口在后台，请按 Alt + Tab 切换。可在该窗口取消。');
}
function projectButton(label,work,cls){
 return button(label,async e=>{
  const node=e.currentTarget;
  if(node.disabled||projectTimer!==null)return;
  node.disabled=true;
  $('projectError').textContent='';
  try{
   if($('projectDialog').open&&work!==createProject)projectStage('正在处理工程操作…');
   await work();
  }
  catch(error){projectError(error)}
  finally{
   if(!loadingWorkspace){finishProjectStage();node.disabled=false}
  }
 },cls);
}
async function cancelProjectSwitch(){
 if(projectSwitch){
  const switching=projectSwitch;
  projectSwitch=null;
  await api('projects/cancel',{switching}).catch(()=>{});
 }
 acceptedDrafts=false;
 freezeProject(false);
}
$('projectClose').onclick=async()=>{
 await cancelProjectSwitch();
 $('projectDialog').close();
};
$('projectDialog').oncancel=e=>{e.preventDefault();$('projectClose').click()};
async function confirmProject(data, summary){
 const reason=draftReason();
 if(reason==='正在保存或处理操作')throw Error(reason+'，请等待完成后再试');
 acceptedDrafts=!!reason;
 try{
  projectStage('正在检查未保存的修改和后台任务…');
  projectSwitch=summary.switching;
  await api('projects/begin',{switching:projectSwitch});
  freezeProject(true);
  await api('projects/state',{dirty:''});
  await api('projects/ready',{switching:projectSwitch});
  const ticket=projectSwitch,start=performance.now();
  let waiting=false;
  while(ticket===projectSwitch){
   $('projectClose').disabled=true;
   const showActivation=()=>{
    $('projectError').textContent='';
    projectStage(data.message);
   };
   if(!waiting)showActivation();
   const timer=waiting?setTimeout(showActivation,250):null;
   const result=await api('projects/activate',{switching:ticket,upgrade:data.upgrade===true})
    .finally(()=>clearTimeout(timer));
   if(result.ok){
    loadingWorkspace=true;
    projectStage('工程已打开，正在载入工作台…');
    location.reload();
    return;
   }
   waiting=true;
   projectStage('正在等待其他窗口或请求完成，可关闭此窗口取消切换。',true);
   if(result.offline){
    if(!confirm('有窗口已失联。仅在确认该窗口已经关闭、同意放弃其中未保存的修改时继续。')){
     throw Error('请回到原窗口处理后重试');
    }
    await api('projects/drop',{switching:ticket});
   }else{
    $('projectError').textContent=result.dirty?.length?
      '请回到其他窗口处理后再切换。'+result.dirty.join('、'):'';
    if(performance.now()-start>17000)throw Error('其他窗口或请求未就绪，请返回原窗口处理后重试');
    await new Promise(resolve=>setTimeout(resolve,400));
   }
  }
 }catch(error){
  await cancelProjectSwitch();
  throw error;
 }
}
async function prepareProject(data){
 projectStage(data.action==='create'?'正在检查工程名称和保存位置…':'正在检查工程版本和索引，大型工程可能需要更长时间…');
 const result=await api('projects/prepare',data);
 if(result.same){$('projectDialog').close();return}
 projectSwitch=result.switching;
 const summary=result.summary;
 const panel=$('projectBody');
 const preview=el('section',null,'project-preview');
 const reason=draftReason();
 preview.append(el('h3',summary.name),el('p',summary.path));
 if(data.action==='close')preview.append(el('p','关闭后返回工程选择页，可在工程管理中删除或重新加载。'));
 else if(summary.version){
  preview.append(el('p','SQLite v'+summary.version+' · 已索引 '+summary.indexed+' · 已确认 '+(summary.confirmed??'待核对')),
   el('p','请只打开信任的本地工程。'));
  if(summary.version<7)preview.append(el('p','请先退出旧版 LPO。接入前将保存完整回退备份。'));
 }
 if(reason)preview.append(el('p','当前窗口还有'+reason+'。可返回处理，或在切换时放弃未保存内容。'));
 const prior=[...panel.children];
 for(const node of prior)node.hidden=true;
 preview.append(projectButton(reason?'放弃未保存内容并切换':data.action==='close'?'确认关闭':data.action==='create'?'创建并打开':'确认打开',
  async()=>{
   const message=data.action==='close'?'正在关闭工程…':data.action==='create'?'正在创建工程并初始化索引…':
    summary.version<7?'正在备份并升级原图库，请保持程序开启…':'正在打开工程并核对索引…';
   try{await confirmProject({upgrade:summary.version<7,message},result)}
   catch(error){
    preview.remove();
    for(const node of prior)node.hidden=false;
    throw error;
   }
  },'primary'),
  projectButton(reason?'返回处理':'返回',async()=>{
   await cancelProjectSwitch();
   preview.remove();
   for(const node of prior)node.hidden=false;
   if(reason)$('projectDialog').close();
  }));
 panel.append(preview);
}
function createProject(){
 const panel=showProjectDialog('新建工程'), name=el('input'), path=el('p'), preview=el('p');
 name.id='projectName';name.maxLength=255;
 const label=el('label','工程名称');label.htmlFor=name.id;
 let pick;
 const submit=projectButton('预览新建',()=>prepareProject({action:'create',pick,name:name.value}),'primary');
 function update(){
  submit.disabled=!pick||!name.value.trim();
  preview.textContent=pick&&name.value.trim()?path.textContent+'\\'+name.value.trim():'';
 }
 name.oninput=update;
 panel.append(el('p','选择独立的工程保存位置，与照片来源和整理目标分开。创建后点「建立索引」添加照片。'),
  label,name,el('h3','保存到'),projectButton('选择保存位置',async()=>{
  pickerStage();
  const result=await api('projects/pick',{action:'create'});
  if(result.pick){pick=result.pick;path.textContent=result.path;update()}
 }),path,preview,el('p','工程保存索引、标签和分类。原图留在原处，请另行备份。'),submit);
 update();
 name.focus();
}
async function pickProject(){
 showProjectDialog('打开工程');
 pickerStage();
 const result=await api('projects/pick',{action:'open'});
 if(result.pick)await prepareProject({action:'open',pick:result.pick});
 else $('projectDialog').close();
}
async function projectInfo(){
 const data=await api('project/info');
 const panel=showProjectDialog(data.name);
 panel.append(el('p','工程位置 · '+data.path),
  el('p','索引总量 '+data.indexed+' · 待确认 '+data.pending+' · 已确认 '+data.confirmed),
  el('p','最近索引 · '+(data.last||'尚未建立索引')),el('p','整理目标 · '+(data.target||'未设置')),
  el('h3','照片来源'));
 for(const source of data.sources)panel.append(el('p',source.path+' · '+(source.available?'可用':'原图不可用')));
 panel.append(projectButton('查看不可用照片',()=>unavailablePhotos(0)));
}
async function unavailablePhotos(offset){
 const data=await api('project/unavailable',{offset});
 const panel=showProjectDialog('不可用照片');
 panel.append(el('p','已保留历史标注。接回原盘后，可重新核对并更新索引。'));
 if(!data.items.length)panel.append(el('p','暂无被索引标记为缺失的照片'));
 for(const row of data.items)panel.append(el('p',[row.name,'原图不可用',row.tags.join('、'),row.destination].filter(Boolean).join(' · ')));
 if(offset)panel.append(projectButton('上一页',()=>unavailablePhotos(offset-50)));
 if(data.more)panel.append(projectButton('下一页',()=>unavailablePhotos(offset+50)));
}
function legacyAction(){
 return projectButton('继续使用原图库',async()=>{
  showProjectDialog('继续使用原图库');
  await prepareProject({action:'open',legacy:true});
 });
}
async function manageProjects(){
 showProjectDialog('工程管理');
 projectStage('正在读取工程列表…');
 const result=await api('projects/library');
 renderProjects(result.rows);
}
function renderProjects(rows,deleted=false,notice=''){
 const panel=showProjectDialog('工程管理');
 const active=rows.filter(row=>!row.deleted);
 const removed=rows.filter(row=>row.deleted);
 const bar=el('div',null,'library-actions');
 bar.append(projectButton('新建工程',createProject,'primary'),projectButton('打开工程…',pickProject));
 const tabs=el('div',null,'library-tabs');
 for(const [label,value] of [['我的工程',false],['已删除',true]]){
  const tab=projectButton(label+' · '+(value?removed:active).length,()=>renderProjects(rows,value));
  tab.setAttribute('aria-pressed',String(value===deleted));
  tabs.append(tab);
 }
 panel.append(bar,tabs);
 if(notice)panel.append(el('p',notice,'library-result'));
 const entries=deleted?removed:active;
 if(!entries.length)panel.append(el('p',deleted?'暂无已删除的工程':'新建工程，或从磁盘打开已有工程。'));
 for(const row of entries){
  const current=row.id===projectPage.current?.id;
  const item=el('section',null,'library-item');
  const meta=el('div');
  meta.append(el('strong',row.name),el('small',row.path),el('small','上次打开 · '+new Date(row.opened).toLocaleString()));
  const actions=el('div',null,'library-actions');
  if(current){
   item.classList.add('current');
   actions.append(el('span','当前工程'),projectButton('关闭工程',()=>prepareProject({action:'close'})));
  }else if(deleted){
   actions.append(projectButton('恢复工程',()=>confirmRecycle(row,rows)));
  }else{
   actions.append(projectButton('加载工程',()=>prepareProject({action:'open',recent:row.id})),
    projectButton('删除工程',()=>confirmRecycle(row,rows),'library-delete'));
  }
  const links=el('div',null,'library-links');
  links.append(projectButton('打开目录',()=>api('projects/folder',{id:row.id,confirmPath:row.path}),'library-folder'));
  if(!current)links.append(projectButton('忽略此工程',()=>confirmIgnore(row,rows),'library-ignore'));
  meta.append(links);
  item.append(meta,actions);
  panel.append(item);
 }
}
function confirmIgnore(row,rows){
 const deleted=!!row.deleted;
 const panel=showProjectDialog('忽略此工程？');
 panel.append(el('h3',row.name),el('p',row.path),
  el('p','仅从工程管理和最近工程中移除记录，不删除本地文件。'),
  el('p',deleted?'移除后将失去此工程的恢复入口。如需保留恢复功能，请取消。':'如果工程文件还在，以后可以通过「打开工程」重新添加。'),
  projectButton('取消',()=>renderProjects(rows,deleted)),
  projectButton('确认忽略',async()=>{
   const result=await api('projects/ignore',{id:row.id,confirmPath:row.path,deleted});
   projectPage.recent=result.rows.filter(r=>!r.deleted&&!r.hidden).slice(0,10);
   if(!result.problem)$('projectProblem')?.remove();
   renderProjects(result.rows,deleted,'已忽略「'+row.name+'」，本地文件未改动。');
  },'primary'));
}
function confirmRecycle(row,rows){
 const restore=!!row.deleted;
 const panel=showProjectDialog(restore?'恢复工程':'删除工程');
 panel.append(el('h3',row.name),el('p',row.path),
  el('p',restore?'恢复到原位置，随后可从「我的工程」加载。':
   '工程将移入「已删除」。索引、标签和分类可恢复。原图、备份和整理结果均保留，磁盘空间仍会占用。'),
  projectButton('取消',()=>renderProjects(rows,restore)),
  projectButton(restore?'确认恢复':'确认删除',async()=>{
   projectStage(restore?'正在恢复工程…':'正在检查占用并删除工程…');
   const result=await api(restore?'projects/restore':'projects/delete',{id:row.id,confirmPath:row.path});
   projectPage.recent=result.rows.filter(r=>!r.deleted&&!r.hidden).slice(0,10);
   renderProjects(result.rows,false,restore?'已恢复「'+row.name+'」':'已移入「已删除」，可随时恢复。');
  },restore?'primary':'library-delete'));
}
function showProjects(){
 const panel=showProjectDialog('工程');
 if(projectPage.current)panel.append(el('p',projectPage.current.name+' · '+projectPage.current.path));
 panel.append(projectButton('新建工程…',createProject),projectButton('打开工程…',pickProject),projectButton('工程管理',manageProjects,'primary'));
 if(projectPage.current)panel.append(projectButton('工程信息',projectInfo));
 if(projectPage.legacy&&projectPage.legacy!==projectPage.current?.path)panel.append(legacyAction());
 panel.append(el('h3','最近工程'));
 for(const row of projectPage.recent){
  const current=row.id===projectPage.current?.id;
  const block=el('div',null,'project-recent');
  const open=projectButton(row.name+(current?' · 当前工程':''),
   ()=>current?$('projectDialog').close():prepareProject({action:'open',recent:row.id}));
  block.append(open,el('small',row.path),el('small',new Date(row.opened).toLocaleString()));
  if(!current)block.append(projectButton('移出最近',async()=>{
   await api('projects/forget',{recent:row.id});
   await syncProject();showProjects();
  }));
  panel.append(block);
 }
 if(projectPage.warning)panel.append(el('p',projectPage.warning));
}
async function startProjects(){
 projectPage=await api('projects/state',{register:true});
 if(projectPage.managed===false)return true;
 document.body.classList.add('project-managed');
 const current=projectPage.current;
 $('projectMenu').hidden=false;
 $('projectMenu').title=current?.name||'工程';
 $('projectMenu').replaceChildren(el('span','工程 ▾'),el('strong',current?.name||'选择工程'));
 $('projectMenu').onclick=()=>showProjects();
 $('modalProject').hidden=false;
 $('modalProject').onclick=()=>showProjects();
 setInterval(()=>syncProject().catch(()=>{}),800);
 window.addEventListener('pagehide',()=>{
  if(projectChanged||draftReason())return;
  fetch('/projects/leave',{method:'POST',keepalive:true,headers:{'X-Review':token,
   'Content-Type':'application/json',...projectHeaders()},body:'{}'}).catch(()=>{});
 });
 window.addEventListener('beforeunload',e=>{
  if(!projectChanged&&draftReason()){e.preventDefault();e.returnValue=true}
 });
 window.addEventListener('pageshow',e=>{if(e.persisted)syncProject().catch(()=>{})});
 if(current){
  document.title=current.name+' · '+(taskView?'任务中心':'确认工作台')+' · LPO';
  const restored=sessionStorage.getItem('lpo-restore-result');
  if(restored){sessionStorage.removeItem('lpo-restore-result');toast(restored,'success')}
  else if(projectPage.warning)toast(projectPage.warning);
  return true;
 }
 document.body.classList.add('project-welcome');
 const panel=$('projectSplash');
 panel.hidden=false;
 panel.append(el('h1','选择工程'),
  el('p','工程保存照片索引、标签和分类。打开后可继续审核。'),
  projectButton('新建工程',createProject,'primary'),projectButton('打开工程',pickProject));
 if(projectPage.legacy)panel.append(legacyAction());
 if(shortcut)panel.append(el('p','先选工程，再打开所选功能。'));
 if(projectPage.warning)panel.append(el('p',projectPage.warning));
 if(projectPage.problem){
  const problem=el('div');
  problem.id='projectProblem';
  panel.append(problem);
  problem.append(el('p',projectPage.problem),projectButton('重试',async()=>{
   const row=projectPage.recent[0];
   showProjectDialog('重试打开工程');
   await prepareProject({action:'open',recent:row?.id});
  }),projectButton('重新定位',pickProject));
 }
 panel.append(projectButton('最近工程',showProjects),projectButton('工程管理',manageProjects),button('模型管理',openModels));
 return false;
}
