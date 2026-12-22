'use strict';
let ocMode='strict',ocData,ocTicket=0;
function ocBox(title){
 releaseDuplicatePhotos();
 return modal(title);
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
 const data=ocData,d=ocBox('OC 角色分组');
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
 panel.append(results);
 function render(){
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
