'use strict';

// Keep the filter order fixed, even when a decision removes an item from it.
$('singleStart').onclick=async()=>{
 if(busy||starting||loadingPage||!focus||$('single'))return;
 clearTimeout(searchTimer);
 const origin=state,first=focus,scope={...filter};
 const dialog=$('singleTemplate').content.firstElementChild.cloneNode(true);
 document.body.append(dialog);
 const picture=$('singlePicture'),auto=$('singleAuto'),size=$('singleBatch');
 const existing=$('singleExisting'),custom=$('singleCustom');
 const known=new Map(),roles=new Set(),stored=new Set();
 const tagKey=name=>name.trim().toLowerCase();
 const cache=new Map(),pending=new Map(),writing=new Set(),moved=new Set(),filteredOut=new Set();
 let ids=[],index=-1,revision=origin.revision,current=null,dirty=false;
 let generation=0,limit=10,sessionKey=null,selectedTags=new Set(),flight=null,problem='',closing=false;
 let preferences=null,previewOpen=false;
 function unsaved(e){if(pending.size||flight){e.preventDefault();e.returnValue=true}}
 window.addEventListener('beforeunload',unsaved);
 function message(text,error=false){
  $('singleMessage').textContent=text;
  $('singleMessage').classList.toggle('error',error);
 }
 function controls(){
  const locked=closing||!current||writing.has(current.version)||moved.has(current.version);
  $('singleClose').disabled=closing;
  $('singlePrev').disabled=closing||index<=0;
  $('singleNext').disabled=closing||index<0||index>=ids.length-1;
  auto.disabled=size.disabled=closing||!!preferences||!ids.length;
  $('singleSave').disabled=closing||!!flight||!pending.size;
  $('singleDiscard').hidden=!problem||!pending.size||!!flight;
  $('singleTrash').disabled=locked;
  const marked=pending.get(current?.version)?.trash;
  $('singleTrash').lastChild.textContent=marked?' 取消待删除':' 移至待删除';
  $('singleAll').disabled=locked||marked||!current.aiTags.length;
  $('singleYes').disabled=$('singleNo').disabled=locked||marked||!selectedTags.size;
  for(const b of $('singleTags').children)b.disabled=locked||marked;
  for(const field of $('singleAdd').querySelectorAll('input,button,select'))field.disabled=locked||marked;
  if(!known.size)existing.disabled=true;
  if(existing.options.length)existing.options[0].textContent=known.size?'选择已有标签…':'暂无已有标签，请在下方新建';
  const counter=$('singlePending');
  counter.textContent=(problem?problem+' · ':'')+(flight?'保存中 · ':'')+'待保存 '+pending.size+' / '+limit+' 张';
  counter.classList.toggle('error',!!problem);
 }
 function renderTags(){
  if(!current)return;
  const entry=pending.get(current.version),box=$('singleTags');
  box.replaceChildren();
  const items=current.aiTags;
  $('singleAll').textContent=selectedTags.size===items.length&&items.length?'取消全选':'全选';
  for(const tag of items){
   const value=entry?.votes[tag.id]??tag.present;
   const active=selectedTags.has(tag.id);
   const verdict=value==null?'':value?' · 已确认':' · 已否认';
   const b=button((active?'✓ ':'')+tag.name+verdict,()=>{
    if(active)selectedTags.delete(tag.id);else selectedTags.add(tag.id);
    renderTags();
   });
   b.setAttribute('aria-pressed',String(active));
   box.append(b);
  }
  if(!items.length)box.textContent='暂无 AI 标签，可在下方直接添加。';
  const extra=current.tags.filter(t=>!items.some(a=>a.id===t.id)).map(t=>t.name);
  $('singleOther').textContent=extra.length?'手动标签 · 已确认 · '+extra.join('、'):'';
  const additions=$('singleAdded');
  additions.replaceChildren();
  for(const name of entry?.add||[]){
   const chip=button(name+' · 已确认 ×',()=>{
    entry.add=entry.add.filter(n=>n!==name);
    if(!stored.has(tagKey(name))&&![...pending.values()].some(e=>e.add?.includes(name))){
     known.delete(tagKey(name));
     Array.from(existing.options).find(o=>o.value===name)?.remove();
    }
    update(current,entry,false,'已取消添加「'+name+'」');
   },'chip');
   chip.title='取消本次添加';
   additions.append(chip);
  }
  $('singleStatus').textContent=entry?.trash?'待移动 · 再按 Delete 可取消':
   '分类状态 · '+reviewStatus(current)+'　'+current.width+' × '+current.height;
  controls();
 }
 function rememberTag(name,persisted=false){
  const key=tagKey(name);
  if(persisted)stored.add(key);
  if(known.has(key)||roles.has(key))return;
  known.set(key,name);
  existing.add(new Option(name,name));
 }
 function addTag(value){
  if(!current||closing||writing.has(current.version)||moved.has(current.version))return;
  const {version,sha256}=current;
  const entry=pending.get(version)||{version,sha256,votes:{}};
  if(entry.trash)return;
  const key=tagKey(value),name=known.get(key)||value.trim();
  if(!name||Array.from(name).length>40||/[\x00-\x1f]/.test(name)){
   message('标签名称请填写 1 至 40 个字符',true);return;
  }
  if(roles.has(key)){message('角色标签请在角色分组中管理',true);return}
  // Judge the empty state before inserting the first manual label. Leave
  // images with outstanding AI suggestions in place for separate review.
  const empty=!current.aiTags.length&&!current.tags.length&&!entry.add?.length;
  const suggested=current.aiTags.find(t=>tagKey(t.name)===key);
  if(suggested){
   const verdict=entry.votes[suggested.id]??suggested.present;
   if(verdict!==0&&verdict!==false){
    message('这个标签已在 AI 标签中');return;
   }
   entry.votes[suggested.id]=true;
  }else{
   entry.add??=[];
   if(current.tags.some(t=>tagKey(t.name)===key)||entry.add.some(n=>tagKey(n)===key)){
    message('当前图片已有这个标签');return;
   }
   if(entry.add.length>=20){message('每张图一次最多补充 20 个标签',true);return}
   entry.add.push(name);
   rememberTag(name);
  }
  custom.value='';custom.blur();
  update(current,entry,empty&&auto.checked,'已确认手动标签「'+name+'」');
 }
 existing.onchange=()=>{
  const name=existing.value;
  existing.value='';existing.blur();
  if(name)addTag(name);
 };
 $('singleAddButton').onclick=()=>addTag(custom.value);
 custom.onkeydown=e=>{
  if(e.isComposing)return;
  if(e.key==='Enter'){e.preventDefault();if(!e.repeat)addTag(custom.value)}
  if(e.key==='Escape'){e.preventDefault();custom.value='';custom.blur()}
 };
 function mergeTags(row,added){
  for(const t of added)if(!row.tags.some(old=>old.id===t.id))row.tags.push(t);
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
    if(entry.added)mergeTags(row,entry.added);
    for(const t of row.aiTags)if(entry.saved&&t.id in entry.saved)t.present=entry.saved[t.id];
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
  custom.value='';$('singleAdded').replaceChildren();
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
   for(const field of ['singleName','singleStatus','singleClass','singleTags','singleOther'])$(field).textContent='';
   message(item?.error?.message||'请退出后刷新图库',true);
   return;
  }
  current=item.row;
  dialog.querySelector('.single-info').scrollTop=0;
  picture.replaceChildren(item.img);
  $('singleName').textContent=current.name;
  $('singleClass').textContent='主分类 · '+(classes[current.category]||'未分类');
  if(current.candidate&&current.candidate!==current.category)
   $('singleClass').append(el('small','　AI 建议 · '+classes[current.candidate]));
  const votes=pending.get(id)?.votes||{};
  selectedTags=new Set(current.aiTags.filter(t=>t.present==null&&votes[t.id]==null).map(t=>t.id));
  renderTags();
  message(note||'判定只影响所选标签，主分类保持不变。');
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
 function savedTags(entry,added){
  for(const t of added)rememberTag(t.name,true);
  const cached=cache.get(entry.version);
  if(cached){
   if(cached.row)mergeTags(cached.row,added);
   else cached.added=added;
   // A prefetch can still hold the read snapshot from before this commit.
   if(!cached.row)cached.saved={...cached.saved,...entry.votes};
   else for(const t of cached.row.aiTags)if(t.id in entry.votes)t.present=entry.votes[t.id];
  }
  if(scope.tag&&String(scope.tag) in entry.votes){
   if(entry.votes[scope.tag])filteredOut.delete(entry.version);else filteredOut.add(entry.version);
  }
  entry.votes={};
  entry.add=[];
  if(!entry.trash)pending.delete(entry.version);
 }
 async function submit(entries){
  const labels=entries.filter(e=>Object.keys(e.votes).length||e.add?.length);
  const trash=entries.filter(e=>e.trash);
  if(labels.length){
   const result=await api('review/tags',{revision,session:sessionKey,entries:labels});
   revision=result.revision;sessionKey=result.session;dirty=true;
   for(const entry of labels)savedTags(entry,result.added?.[entry.version]||[]);
  }
  if(!trash.length)return;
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
   for(const field of ['singleName','singleClass','singleStatus','singleTags','singleOther'])$(field).textContent='';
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
 function flush(){
  if(flight||!pending.size)return flight;
  const entries=[...pending.values()].slice(0,limit);
  for(const e of entries)writing.add(e.version);
  problem='';
  flight=submit(entries).catch(error=>{
   dirty=true;problem=error.message;
  }).finally(()=>{
   writing.clear();flight=null;
   if(current)renderTags();else controls();
   if(!problem&&!closing&&pending.size>=limit)flush();
  });
  controls();
  return flight;
 }
 function update(row,entry,advance,note){
  if(entry.trash||entry.add?.length||Object.keys(entry.votes).length)pending.set(row.version,entry);
  else pending.delete(row.version);
  if(advance&&index+1<ids.length)display(index+1,note);
  else{renderTags();message(note+(index===ids.length-1?' · 已到最后一张':''))}
  if(!problem&&pending.size>=limit)flush();
 }
 function decide(yes){
  if(!current||closing||writing.has(current.version))return;
  const {version,sha256}=current;
  const entry=pending.get(version)||{version,sha256,votes:{}};
  if(entry.trash)return;
  if(!selectedTags.size){
   if(yes&&(entry.add?.length||current.tags.some(t=>t.manual))){
    message('手动标签已确认，无需重复提交');return;
   }
   if(!current.aiTags.length){
    message('请在右侧选择已有标签或添加新标签，添加即确认');return;
   }
   message('请先选择要审核的 AI 标签',true);return;
  }
  for(const id of selectedTags)entry.votes[id]=yes;
  update(current,entry,auto.checked,(yes?'确认':'否认')+' '+selectedTags.size+' 个标签');
 }
 function trash(){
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
  preferences=api('review/options',{autoNext:value,batchSize:n}).then(()=>{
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
  selectedTags=selectedTags.size===current.aiTags.length?new Set():new Set(current.aiTags.map(t=>t.id));
  renderTags();
 };
 $('singleSave').onclick=flush;
 $('singleDiscard').onclick=()=>{
  if(!flight&&confirm('放弃本轮尚未保存的判定并退出？已经保存的批次不会撤销。')){
   pending.clear();dialog.close();
  }
 };
 async function finish(){
  if(closing||previewOpen)return;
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
 dialog.oncancel=e=>{e.preventDefault();finish()};
 // Disabling the focused button during a save can move focus to document.body.
 function shortcutKey(e){
  if(!dialog.open||previewOpen||e.defaultPrevented||e.isComposing||e.ctrlKey||e.altKey||e.metaKey||e.shiftKey||
     e.target===size||e.target===custom||e.target===existing)return;
  const key=e.key.toLowerCase();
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
  ids=queue.ids;auto.checked=savedAuto=queue.autoNext;size.value=limit=queue.batchSize;
  existing.add(new Option('选择已有标签…',''));
  for(const id of queue.roleTags)if(origin.tags[id])roles.add(tagKey(origin.tags[id]));
  const collator=new Intl.Collator('zh-CN');
  for(const name of Object.values(origin.tags).sort(collator.compare))rememberTag(name,true);
  await display(ids.indexOf(first));
 }catch(error){
  if(dialog.open){picture.replaceChildren('暂时无法开始审核');message(error.message,true)}
 }
};
