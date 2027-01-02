'use strict';
let ocMode='strict',ocData,ocTicket=0;
function ocBox(title){
 releaseDuplicatePhotos();
 return modal(title);
}
function ocWorkspace(active){
 const body=ocBox('OC 角色分组'),bar=el('div',null,'oc-switch');
 bar.setAttribute('role','group');bar.setAttribute('aria-label','分组工具');
 for(const [id,label,symbol,open] of [
  ['library','分组管理','grid',openCharacters],
  ['art','找同一角色','spark',openIllustrations],
  ['photo','找同一人物','person',openPeople]
 ]){
  const tab=button(label,()=>{
   if(id===active)return;
   const current=body.querySelector('.subject-search');
   if(current?.dataset.dirty&&!confirm('切换后将丢弃未保存的核对结果，继续吗？'))return;
   current?.dispatchEvent(new Event('leave'));
   open();
  });
  tab.setAttribute('aria-pressed',id===active);
  tab.prepend(icon(symbol));bar.append(tab);
 }
 bar.append(el('span','图库已选 '+selected.size+' 张'));
 body.append(bar);
 return body;
}
function onLeave(panel,cleanup){
 function leave(){
  $('modal').removeEventListener('close',leave);
  panel.removeEventListener('leave',leave);
  cleanup();
 }
 panel.addEventListener('leave',leave);
 $('modal').addEventListener('close',leave);
}
function openCharacters(){
 return perform('加载角色分组',loadCharacters);
}
async function loadCharacters(){
 const ticket=++ocTicket;
 const result=await api('oc/list',{mode:ocMode});
 if(ticket!==ocTicket)return;
 ocData=result;
 ocList();
}
function ocList(view='all',query='',count=12){
 const data=ocData,d=ocWorkspace('library');
 const shell=el('div',null,'oc-shell'),rail=el('nav'),panel=el('div',null,'oc-panel');
 rail.setAttribute('aria-label','角色库');
 shell.append(rail,panel);d.append(shell);
 const excluded=new Set(data.excluded);
 const all=Object.keys(data.names).map(Number).filter(v=>!excluded.has(v));
 const manual=button('手动选图建组',()=>open({ids:all,name:'手动选图'}),'primary');
 manual.prepend(icon('person'));manual.disabled=!all.length;
 rail.append(manual);
 const groups=data.groups,candidates=data.candidates;
 const tabs=[];
 function open(group){
  const scroll=$('modal').scrollTop;
  ocMembers(group,()=>{
   ocList(view,search.value,count);
   $('modal').scrollTop=scroll;
  });
 }
 for(const [key,title,symbol,total] of [
  ['all','全部分组','grid',groups.length+candidates.length],
  ['saved','我的角色','person',groups.length],
  ['draft','草稿','clock',groups.filter(g=>!g.confirmed).length],
  ['pending','待核对','spark',candidates.length]
 ]){
  const tab=button(title,()=>{view=key;count=12;render()});
  tab.prepend(icon(symbol));tab.append(el('span',total,'count'));
  tabs.push([key,tab]);rail.append(tab);
 }
 rail.append(el('h3','图片'));
 for(const [name,ids,symbol] of [['未分组',data.loose,'gallery'],['已排除',data.excluded,'hidden']]){
  const b=button(name,()=>open({name,ids,excluded:ids===data.excluded}));
  b.prepend(icon(symbol));b.append(el('span',ids.length,'count'));b.disabled=!ids.length;rail.append(b);
 }
 const tools=el('div',null,'oc-controls'),search=el('input'),mode=el('select');
 search.type='search';search.placeholder='搜索角色名或文件名';search.setAttribute('aria-label',search.placeholder);
 search.oninput=()=>{count=12;render()};
 search.value=query;
 options(mode,{strict:'严格 · 减少误合并',normal:'标准 · 更多候选',wide:'宽松 · 需仔细核对'});
 mode.setAttribute('aria-label','聚类范围');
 mode.value=ocMode;mode.onchange=()=>{ocMode=mode.value;openCharacters()};
 const reload=button('重新分组',openCharacters);reload.prepend(icon('refresh'));
 tools.append(search,mode,reload);
 const results=el('div');
 panel.append(tools,el('p','Furry 图片 '+data.total+' 张 · 候选 '+candidates.length+' 组 · 已保存 '+groups.length+' 组','oc-summary'));
 if(data.unavailable)panel.append(el('p',data.unavailable+' 张缺少可用特征，已跳过。请先运行 AI 识别。'));
 const savedAlbums=el('section',null,'oc-saved');
 panel.append(savedAlbums,results);
 api('subjects',{action:'albums'}).then(({albums})=>{
  if(!panel.isConnected)return;
  for(const [id,a] of Object.entries(albums)){
   const item=button(a.name+' · '+a.body.members.length+' 张',()=>{
    $('modal').close();filter.subjectIds=[id];reset();
   });
   item.prepend(icon('gallery'));savedAlbums.append(item);
  }
  if(savedAlbums.childElementCount)savedAlbums.prepend(el('strong','插画相册'));
 }).catch(()=>{savedAlbums.textContent='插画相册暂时不可用'});
 function render(){
  savedAlbums.hidden=!['all','saved'].includes(view)||!!search.value;
  results.replaceChildren();
  for(const [key,tab] of tabs)tab.setAttribute('aria-pressed',key===view);
  const term=search.value.trim().toLowerCase();
  for(const [saved,list] of [[true,groups],[false,candidates]]){
   if(saved?view==='pending':['saved','draft'].includes(view))continue;
   const grid=el('div',null,'oc-grid oc-albums');
   let matches=0;
   list.forEach((group,i)=>{
    if(view==='draft'&&group.confirmed)return;
    const name=group.name||'候选 '+(i+1);
    if(term&&!name.toLowerCase().includes(term)&&!group.ids.some(v=>data.names[v]?.toLowerCase().includes(term)))return;
    if(++matches>count)return;
    const tile=button('',()=>open({...group,name}),'oc-item');
    const cover=el('div',null,'oc-cover'),status=group.confirmed?'已确认':saved?'草稿':'待核对';
    const rep=group.representative;
    if(rep)cover.append(photo(rep));
    for(const v of group.ids){
     if(cover.childElementCount>=3)break;
     if(v!==rep)cover.append(photo(v));
    }
    if(!rep)cover.append(el('small','暂无可见图片'));
    const meta=el('div',null,'oc-meta');
    meta.append(el('b',name),el('span',status,group.confirmed?'oc-ok':'oc-wait'));
    const detail=saved?'参考图 '+group.references.length+' 张':'不同文件内容 '+group.distinct+' 份';
    tile.append(cover,meta,el('small',group.ids.length+' 张 · '+detail));grid.append(tile);
   });
   if(!matches)continue;
   results.append(el('h3',(saved?'我的角色':'待核对的候选')+' · '+matches));
   if(!saved)results.append(el('small','按画面相似度推荐。选出同一角色的图片，确认后才写入标签。'));
   results.append(grid);
   if(matches>count)results.append(button('加载更多',()=>{count+=12;render()}));
  }
  if(results.childElementCount)return;
  const empty=el('div',null,'oc-empty');
  empty.append(icon('person'),el('h3',term?'没有匹配的分组':!all.length?'暂无可分组图片':'此分区暂无分组'));
  if(term)empty.append(button('清空搜索',()=>{search.value='';render()}));
  else empty.append(el('p',all.length?'可手动选图建组，或调整聚类范围查看候选。':excluded.size?'可从「已排除」中恢复候选。':'先运行 AI 识别，确保图片带有 Furry 标签和可用的视觉特征。'));
  results.append(empty);
 }
 render();
}
async function ocChange(action,group,ids,extra,message){
 if(!ids)return;
 if(!confirm(message+'\n仅修改本地分组和标签，不移动或删除图片。'))return;
 return perform('保存角色分组',async stage=>{
  await api('oc/change',{action,ids,group:group.id,revision:ocData.revision,...extra});
  stage('刷新角色分组','分组已保存');
  selected.clear();filter.tag='';await refresh();await loadCharacters();
 },'分组已更新');
}
function ocMembers(group,back,chosen=new Set(),page=0){
 const d=ocBox(group.name),grid=el('div',null,'oc-grid');
 const ids=group.ids,existing=!!group.id,others=ocData.groups.filter(g=>g.id!==group.id);
 const controls=el('div',null,'oc-controls'),counter=el('b');
 const limit=12,slice=ids.slice(page*limit,page*limit+limit);
 const rep=group.representative;
 const update=()=>counter.textContent='已选 '+chosen.size+' / '+ids.length+' 张';
 const redraw=()=>ocMembers(group,back,chosen,page);
 function picked(){
  if(!chosen.size){toast('请先勾选图片','error');return null}
  return [...chosen];
 }
 function nameFor(text,initial=''){
  const name=prompt(text,initial)?.trim();
  return name||null;
 }
 function create(action,confirmNow){
  const versions=picked();if(!versions)return;
  const name=nameFor('请输入角色分组名');
  if(name)return ocChange(action,group,versions,{name,confirm:confirmNow},
     (action==='split'?'拆出':'使用')+versions.length+' 张图片建立「'+name+'」'+(confirmNow?'，确认身份并保存同名标签和参考样本？':'，保存为草稿？'));
 }
 controls.append(button('‹ 全部分组',back),button('全选本页',()=>{slice.forEach(v=>chosen.add(v));redraw()}),
 button('清空选择',()=>{chosen.clear();redraw()}),counter);update();
 const shell=el('div',null,'oc-shell oc-review'),panel=el('div'),side=el('div',null,'oc-side');
 shell.append(panel,side);d.append(shell);panel.append(controls);
 if(group.hidden)panel.append(el('p','还有 '+group.hidden+' 张暂不可见，可能已忽略、版本已变或 Furry 标签被移除。'));
 if(existing)panel.append(el('p',group.confirmed?'已确认 · ★ 标记的图片将用于推荐相似新图。':'草稿 · 尚未写入角色标签。'));
 if(!existing&&!group.excluded)panel.append(el('p','先勾选同一角色的图片。一个画面可加入多个已保存分组。'));
 for(const v of slice){
  const card=el('div',null,'oc-item'),label=el('label'),box=el('input');
  box.type='checkbox';box.checked=chosen.has(v);box.onchange=()=>{if(box.checked)chosen.add(v);else chosen.delete(v);update()};
  const zoom=button('',()=>{
   const preview=el('dialog',null,'oc-large');
   preview.setAttribute('aria-label','图片预览');
   preview.append(photo(v,true),el('p',ocData.names[v]),button('关闭预览',()=>preview.close()));
   preview.onclose=()=>preview.remove();
   document.body.append(preview);preview.showModal();
  },'oc-zoom');
  zoom.append(icon('focus'));zoom.setAttribute('aria-label','放大预览 '+ocData.names[v]);
  label.append(photo(v),box,el('span',ocData.names[v]));card.append(label,zoom);
  if(v===rep)card.append(el('small','组内代表图'));
  if(group.references?.includes(v))card.append(el('small','★ 已确认参考图'));
  const hint=ocData.suggestions[v];
  if(hint){
   const match=ocData.groups.find(g=>g.id===hint[0]);
   if(match)card.append(el('small','可能是 '+match.name+' · 相似度 '+hint[1]));
  }
  grid.append(card);
 }
 panel.append(grid);
 if(ids.length>limit)panel.append(el('small','第 '+(page+1)+' / '+Math.ceil(ids.length/limit)+' 页 '));
 if(page)panel.append(button('上一页',()=>ocMembers(group,back,chosen,page-1)));
 if((page+1)*limit<ids.length)panel.append(button('下一页',()=>ocMembers(group,back,chosen,page+1)));
 const actions=el('div',null,'oc-controls');side.append(actions);
 actions.append(el('b',existing?'管理角色':group.excluded?'恢复图片':'整理所选图片'));
 if(group.excluded){
  actions.append(button('恢复候选',()=>ocChange('restore',group,picked(),{},'恢复所选图片的聚类资格？')));return;
 }
 if(existing){
  if(!group.confirmed)actions.append(button('确认分组',()=>ocChange('confirm',group,[],{},'确认全组 '+ids.length+' 张为「'+group.name+'」并保存标签及参考样本？'),'primary'));
  else actions.append(button('设为参考图',()=>ocChange('references',group,picked(),{},'使用所选图片替换本组参考样本？'),'primary'));
  actions.append(button('改名',()=>{const name=nameFor('新的角色名',group.name);if(name)return ocChange('rename',group,[],{name},'改名为「'+name+'」？')}),
   button('拆出新组',()=>create('split',false)),
   button('移出本组',()=>ocChange('remove',group,picked(),{},'从本组移出所选图片并解除对应角色标签？')),
   button('解散分组',()=>ocChange('dissolve',group,[],{},'解除整个分组、参考样本及对应角色标签，包括临时不可见的成员？'),'danger'));
 }else{
  actions.append(button('确认并命名',()=>create('create',true),'primary'),button('保存草稿',()=>create('create',false)),
   button('排除误图',()=>ocChange('exclude',group,picked(),{},'排除所选未分组图片，不再参与角色聚类？')));
 }
 if(others.length){
  const row=el('div',null,'oc-controls'),target=el('select');
  options(target,Object.fromEntries(others.map(g=>[g.id,g.name+(g.confirmed?'（已确认）':'（草稿）')])),'选择目标组');
  row.append(target,button('选中图片加入该组',()=>{
   if(!target.value)return alert('请选择目标组');
   return ocChange('add',{id:+target.value},picked(),{},'加入「'+target.selectedOptions[0].text+'」？已确认的目标组将为图片添加角色标签。');
  }));
  if(existing)row.append(button('整组合并',()=>{
   if(!target.value)return alert('请选择目标组');
   return ocChange('merge',group,[],{target:+target.value},'将「'+group.name+'」全部成员合并到「'+target.selectedOptions[0].text+'」，移除原组及原角色标签？');
  }));
  side.append(row);
 }
}
$('characters').onclick=openCharacters;

function subjectTypes(){
 const panel=el('details'),ai=el('input'),types={};
 ai.type='checkbox';
 const label=el('label','允许使用 AI 标签建议');label.prepend(ai);
 panel.append(el('summary','按标签限定类型（可选，未映射时由本次手动指定）'),label);
 for(const [id,title] of Object.entries(state.tags)){
  const row=el('label',title),select=el('select');
  options(select,{art:'插画',photo:'照片'},'不映射');
  select.onchange=()=>{if(select.value)types[id]=select.value;else delete types[id]};
  row.append(select);panel.append(row);
 }
 return {panel,value:()=>({types,allowAI:ai.checked})};
}
function openIllustrations(){
 const mapping=subjectTypes();
 const root=el('section',null,'subject-search');
 ocWorkspace('art').append(root);
 let marks={};
 const refs=Object.fromEntries([...selected].map(v=>[v,[0,0,1,1]]));
 const scope=structuredClone(filter),votes=[];
 let token,page=0,serial=0,album='',albums={},legacy=[];
 const detail=el('input');detail.type='checkbox';
 const choice=el('label','探索跨画风 · DINOv2（可选，耗时较长）');choice.prepend(detail);
 const name=el('input');name.placeholder='相册名称';name.maxLength=60;
 const draftBoxes=new Map();
 const chosenAlbums=new Set(),deep=el('input');
 deep.type='checkbox';
 const deepLabel=el('label','补查 3×3 重叠窗口（较慢）');deepLabel.prepend(deep);
 const active=()=>root.isConnected&&$('modal').open;
 let expected,requestId;
 async function assisted(){
  const albumIds=[...chosenAlbums];
  if(!albumIds.length)throw Error('先勾选要一起查找的相册');
  expected=Object.fromEntries(albumIds.map(k=>[k,albums[k].revision]));
  const p=await request('preview',{mode:'assisted',albumIds,revisions:expected,
   ...mapping.value(),art:true,filter:scope,grid:deep.checked});
  token=p.token;
  if(!active()){await request('cancel');return}
  status.textContent='所有页 · 可用 '+p.usable+' 张 · 需编码 '+p.todo+' 张（含训练） · 重复 '+p.duplicates+
   ' · 跳过 '+p.errors+' · 合绘需补框 '+p.needs+' · 冲突隔离 '+p.conflicts;
  grid.replaceChildren();
  controls.replaceChildren(button('调整选择',edit));
  if(p.usable)controls.append(button('分析所选相册',()=>run(async()=>{
   let offset=0;
   while(offset<p.total&&active()){
    const step=await request('step',{offset});
    offset=step.offset;root.dataset.errors=step.errors;
    status.textContent='本地分析 '+offset+' / '+p.total;
   }
   if(active())await reviewBatch();
  })));
 }
 async function reviewBatch(){
  const {results,notes}=await request('rank',{votes});
  if(!active())return;
  if(votes.length)root.dataset.dirty='1';else delete root.dataset.dirty;
  page=Math.min(page,Math.max(0,Math.ceil(results.length/12)-1));
  status.textContent='实验 · 未保存 · 待核对 '+results.length+' 张 · 决定 '+votes.length+' 条 · 异常 '+root.dataset.errors+
   ' · '+Object.entries(notes).map(([k,n])=>albums[k].name+'：'+(n||'独立岭排序')).join(' / ');
  controls.replaceChildren(button('撤销决定',()=>run(async()=>{
   const previous=votes.pop();requestId=null;
   try{await reviewBatch()}catch(e){if(previous)votes.push(previous);throw e}
  })),button('保存整批',()=>run(async()=>{
   requestId??=crypto.randomUUID();
   await request('save',{requestId,expected,votes});
   if(!active())return;
   delete root.dataset.dirty;grid.replaceChildren();
   status.textContent='已保存整批 · 可从任一受影响相册撤销整批';
   controls.replaceChildren(button('返回相册',openIllustrations));
  })));
  controls.append(button('取消批次',()=>run(async()=>{
   if(votes.length&&!confirm('取消后丢弃本批未保存决定，继续吗？'))return;
   await request('cancel');
   if(active())openIllustrations();
  })));
  for(const delta of [-1,1])if(page+delta>=0&&(page+delta)*12<results.length)
   controls.append(button(delta<0?'上一页':'下一页',()=>run(async()=>{page+=delta;await reviewBatch()})));
  grid.replaceChildren();
  for(const {version,hits,label} of results.slice(page*12,page*12+12)){
   const card=el('article',null,'batch-card'),stage=el('div',null,'subject-stage'),img=photo(version);
   img.draggable=false;stage.append(img);grid.append(card);
   card.append(el('strong',label),stage,button('查看大图',()=>run(async()=>{
    const blob=await api('thumb',{version,large:true});
    if(!active())return;
    const dialog=el('dialog',null,'oc-large'),large=el('img');
    large.src=URL.createObjectURL(blob);
    dialog.append(large,button('关闭预览',()=>dialog.close()));
    dialog.onclose=()=>{URL.revokeObjectURL(large.src);dialog.remove()};document.body.append(dialog);dialog.showModal();
   })));
   for(const v of votes.filter(v=>v.version===version))
    card.append(el('p',albums[v.album].name+' · '+({yes:'已确认',no:'整图不是',skip:'跳过',unsure:'不确定',region:'已排除局部'})[v.decision]));
   for(const [index,{album,box,reason,position}] of hits.entries()){
    const draftKey=album+'-'+version;
    if(draftBoxes.has(draftKey))box.splice(0,4,...draftBoxes.get(draftKey));
    const outline=el('i'),line=el('section'),color=['#075ec8','#a63263','#236043'][index%3];
    outline.style.borderColor=color;stage.append(outline);card.append(line);
    const paint=()=>outline.style.inset=[box[1],1-box[2],1-box[3],box[0]].map(x=>x*100+'%').join(' ');
    paint();
    function activate(){
     stage.querySelectorAll('i').forEach(o=>o.style.opacity=o===outline?1:.35);
     line.parentElement.querySelectorAll('section').forEach(s=>s.classList.toggle('editing',s===line));
     stage.onpointerdown=e=>{
      stage.setPointerCapture(e.pointerId);
      const bounds=stage.getBoundingClientRect();
      const point=e=>[(e.clientX-bounds.left)/bounds.width,(e.clientY-bounds.top)/bounds.height].map(n=>Math.max(0,Math.min(1,n)));
      const [x,y]=point(e);
      stage.onpointermove=event=>{
       const [r,b]=point(event);
       box.splice(0,4,Math.min(x,r),Math.min(y,b),Math.max(x,r),Math.max(y,b));
       draftBoxes.set(draftKey,box);
       fields.forEach((f,i)=>f.value=Math.round(box[i]*100));paint();
      };
      stage.onlostpointercapture=()=>stage.onpointermove=null;
     };
    }
    const title=button(albums[album].name+' · 改框',activate);
    title.style.color=color;line.append(title,el('small',reason+' #'+position),el('br'));
    const coordinates=el('div',null,'batch-coordinates');
    line.append(coordinates);
    const fields=['左','上','右','下'].map((side,i)=>{
     const f=el('input');f.type='number';f.min=0;f.max=100;f.value=Math.round(box[i]*100);
     f.setAttribute('aria-label',albums[album].name+side);
     f.onfocus=activate;f.onchange=()=>{box[i]=+f.value/100;draftBoxes.set(draftKey,box);paint()};
     const label=el('label',side+' %');label.append(f);coordinates.append(label);return f;
    });
    if(!index)activate();
    for(const [decision,text] of Object.entries({yes:'是',no:'整图不是',region:'排除此框',skip:'跳过',unsure:'不确定'}))
     line.append(button(text,()=>run(async()=>{
      draftBoxes.delete(draftKey);
      requestId=null;votes.push({album,version,decision,box:[...box]});
      try{await reviewBatch()}catch(e){votes.pop();throw e}
     })));
   }
  }
 }
 function saveButton(){
  controls.append(name,button('保存参考及确认结果',()=>run(async()=>{
   const r=await request('save',{name:name.value,votes});
   delete root.dataset.dirty;
   status.textContent='已保存 · 参考和明确确认的图片已加入相册';
   controls.replaceChildren(button('查看相册',()=>show([r.id])));
   grid.replaceChildren();
  })));
 }
 function show(ids){
  $('modal').close();filter.subjectIds=ids;reset();
 }
 const status=el('p'),controls=el('div'),grid=el('div',null,'subject-grid');
 controls.className='oc-actions';root.append(status,controls,grid);
 const request=(action,extra={})=>api('subjects',{action,token,...extra});
 onLeave(root,()=>{if(token)request('cancel').catch(()=>{})});
 function run(fn){
  const ticket=++serial;
  controls.inert=grid.inert=true;
  fn().catch(e=>status.textContent=e.message).finally(()=>{
   if(ticket===serial)controls.inert=grid.inert=false;
  });
 }
 function edit(){
  status.textContent='勾选 1–12 张插画作参考。拖动框选目标，或输入左、上、右、下边界百分比。';
  grid.replaceChildren();
  for(const [id,box] of Object.entries(refs)){
   const card=el('article'),img=photo(+id),stage=el('div',null,'subject-stage'),mark=el('i');
   img.draggable=false;
   stage.append(img,mark);card.append(stage);grid.append(card);
   const inputs=['左','上','右','下'].map((label,i)=>{
    const field=el('input');field.type='number';field.min=0;field.max=100;
    field.setAttribute('aria-label',label);field.onchange=()=>{box[i]=+field.value/100;paint()};
    card.append(field);return field;
   });
   function paint(){
    inputs.forEach((f,i)=>f.value=Math.round(box[i]*100));
    mark.style.inset=[box[1],1-box[2],1-box[3],box[0]].map(x=>x*100+'%').join(' ');
   }
   paint();
   const point=e=>{
    const b=stage.getBoundingClientRect();
    return [(e.clientX-b.left)/b.width,(e.clientY-b.top)/b.height].map(x=>Math.max(0,Math.min(1,x)));
   };
   stage.onpointerdown=e=>{
    stage.setPointerCapture(e.pointerId);
    const [x,y]=point(e);
    stage.onpointermove=event=>{
     const [r,b]=point(event);
     box.splice(0,4,Math.min(x,r),Math.min(y,b),Math.max(x,r),Math.max(y,b));paint();
    };
    stage.onlostpointercapture=()=>stage.onpointermove=null;
   };
   const parts=marks[id]??=[];
   if(parts.length<3)card.append(button('标记当前框为特征',()=>{
    parts.push([...box]);box.splice(0,4,0,0,1,1);edit();
   }));
   parts.forEach((part,i)=>card.append(button('编辑特征 '+(i+1),()=>{
    box.splice(0,4,...part);parts.splice(i,1);edit();
   })));
   card.append(button('移除参考',()=>{delete refs[id];delete marks[id];edit()}));
   card.append(button('整图',()=>{box.splice(0,4,0,0,1,1);paint()}));
  }
  controls.replaceChildren(button('预览当前筛选 · 所有页',()=>run(preview)));
  controls.firstChild.classList.add('primary');
  if(!Object.keys(refs).length){
   controls.replaceChildren(button('回图库选参考图',()=>$('modal').close(),'primary'));
   status.textContent='先在图库勾选 1–12 张插画，也可以从下方相册继续查找。';
  }
  const advanced=el('details');
  advanced.append(el('summary','高级设置'),choice,deepLabel);
  controls.append(advanced,mapping.panel);
  if(Object.keys(albums).length)controls.append(button('指定为插画并预览所选相册（实验）',()=>run(assisted)));
  if(filter.subjectIds?.length)controls.append(button('清除相册筛选',()=>show([])));
  for(const [id,a] of Object.entries(albums)){
   const row=el('p',a.name+' · '+a.body.members.length+' 张 ');
   const pick=el('input');pick.type='checkbox';pick.checked=chosenAlbums.has(id);
   pick.setAttribute('aria-label','一起查找 '+a.name);
   pick.onchange=()=>pick.checked?chosenAlbums.add(id):chosenAlbums.delete(id);
   row.prepend(pick);
   row.append(button('查看成员',()=>show([id])),button('继续查找',()=>{
    album=id;name.value=a.name;name.disabled=true;
    for(const id of Object.keys(refs))delete refs[id];
    Object.assign(refs,structuredClone(a.body.refs));marks=structuredClone(a.body.marks||{});delete scope.subjectIds;edit();
   }));
   if(a.undo)row.append(button('撤销上次追加',()=>run(async()=>{
    if(!confirm('若为批次保存，将撤销同批全部相册的修改。继续吗？'))return;
    await request('undo',{album:id,revision:a.revision});openIllustrations();
   })));
   controls.append(row);
  }
  for(const group of legacy)controls.append(button('导入星标 · '+group.name,()=>{
   for(const v of group.references)refs[v]=[0,0,1,1];edit();
  }));
 }
 async function preview(){
  const p=await request('preview',{...mapping.value(),refs,marks,filter:scope,detail:detail.checked,album,albumRevision:albums[album]?.revision});
  token=p.token;
  if(!root.isConnected||!$('modal').open){await request('cancel');return}
  status.textContent='请确认当前筛选均为插画 · 待分析 '+p.total+' 张 · 跳过异常 '+p.errors+' 张';
  controls.replaceChildren(button('调整参考',edit));
  grid.replaceChildren();
  if(!p.total)saveButton();
  if(p.total)controls.append(button('指定为插画并查找',()=>run(async()=>{
   let offset=0;
   while(offset<p.total){
    status.textContent='本地分析 '+offset+' / '+p.total+' · 关闭后停止';
    const step=await request('step',{offset});
    if(!root.isConnected||!$('modal').open)return;
    offset=step.offset;
    root.dataset.errors=step.errors;
    root.dataset.mode=step.detail?"DINOv2 融合":detail.checked?"增强不可用，已退回 SigLIP":"SigLIP";
   }
   await render();
  })));
 }
 async function render(){
  const {results}=await request('rank',{votes});
  const last=Math.max(0,Math.ceil(results.length/12)-1);
  page=Math.min(page,last);
  if(votes.length)root.dataset.dirty='1';else delete root.dataset.dirty;
  status.textContent=root.dataset.mode+' · 未保存 · 待核对 '+results.length+' 张 · 已确认 '+votes.filter(x=>x[2]==='yes').length+' 张 · 异常 '+root.dataset.errors;
  controls.replaceChildren(button('撤销',()=>run(async()=>{votes.pop();await render()})));
  saveButton();
  if(page)controls.append(button('上一页',()=>run(async()=>{page--;await render()})));
  if(page<last)controls.append(button('下一页',()=>run(async()=>{page++;await render()})));
  grid.replaceChildren();
  for(const [v,k] of results.slice(page*12,page*12+12)){
   const card=el('article');
   const cover=el('div',null,'oc-match'),frame=el('div');
   frame.append(photo(v));
   if(k){
    const outline=el('i');
    outline.style.inset=['','0 40% 0 0','0 0 0 40%','0 20% 40%','40% 20% 0'][k];
    frame.append(outline);
   }
   cover.append(frame,el('small',['整图','左侧','右侧','中上','中下'][k]));
   card.append(cover);
   for(const [key,label] of Object.entries({yes:'是',no:'整图不是',region:'排除此框',skip:'跳过'}))
    card.append(button(label,()=>run(async()=>{votes.push([v,k,key]);await render()})));
   grid.append(card);
  }
 }
 run(async()=>{({albums,legacy}=await request('albums'));edit()});
};

function openPeople(){
 const panel=el('div',null,'subject-search'),status=el('p'),grid=el('div',null,'subject-grid');
 ocWorkspace('photo').append(panel);
 const [version]=selected,scope=structuredClone(filter),mapping=subjectTypes();
 let key,closed=false;
 async function clear(){
  closed=true;
  if(key)await api('people',{action:'clear',token:key}).catch(()=>{});
  grid.replaceChildren();
 }
 onLeave(panel,clear);
 panel.append(status,mapping.panel,grid);
 status.textContent='请仅勾选一张有权处理的照片。点脸后分析当前筛选全部页，请先确保范围均为授权照片。人脸特征仅用于本次本地检索，关闭后清除，不备份。';
 function display(v,boxes,choose){
  const stage=el('div',null,'subject-stage');stage.append(photo(v));grid.append(stage);
  boxes.forEach(([x,y,w,h],i)=>{
   const mark=choose?button(String(i+1),()=>choose(i)):el('i');
   Object.assign(mark.style,{position:'absolute',left:x*100+'%',top:y*100+'%',width:w*100+'%',height:h*100+'%',border:'3px solid #2684ff',background:'transparent',padding:0,minWidth:0,minHeight:0,margin:0});
   stage.append(mark);
  });
 }
 if(selected.size!==1){
  panel.append(button('回图库选择一张照片',()=>$('modal').close(),'primary'));return;
 }
 const preview=photo(version);preview.className='oc-face-preview';grid.append(preview);
 const enable=button('本工程本次启用并检测参考',async()=>{
  enable.disabled=true;
  try{
   const r=await api('people',{...mapping.value(),action:'enable',version,filter:scope});key=r.token;
   if(closed)return clear();
   enable.remove();mapping.panel.remove();grid.replaceChildren();
   panel.insertBefore(button('关闭并清除本次人脸数据',()=>$('modal').close()),grid);
   status.textContent='点选目标脸 · 将分析 '+r.total+' 张照片';
   display(version,r.boxes,async face=>{
    grid.replaceChildren();
    let errors=0;
    const hits=[];
    try{
     for(let offset=0;offset<r.total&&!closed;offset+=12){
      status.textContent='正在本地分析 '+offset+' / '+r.total;
      const batch=await api('people',{action:'match',token:key,face,offset});
      hits.push(...batch.hits);errors+=batch.errors;
     }
     if(closed)return;
     status.textContent='待核对 '+hits.length+' 张 · 异常 '+errors+' 张 · 不自动确认身份';
     for(const [id,box] of hits.sort((a,b)=>b[2]-a[2]))display(id,[box]);
    }catch(e){status.textContent=e.message}
   });
  }catch(e){status.textContent=e.message;enable.disabled=false}
 });
 enable.classList.add('primary');panel.insertBefore(enable,grid);
};
