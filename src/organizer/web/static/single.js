'use strict';

// Keep the filter order fixed, even when a decision removes an item from it.
$('singleStart').onclick=()=>startSingle(false);
$('immersiveStart').onclick=()=>startSingle(true);
async function startSingle(immersive){
 if(busy||starting||loadingPage||!focus||$('single'))return;
 clearTimeout(searchTimer);
 const origin=state,first=focus,scope={...filter};
 const dialog=$('singleTemplate').content.firstElementChild.cloneNode(true);
 document.body.append(dialog);
 if(projectPage?.current){
  dialog.setAttribute('aria-label',(immersive?'沉浸选图':'逐张审核')+' · '+projectPage.current.name);
  $('singleProject').hidden=false;
  $('singleProject').title=projectPage.current.name;
  $('singleProject').onclick=showProjects;
 }
 const picture=$('singlePicture'),auto=$('singleAuto'),size=$('singleBatch');
 const rejects=new Set();
 let marking=false;
 const local=new Map();
 const quick=immersive?immersiveReview(dialog,origin.tags,entry=>{
  local.set(entry.version,entry);
  decide(true);
 }):null;
 const cache=new Map(),pending=new Map(),writing=new Set(),moved=new Set(),filteredOut=new Set();
 let ids=[],index=-1,revision=origin.revision,current=null,dirty=false;
 let generation=0,limit=10,sessionKey=null,flight=null,problem='',closing=false;
 let preferences=null,previewOpen=false;
 function unsaved(e){if(!acceptedDrafts&&!projectChanged&&(pending.size||flight)){e.preventDefault();e.returnValue=true}}
 singleDraft=()=>marking||flight||preferences?'正在保存或处理操作':
  pending.size?'逐张审核批次或待删除队列':quick?.correcting?'沉浸选图正在改选':'';
 window.addEventListener('beforeunload',unsaved);
 function message(text,error=false){
  $('singleMessage').textContent=text;
  $('singleMessage').classList.toggle('error',error);
 }
 function controls(){
  const locked=marking||closing||!current||writing.has(current.version)||moved.has(current.version);
  $('singleClose').disabled=closing||marking;
  $('singlePrev').disabled=closing||marking||index<=0;
  $('singleNext').disabled=closing||marking||index<0||index>=ids.length-1;
  auto.disabled=size.disabled=closing||!!preferences||!ids.length;
  $('singleSave').disabled=closing||!!flight||!pending.size;
  $('singleSave').textContent=flight?'保存中…':'立即保存';
  $('singleDiscard').hidden=!problem||!pending.size||!!flight;
  $('singleTrash').disabled=locked;
  const marked=quick?rejects.has(current?.version):pending.get(current?.version)?.trash;
  if(quick)$('singleTrash').disabled=locked||quick.correcting||current.board.state!=='pending'||!!pending.get(current.version)?.action;
  $('singleTrash').lastChild.textContent=marked?' 取消待删除':quick?' 标记待删除':' 移至待删除';
  const disabled=locked||marked||current.board.state!=='pending';
  $('singleAll').disabled=$('singleYes').disabled=$('singleNo').disabled=$('singleSkip').disabled=disabled;
  $('singleEditor').inert=!!disabled;
  if(quick){
   const value=local.get(current?.version);
   $('singleYes').disabled=disabled||quick.correcting||!value?.target||!value.selected.includes(value.target);
   $('singleSkip').disabled=disabled||quick.correcting;
  }
  const counter=$('singlePending');
  counter.textContent=(problem?problem+' · ':'')+(flight?'保存中 · ':'')+'待保存 '+pending.size+' / '+limit+' 张';
  if(quick&&rejects.size)counter.textContent+=' · 待删除 '+rejects.size+' 张';
  counter.classList.toggle('error',!!problem);
 }
 function renderTags(){
  if(!current)return;
  const row=current,id=row.version;
  const value=local.get(id)||structuredClone((!quick&&drafts.get(id))||initial(row));
  local.set(id,value);
  if(quick){
   $('singleStatus').textContent=rejects.has(id)?'已标记待删除 · Delete 取消':row.width+' × '+row.height;
   quick.render(row,value,pending.get(id)?.action,index,ids.length);
   controls();
   return;
  }
  editor($('singleEditor'),row,value,entry=>{
   local.set(id,entry);drafts.set(id,structuredClone(entry));
   message('请按 E 或 P 确认标签和目标');
  });
  if(pending.get(id)?.action)$('singleEditor').prepend(el('b',pending.get(id).action==='deny'?'已否认':pending.get(id).action==='skip'?'已跳过':'已确认'));
  $('singleStatus').textContent=pending.get(id)?.trash?'待移动 · 再按 Delete 可取消':
    (pending.has(id)?'待确认 · 等待保存':row.width+' × '+row.height);
  controls();
 }
 function discard(id){
  const entry=cache.get(id);
  if(!entry)return;
  cache.delete(id);
  if(entry.url)URL.revokeObjectURL(entry.url);
 }
 function prepare(id){
  if(cache.has(id))return cache.get(id).ready;
  const entry={};
  cache.set(id,entry);
  entry.ready=(async()=>{
   try{
    const row=await api('detail',{version:id});
    if(cache.get(id)!==entry)return;
    entry.row=row;
    if(!['pending','confirmed'].includes(row.status))throw Error('图片已隐藏，请退出并刷新图库');
    const blob=await api('thumb',{version:id,sha256:row.sha256,large:true});
    if(cache.get(id)!==entry)return;
    const img=new Image();
    img.alt=row.name;
    img.src=entry.url=URL.createObjectURL(blob);
    await img.decode();
    return {row,img};
   }catch(error){return {error}}
  })();
  return entry.ready;
 }
 async function display(position,note=''){
  if(closing||position<0||position>=ids.length)return;
  const ticket=++generation;
  index=position;current=null;controls();
  $('singleEditor').replaceChildren();
  const id=ids[index];
  const keep=new Set(ids.slice(Math.max(0,index-1),index+3));
  for(const key of cache.keys())if(!keep.has(key))discard(key);
  const request=prepare(id);
  // Don't flash a placeholder between already decoded neighbours.
  const timer=setTimeout(()=>{
   if(ticket===generation&&dialog.open)message('正在加载下一张…');
  },120);
  const item=await request;
  clearTimeout(timer);
  if(!dialog.open||ticket!==generation)return;
  $('singleCount').textContent=(index+1)+' / '+ids.length;
  if(!item||item.error){
   discard(id);picture.replaceChildren('无法加载图片');
   for(const field of ['singleName','singleStatus','singleEditor'])$(field).textContent='';
   message(item?.error?.message||'请退出后刷新图库',true);
   return;
  }
  current=item.row;
  dialog.querySelector('.single-info').scrollTop=0;
  picture.replaceChildren(item.img);
  $('singleName').textContent=current.name;
  renderTags();
  message(note||(quick?'空格确认 · Q 改选 · Delete 标记待删除':'E / P 确认目标 · Q 否认所选建议 · Delete 暂存待删除'));
  for(const next of ids.slice(index+1,index+3))prepare(next);
 }
 function confirmMoves(plan){
  return new Promise(resolve=>{
   const preview=el('dialog');
   previewOpen=true;
   preview.append(el('h2','移至待删除 · '+plan.items.length+' 张'),el('p',warnings.trash));
   for(const file of plan.items)preview.append(el('pre','来源：'+file.src+'\n目标：'+file.dst));
   preview.append(button('取消移动',()=>preview.close()),button('确认移动',()=>preview.close('yes'),'primary'));
   preview.onclose=()=>{previewOpen=false;preview.remove();resolve(preview.returnValue==='yes')};
   document.body.append(preview);preview.showModal();
  });
 }
 async function submit(entries){
  const labels=entries.filter(e=>e.action);
  const trash=entries.filter(e=>e.trash);
  if(labels.length){
   const result=await api('board',{revision,session:sessionKey,entries:labels});
   revision=result.revision;sessionKey=result.session;dirty=true;
   for(const entry of labels){
    const id=entry.version;
    drafts.delete(id);local.delete(id);
    if(scope.status==='pending'&&entry.action!=='deny')filteredOut.add(id);
    if(quick){
     // The whole batch is already committed. Don't queue another detail request
     // per decision, or retry a committed write after a preview failure.
     pending.delete(id);
     const cached=cache.get(id)?.row;
     if(cached){
      const b=cached.board;
      b.state=entry.action==='skip'?'skipped':'confirmed';
      if(b.state==='confirmed'){
       b.selected=entry.selected;b.target=entry.target;
       b.labels.push(...entry.add);
       b.destination=b.labels.find(t=>t.name===entry.target)?.path;
      }
     }
     continue;
    }
    if(cache.has(id)){
     const cached=cache.get(id);
     const detail=await api('detail',{version:id});
     if(cached.row)Object.assign(cached.row,detail);
     if(current?.version===id)current=detail;
    }
    delete entry.action;
    if(!entry.trash)pending.delete(id);
   }
  }
  if(!trash.length){message('已保存 '+labels.length+' 张判定');return}
  const preview=await api('organize/preview',{action:'trash',ids:trash.map(e=>e.version),revision});
  if(preview.plan.items.some((item,i)=>item.digest!==trash[i].sha256||item.version!==trash[i].version))
   throw Error('文件内容已更改，请刷新图库');
  if(!await confirmMoves(preview.plan)){
   for(const entry of trash)pending.delete(entry.version);
   message('已取消本批移动，原文件保留');return;
  }
  const result=await api('organize/confirm',{token:preview.token});
  dirty=true;revision=result.revision;
  for(const entry of trash){
   pending.delete(entry.version);
   if(result.errors.length&&!result.hiddenVersions.includes(entry.version))continue;
   discard(entry.version);
   moved.add(entry.version);
  }
  const id=ids[index],pos=ids.slice(0,index).filter(v=>!moved.has(v)).length;
  ids=ids.filter(v=>!moved.has(v));
  if(!ids.length){
   current=null;index=-1;picture.replaceChildren('本轮已结束');
   $('singleCount').textContent='0 / 0';
   for(const field of ['singleName','singleStatus','singleEditor'])$(field).textContent='';
  }else if(moved.has(id)){
   current=null;index=Math.min(pos,ids.length-1);
   if(!closing)await display(index);
  }else{
   index=pos;$('singleCount').textContent=(index+1)+' / '+ids.length;
  }
  if(result.errors.length)throw Error(result.message+' 请退出查看文件整理记录');
  message('已移至待删除，可在整理记录中撤销');
 }
 // A single writer owns the revision. Continue displaying and judging other
 // images while the server validates originals and commits this batch.
 let drain=false;
 function flush(){
  if(flight||!pending.size)return flight;
  const entries=[...pending.values()].slice(0,limit);
  for(const e of entries)writing.add(e.version);
  problem='';
  flight=submit(entries).catch(error=>{
   dirty=true;problem=error.message;
  }).finally(()=>{
   writing.clear();flight=null;
   if(current&&entries.some(x=>x.version===current.version))renderTags();else controls();
   if(problem||!pending.size)drain=false;
   if(!problem&&!closing&&(pending.size>=limit||drain))flush();
  });
  controls();
  return flight;
 }
 function update(row,entry,advance,note){
  if(entry.trash||entry.action)pending.set(row.version,entry);
  else pending.delete(row.version);
  if(advance&&index+1<ids.length)display(index+1,note);
  else{renderTags();message(note+(index===ids.length-1?' · 已到最后一张':''))}
  if(!problem&&pending.size>=limit)flush();
 }
 function decide(yes){
  if(!current||closing||writing.has(current.version))return;
  const {version,board:b}=current;
  if(pending.get(version)?.trash||b.state!=='pending'){message(phases[b.state]);return}
  if(quick&&!yes){
   if(quick.correcting){renderTags();message('已取消改选')}
   else{quick.correct(current);message('保留已有人工标签，新标签不会改动原方案')}
   return;
  }
  const entry=structuredClone(local.get(version));
  if(yes&&!entry.target){message('请先补选标签并确认唯一目标，或跳过',true);return}
  if(!yes){
   entry.selected=entry.selected.filter(n=>b.evidence.matches.includes(n)||b.evidence.extras.includes(n));
   if(!entry.selected.length){message('请先勾选 AI 建议',true);return}
  }
  entry.action=yes?'accept':'deny';
  update(current,entry,auto.checked,yes?'已确认标签和目标':'已否认建议');
 }
 $('singleSkip').onclick=()=>{
  if(current&&!$('singleSkip').disabled)update(current,{...initial(current),action:'skip'},true,'已跳过');
 };
 async function markRejected(){
  if(marking||!current||$('singleTrash').disabled)return;
  const {version,sha256}=current,remove=rejects.has(version);
  marking=true;controls();
  try{
   await api('rejections',remove?{action:'remove',items:[{version,sha256}]}:{action:'mark',version,sha256});
   if(remove)rejects.delete(version);else rejects.add(version);
   if(!remove&&index+1<ids.length)await display(index+1,'已标记，退出后在「待删除」中核对');
   else{renderTags();message(remove?'已取消待删除':'已标记最后一张，按 Esc 退出后核对')}
  }catch(error){message(error.message,true)}
  finally{marking=false;controls()}
 }
 function trash(){
  if(quick)return markRejected();
  if(!current||closing||writing.has(current.version))return;
  const {version,sha256}=current;
  const entry=pending.get(version)||{version,sha256,votes:{}};
  entry.trash=!entry.trash;
  update(current,entry,entry.trash,entry.trash?'已加入待移动列表，保存时核对路径':'已取消待删除');
 }
 function optionsChanged(){
  const n=Number(size.value);
  if(!Number.isInteger(n)||n<1||n>100){size.value=limit;message('保存间隔为 1 至 100 张',true);return}
  const value=auto.checked;
  message('正在保存审核设置…');
  preferences=api('review/options',{autoNext:value,batchSize:n,immersive}).then(()=>{
   limit=n;message((value?'已开启':'已关闭')+'自动下一张 · 每 '+n+' 张保存');
   if(!problem&&pending.size>=limit)flush();
  }).catch(error=>{size.value=limit;auto.checked=savedAuto;message(error.message,true)})
   .finally(()=>{preferences=null;savedAuto=auto.checked;controls()});
  controls();
 }
 let savedAuto=true;
 auto.onchange=size.onchange=optionsChanged;
 $('singleAll').onclick=()=>{
  if(!current)return;
  const draft=local.get(current.version),ev=current.board.evidence;
  draft.selected=[...new Set([...draft.selected,...ev.matches])];
  if(!draft.target)draft.target=current.board.labels.find(t=>t.path&&draft.selected.includes(t.name))?.name;
  drafts.set(current.version,structuredClone(draft));
  renderTags();
 };
 $('singleSave').onclick=()=>{drain=true;flush()};
 if(quick)size.addEventListener('keydown',e=>{
  if(e.key==='Enter'){e.preventDefault();size.blur()}
 });
 $('singleDiscard').onclick=()=>{
  if(!flight&&confirm('放弃本轮尚未保存的判定并退出？已经保存的批次不会撤销。')){
   pending.clear();dialog.close();
  }
 };
 async function finish(){
  if(closing||previewOpen||marking)return;
  closing=true;controls();
  if(preferences)await preferences;
  while(pending.size||flight){
   if(problem&&!flight){closing=false;controls();message('请重试保存，或放弃未保存的判定',true);return}
   await flush();
  }
  if(problem)alert(problem);
  dialog.close();
 }
 $('singlePrev').onclick=()=>display(index-1);
 $('singleNext').onclick=()=>display(index+1);
 $('singleYes').onclick=()=>decide(true);
 $('singleNo').onclick=()=>decide(false);
 $('singleTrash').onclick=trash;
 $('singleClose').onclick=finish;
 dialog.oncancel=e=>{
  e.preventDefault();
  if(quick?.correcting){renderTags();message('已取消改选');return}
  finish();
 };
 // Disabling the focused button during a save can move focus to document.body.
 function shortcutKey(e){
  if(projectFrozen||$('projectDialog').open)return;
  if(!dialog.open||previewOpen||e.defaultPrevented||e.isComposing||e.altKey||e.metaKey||e.shiftKey)return;
  if(quick&&e.ctrlKey&&e.key.toLowerCase()==='s'){
   e.preventDefault();
   if(!e.repeat&&!closing){
    if(flight)drain=true;
    else $('singleSave').click();
   }
   return;
  }
  if(e.ctrlKey||
     e.target.matches('input,select,textarea'))return;
  const key=e.key.toLowerCase();
  if(quick){
   if(quick.correcting){
    if(!e.repeat&&!closing&&current&&quick.key(e))e.preventDefault();
    return;
   }
   if(marking)return;
   if([' ','e','p','q'].includes(key)){
    e.preventDefault();
    if(!e.repeat&&!closing&&current)$(key==='q'?'singleNo':'singleYes').click();
    return;
   }
  }
  if(!['p','e','q','delete','arrowleft','arrowright'].includes(key))return;
  e.preventDefault();
  if(e.repeat||closing)return;
  if(key==='arrowleft'||key==='arrowright')display(index+(key==='arrowleft'?-1:1));
  else if(key==='delete')trash();
  else decide(key!=='q');
 }
 document.addEventListener('keydown',shortcutKey);
 dialog.onclose=async()=>{
  document.removeEventListener('keydown',shortcutKey);
  window.removeEventListener('beforeunload',unsaved);
  generation++;
  for(const id of cache.keys())discard(id);
  singleDraft=null;
  dialog.remove();
  if(projectChanged||state!==origin)return;
  if(quick)refreshRejectCount();
  if(!dirty&&index<0)return;
  focus=ids[index]||null;
  // A reviewed item may no longer belong to the live status/category filter.
  let position=index;
  for(let i=0;i<index;i++)if(filteredOut.has(ids[i]))position--;
  if(!quick||scope.status==='pending')filter.page=Math.max(0,Math.floor(position/scope.pageSize));
  if(dirty||filter.page!==origin.page)await refresh();
  else await show(focus);
  $('grid').querySelector('.focus')?.scrollIntoView({block:'nearest'});
 };
 controls();
 dialog.showModal();
 if(quick)dialog.focus();
 try{
  const queue=await api('list',{...scope,status:quick?'pending':scope.status,reviewQueue:true});
  if(!dialog.open)return;
  if(queue.revision!==revision||(!quick&&!queue.ids.includes(first)))throw Error('图库已变化，请退出并刷新');
  if(!queue.ids.length)throw Error('当前筛选范围内没有待确认图片');
  if(quick){
   const list=await api('rejections');
   if(!dialog.open)return;
   for(const row of list.rows)if(row.valid)rejects.add(row.version);
  }
  ids=queue.ids;
  quick?.setRoles(queue.roleTags);
  auto.checked=savedAuto=quick?true:queue.autoNext;
  size.value=limit=quick?queue.immersiveBatchSize:queue.batchSize;
  await display(Math.max(0,ids.indexOf(first)));
 }catch(error){
  if(dialog.open){picture.replaceChildren('暂时无法开始审核');message(error.message,true)}
 }
}
