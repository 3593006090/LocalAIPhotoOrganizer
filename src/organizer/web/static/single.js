'use strict';

// Keep the filter order fixed, even when a decision removes an item from it.
$('singleStart').onclick=async()=>{
 if(busy||starting||loadingPage||!focus||$('single'))return;
 clearTimeout(searchTimer);
 const origin=state,first=focus,scope={...filter};
 const dialog=$('singleTemplate').content.firstElementChild.cloneNode(true);
 document.body.append(dialog);
 const picture=$('singlePicture'),choice=$('singleClass'),auto=$('singleAuto');
 const cache=new Map(),filteredOut=new Set();
 let ids=[],index=-1,revision=origin.revision,current=null,saving=false,dirty=false;
 let generation=0;
 options(choice,classes,'请选择主分类');
 function message(text,error=false){
  $('singleMessage').textContent=text;
  $('singleMessage').classList.toggle('error',error);
 }
 function controls(){
  $('singleClose').disabled=saving;
  $('singlePrev').disabled=saving||index<=0;
  $('singleNext').disabled=saving||index<0||index>=ids.length-1;
  auto.disabled=saving||!ids.length;
  for(const control of [choice,$('singleYes'),$('singleNo'),$('singleTrash')]){
   control.disabled=saving||!current;
  }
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
  if(saving||position<0||position>=ids.length)return;
  const ticket=++generation;
  index=position;current=null;controls();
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
   discard(id);
   picture.replaceChildren('无法加载图片');
   $('singleName').textContent=$('singleStatus').textContent=$('singleTags').textContent='';
   choice.value='';message(item?.error?.message||'请退出后刷新图库',true);
   return;
  }
  current=item.row;
  picture.replaceChildren(item.img);
  $('singleName').textContent=current.name;
  $('singleStatus').textContent=reviewStatus(current);
  $('singleTags').textContent=$('singleTags').title=[
   current.width+' × '+current.height,
   'AI 建议 · '+(classes[current.candidate]||'未分类'),
   ...current.tags.map(t=>t.name)
  ].join('　');
  choice.value=current.category||'';
  message(note||'← → 切换图片　·　Q 否认后保留图片待复核');
  controls();
  for(const next of ids.slice(index+1,index+3))prepare(next);
 }
 async function save(fn){
  if(saving||!dialog.open)return;
  if(busy||starting||state!==origin){message('图库或任务状态已变化，请退出后刷新',true);return}
  saving=true;controls();
  let after;
  try{after=await fn()}
  catch(error){dirty=true;message(error.message,true)}
  finally{saving=false;controls()}
  if(after)await after();
 }
 function decide(yes){
  if(!current||saving)return;
  const category=choice.value;
  if(yes&&!category){message('请先选择主分类，再按 P 确认',true);return}
  const row=current,action=yes?(category===row.category?'confirm':'class'):'reject';
  save(async()=>{
   message('正在保存…');
   const result=await api('edit',{action,category,ids:[row.version],revision});
   revision=result.revision;dirty=true;
   if(yes)row.category=category;
   row.status=yes?'confirmed':'pending';
   row.history.unshift({action});
   if((scope.status&&scope.status!==row.status)||(scope.category&&scope.category!==(row.category||'00'))){
    filteredOut.add(row.version);
   }else filteredOut.delete(row.version);
   const note='已保存 · '+(yes?'确认「'+classes[category]+'」':'否认，留待复核');
   if(auto.checked&&index+1<ids.length)return ()=>display(index+1,note);
   choice.value=row.category||'';
   $('singleStatus').textContent=reviewStatus(row);
   message(note+(index===ids.length-1?'　·　已到最后一张':''));
  });
 }
 function trash(){
  if(!current||saving)return;
  const id=current.version;
  save(async()=>{
   message('正在核对来源和目标…');
   const preview=await api('organize/preview',{action:'trash',ids:[id],revision});
   const file=preview.plan.items[0];
   if(file.digest!==current.sha256)throw Error('图片已变化，请重新加载');
   if(!confirm('移至待删除？\n来源：'+file.src+'\n目标：'+file.dst+'\n'+warnings.trash)){
    message('已取消移动');return;
   }
   message('正在移动并校验，请稍候…');
   const result=await api('organize/confirm',{token:preview.token});
   dirty=true;
   if(result.errors.length){
    current=null;
    throw Error(result.errors[0]+' 请退出并检查文件整理记录。');
   }
   revision=result.revision;
   discard(id);filteredOut.delete(id);ids.splice(index,1);current=null;
   if(!ids.length)return ()=>{dialog.close();toast('已移至待删除，可在文件整理记录中撤销')};
   return ()=>display(Math.min(index,ids.length-1),'已移至待删除，可在文件整理记录中撤销');
  });
 }
 auto.onchange=()=>{
  const value=auto.checked;
  save(async()=>{
   try{await api('review/options',{autoNext:value})}
   catch(error){auto.checked=!value;throw error}
   message(value?'已开启自动下一张':'已关闭自动下一张');
  });
 };
 choice.onchange=()=>{choice.blur();message('按 P 确认所选分类')};
 $('singlePrev').onclick=()=>display(index-1);
 $('singleNext').onclick=()=>display(index+1);
 $('singleYes').onclick=()=>decide(true);
 $('singleNo').onclick=()=>decide(false);
 $('singleTrash').onclick=trash;
 $('singleClose').onclick=()=>dialog.close();
 dialog.oncancel=e=>{if(saving)e.preventDefault()};
 // Disabling the focused button during a save can move focus to document.body.
 function shortcutKey(e){
  if(!dialog.open||e.defaultPrevented||e.isComposing||e.ctrlKey||e.altKey||e.metaKey||e.shiftKey||e.target===choice)return;
  const key=e.key.toLowerCase();
  if(!['p','q','delete','arrowleft','arrowright'].includes(key))return;
  e.preventDefault();
  if(e.repeat||saving)return;
  if(key==='arrowleft'||key==='arrowright')display(index+(key==='arrowleft'?-1:1));
  else if(key==='delete')trash();
  else decide(key==='p');
 }
 document.addEventListener('keydown',shortcutKey);
 dialog.onclose=async()=>{
  document.removeEventListener('keydown',shortcutKey);
  generation++;
  for(const id of cache.keys())discard(id);
  dialog.remove();
  if(state!==origin)return;
  if(!dirty&&index<0)return;
  focus=ids[index]||null;
  // A reviewed item may no longer belong to the live status/category filter.
  let position=index;
  for(let i=0;i<index;i++)if(filteredOut.has(ids[i]))position--;
  filter.page=Math.max(0,Math.floor(position/scope.pageSize));
  if(dirty||filter.page!==origin.page)await refresh();
  else await show(focus);
  $('grid').querySelector('.focus')?.scrollIntoView({block:'nearest'});
 };
 controls();
 dialog.showModal();
 try{
  const queue=await api('list',{...scope,reviewQueue:true});
  if(!dialog.open)return;
  if(queue.revision!==revision||!queue.ids.includes(first))throw Error('图库已变化，请退出并刷新');
  ids=queue.ids;auto.checked=queue.autoNext;
  await display(ids.indexOf(first));
 }catch(error){
  if(dialog.open){picture.replaceChildren('暂时无法开始审核');message(error.message,true)}
 }
};
