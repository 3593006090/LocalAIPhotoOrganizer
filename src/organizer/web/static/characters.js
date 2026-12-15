'use strict';
let ocMode='strict',ocData,ocTicket=0;
function ocBox(title){
 releaseDuplicatePhotos();
 return modal(title);
}
function ocTile(v,title,caption,open){
 const tile=button('',open,'oc-item');
 if(v)tile.append(photo(v));
 tile.append(el('b',title),el('small',caption));
 return tile;
}
async function openCharacters(){
 const ticket=++ocTicket;
 const d=ocBox('OC 角色分组');
 d.append(el('p','正在本机整理 Furry 候选，首次加载可能需要一点时间…'));
 const result=await api('oc/list',{mode:ocMode});
 if(ticket!==ocTicket||!$('modal').open)return;
 ocData=result;
 ocList();
}
function ocList(){
 const d=ocBox('OC 角色分组'),data=ocData;
 const mode=el('select'),line=el('div',null,'oc-controls');
 options(mode,{strict:'严格 · 减少误合并',normal:'标准 · 更多候选',wide:'宽松 · 需仔细核对'});
 mode.value=ocMode;mode.onchange=()=>{ocMode=mode.value;openCharacters()};
 line.append(mode,button('重新分组',openCharacters));
 d.append(line,el('p','Furry 图片 '+data.total+' 张 · 候选 '+data.candidates.length+' 组 · 已保存 '+data.groups.length+' 组'),
  el('small','根据画面相似度提出建议。候选不代表同一角色，只有你确认后才写入角色标签。'));
 if(data.unavailable)d.append(el('p',data.unavailable+' 张缺少可用特征，已跳过。未分析的图片请先运行“AI 打标签”。'));
 if(!data.total)d.append(el('p','还没有符合条件的图片。请先运行“AI 打标签”，也可以在审核页给图片添加 Furry 标签。'));
 const bar=el('div',null,'oc-controls');
 if(data.loose.length)bar.append(button('未分组 ('+data.loose.length+')',()=>ocMembers({ids:data.loose,name:'未分组'})));
 if(data.excluded.length)bar.append(button('已排除 ('+data.excluded.length+')',()=>ocMembers({ids:data.excluded,name:'已排除',excluded:true})));
 const all=Object.keys(data.names).map(Number).filter(v=>!data.excluded.includes(v));
 if(all.length)bar.append(button('手动选图建组',()=>ocMembers({ids:all,name:'手动选图'})));
 d.append(bar);
 for(const [label,list] of [['我的角色',data.groups],['待核对的候选',data.candidates]]){
  if(!list.length)continue;
  const grid=el('div',null,'oc-grid');
  d.append(el('h3',label),grid);
  let offset=0;
  const more=button('加载更多',render);
  function render(){
   for(const group of list.slice(offset,offset+12)){
    offset++;
    const name=group.name||'候选 '+offset;
    const caption=group.ids.length+' 张 · '+(group.id?(group.confirmed?'已确认':'草稿'):'不同文件内容 '+group.distinct+' 份');
    grid.append(ocTile(group.representative,name,caption,()=>ocMembers({...group,name})));
   }
   more.hidden=offset>=list.length;
  }
  render();d.append(more);
 }
}
async function ocChange(action,group,ids,extra,message){
 if(!confirm(message+'\n仅修改本地分组和标签，不移动或删除图片。'))return;
 await api('oc/change',{action,ids,group:group.id,revision:ocData.revision,...extra});
 selected.clear();filter.tag='';await refresh();await openCharacters();
}
function ocMembers(group,chosen=new Set(),page=0){
 const d=ocBox(group.name),grid=el('div',null,'oc-grid');
 const ids=group.ids,existing=!!group.id,others=ocData.groups.filter(g=>g.id!==group.id);
 const controls=el('div',null,'oc-controls'),counter=el('b');
 const limit=12,slice=ids.slice(page*limit,page*limit+limit);
 const rep=group.representative;
 const update=()=>counter.textContent='已选 '+chosen.size+' / '+ids.length+' 张';
 const redraw=()=>ocMembers(group,chosen,page);
 function picked(){
  if(!chosen.size)throw Error('请先勾选图片');
  return [...chosen];
 }
 function nameFor(text,initial=''){
  const name=prompt(text,initial)?.trim();
  return name||null;
 }
 function create(action,confirmNow){
  const versions=picked(),name=nameFor('请输入角色分组名');
  if(name)return ocChange(action,group,versions,{name,confirm:confirmNow},
     (action==='split'?'拆出':'使用')+versions.length+' 张图片建立「'+name+'」'+(confirmNow?'，确认身份并保存同名标签和参考样本？':'，保存为草稿？'));
 }
 controls.append(button('‹ 全部分组',ocList),button('全选本页',()=>{slice.forEach(v=>chosen.add(v));redraw()}),
 button('清空选择',()=>{chosen.clear();redraw()}),counter);update();
 d.append(controls);
 if(group.hidden)d.append(el('p','还有 '+group.hidden+' 张暂不可见，可能已忽略、版本已变或 Furry 标签被移除。'));
 if(existing)d.append(el('p',group.confirmed?'已确认 · ★ 标记的图片将用于推荐相似新图。':'草稿 · 尚未写入角色标签。'));
 if(!existing&&!group.excluded)d.append(el('p','先勾选同一角色的图片。一个画面可加入多个已保存分组。'));
 for(const v of slice){
  const card=el('label',null,'oc-item'),box=el('input');
  box.type='checkbox';box.checked=chosen.has(v);box.onchange=()=>{if(box.checked)chosen.add(v);else chosen.delete(v);update()};
  card.append(photo(v),box,document.createTextNode(ocData.names[v]));
  if(v===rep)card.append(el('small','组内代表图'));
  if(group.references?.includes(v))card.append(el('small','★ 已确认参考图'));
  const hint=ocData.suggestions[v];
  if(hint){
   const match=ocData.groups.find(g=>g.id===hint[0]);
   if(match)card.append(el('small','可能是 '+match.name+' · 相似度 '+hint[1]));
  }
  grid.append(card);
 }
 d.append(grid);
 if(page)d.append(button('上一页',()=>ocMembers(group,chosen,page-1)));
 if((page+1)*limit<ids.length)d.append(button('下一页',()=>ocMembers(group,chosen,page+1)));
 const actions=el('div',null,'oc-controls');d.append(actions);
 if(group.excluded){
  actions.append(button('恢复候选',()=>ocChange('restore',group,picked(),{},'恢复所选图片的聚类资格？')));return;
 }
 if(existing){
  if(!group.confirmed)actions.append(button('确认分组',()=>ocChange('confirm',group,[],{},'确认全组 '+ids.length+' 张为「'+group.name+'」并保存标签及参考样本？'),'primary'));
  else actions.append(button('设为参考图',()=>ocChange('references',group,picked(),{},'使用所选图片替换本组参考样本？'),'primary'));
  actions.append(button('改名',()=>{const name=nameFor('新的角色名',group.name);if(name)return ocChange('rename',group,[],{name},'改名为「'+name+'」？')}),
   button('拆出新组',()=>create('split',false)),
   button('移出本组',()=>ocChange('remove',group,picked(),{},'从本组移出所选图片并解除对应角色标签？')),
   button('解散分组',()=>ocChange('dissolve',group,[],{},'解除整个分组、参考样本及对应角色标签，包括临时不可见的成员？')));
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
  d.append(row);
 }
}
$('characters').onclick=openCharacters;
