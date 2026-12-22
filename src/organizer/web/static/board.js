'use strict';
const phases={pending:'待确认',confirmed:'已确认',failed:'识别失败',skipped:'已跳过'};
const drafts=new Map();
const folderName=k=>k.startsWith('dir/')?k.slice(4):k.startsWith('saved/')?'已确认 · '+k.slice(6):
 ({missing:'待补选',failed:'识别失败',skipped:'已跳过'})[k]||'所有目录';
function boardNav(r){
 const entries=Object.entries(r.groups).map(([k,n])=>[k,folderName(k),n]);
 nav('categories','folder',[['','所有目录',r.statuses.visible],...entries]);
 options($('filterScheme'),r.schemes,'全部方案');$('filterScheme').value=filter.scheme||'';
 $('filterFlag').value=filter.flag||'';
 $('groupConfirm').hidden=!filter.folder?.startsWith('dir/')||filter.status==='hidden';
}
$('filterScheme').onchange=e=>{filter.scheme=e.target.value;reset()};
$('filterFlag').onchange=e=>{filter.flag=e.target.value;reset()};
$('groupConfirm').onclick=()=>batch(true);
function initial(row){
 const b=row.board;
 return {version:row.version,sha256:row.sha256,stamp:b.stamp,selected:[...b.selected],target:b.target,add:[]};
}
function editor(node,row,draft,change){
 const b=row.board,ev=b.evidence;
 const paint=()=>{
  node.replaceChildren(el('h3',b.scheme?b.scheme.name+' · v'+b.scheme.revision:'手动标注'),
    el('p',phases[b.state]+' · 建议 '+(b.recommended||'待补选')+(b.destination?' · 已确认 '+b.destination:'')));
  if(ev.history)node.append(el('p','历史分类 · '+ev.history+'，请核对映射'));
  if(ev.low||ev.conflict)node.append(el('b',(ev.conflict?'证据冲突':'低把握')+' · '+(ev.reasons||[]).join('、'),'risk'));
  if(ev.error)node.append(el('p',ev.error,'risk'));
  const labels=[...b.labels,...draft.add];
  const active=labels.filter(t=>t.path&&draft.selected.includes(t.name));
  const update=()=>{change(draft);paint()};
  function toggle(n){
   if(draft.selected.includes(n)){
    draft.selected=draft.selected.filter(x=>x!==n);
    if(draft.target===n)draft.target=null;
   }else{
    draft.selected.push(n);
    if(!draft.target&&labels.find(x=>x.name===n)?.path)draft.target=n;
   }
   update();
  }
  function chip(n,source){
   const on=draft.selected.includes(n);
   const btn=button((on?'✓ ':'')+n+' · '+source,()=>toggle(n),'vote');
   btn.setAttribute('aria-pressed',String(on));btn.disabled=b.state!=='pending';if(btn.disabled)btn.inert=true;node.append(btn);
  }
  node.append(el('h3','方案标签 · 分数未校准'));
  for(const t of b.labels)chip(t.name,(ev.matches.includes(t.name)?(ev.history?'历史':'AI'):'手选')+' / '+(t.path?'归档':'搜索'));
  if(!ev.matches.length)node.append(el('p','暂无 AI 标签'));
  if(ev.extras.length){
   node.append(el('h3','额外内置建议 · 主动勾选后可检索'));
   for(const n of ev.extras)chip(n,'未校准');
  }
  if(ev.votes){
   const detail=section(node,'各标签证据 · 未校准');
   const answer=v=>v?'匹配':'不匹配';
   for(const [name,v] of Object.entries(ev.votes)){
    const raw=v.score==null?'':' · 原始分 '+v.score.toFixed(2)+(v.exclude==null?'':' · 负例 '+v.exclude.toFixed(2));
    const review=v.second==null?'':' · 初判'+answer(v.first)+' · 复判'+answer(v.second);
    detail.append(el('p',name+' · '+tagModels[ev.model]+' · '+answer(v.yes)+raw+review));
   }
   if(ev.builtin?.Furry){
    const [verdict,margin]=ev.builtin.Furry;
    detail.append(el('p','Furry 独立判断 · '+({Y:'是',N:'否',U:'未判定'}[verdict])+
     (margin==null?'':' · 原始分差 '+margin.toFixed(2))));
   }
  }
  if(row.tags.some(t=>t.manual))node.append(el('p','已有人工标签 · '+row.tags.filter(t=>t.manual).map(t=>t.name).join('、')));
  if(b.state!=='pending')return;
  const dest=el('select');dest.setAttribute('aria-label','最终归档目标');dest.className='destination';
  options(dest,Object.fromEntries(active.map(t=>[t.name,t.name+' → '+t.path])),'请确认目标');
  dest.value=draft.target||'';dest.onchange=()=>{draft.target=dest.value;dest.blur();update()};
  node.append(el('h3','唯一归档目标'),dest);
  if(!dest.value)node.append(el('p',active.length?'目标已取消，请重新选择或确认推荐 '+active[0].path:'待补选 · 请添加或勾选归档标签','risk'));
  for(const t of draft.add)node.append(button(t.name+' ×',()=>{
   draft.add=draft.add.filter(x=>x!==t);toggle(t.name)
  },'chip'));
  const input=el('input'),path=el('input'),save=el('input'),label=el('label');
  input.placeholder='补充归档标签';input.maxLength=40;input.className='addLabel';
  path.placeholder='子目录（默认同名）';input.setAttribute('list','existingLabels');
  save.type='checkbox';label.className='tag-option';label.append(save,'同时存回方案');label.hidden=!b.scheme;
  const add=()=>{
   const name=input.value.trim();if(!name)return;
   if(ev.extras.includes(name)){alert('额外建议仅用于搜索，请在上方勾选');return}
   if(!labels.some(t=>t.name===name)){draft.add.push({name,path:path.value||name,save:save.checked});labels.push(draft.add.at(-1))}
   if(!draft.selected.includes(name))toggle(name);
  };
  input.onkeydown=e=>{if(e.key==='Enter'&&!e.isComposing){e.preventDefault();add()}};
  node.append(input,path,label,button('添加归档标签',add));
 };
 paint();
}
function boardSave(entries){
 return perform('保存判定',async stage=>{
  await api('board',{entries,revision:state.revision});
  stage('刷新图库','判定已保存');
  for(const x of entries)drafts.delete(x.version);
  await refresh();
 },'判定已保存，原图未变');
}
function boardDetail(parent,row){
 const b=row.board,panel=el('div',null,'editor'),entry=drafts.get(row.version)||initial(row);
 parent.append(panel);
 editor(panel,row,entry,e=>drafts.set(row.version,e));
 if(b.state==='pending'){
  const bar=el('div',null,'reviewBar');parent.append(bar);
  bar.append(button('确认标签和目标',()=>boardSave([entry]),'primary'),
    button('跳过',()=>boardSave([{...entry,action:'skip'}])));
 }else if(b.state==='failed'){
  parent.append(button('前往 AI 识别重试失败项',()=>aiPanel(b.run)));
 }else parent.append(button(b.state==='skipped'?'重新打开':'重新审核',()=>boardSave([{...entry,action:'reopen'}])));
}
async function batch(group){
 if(loadingPage||busy)return;
 const data={revision:state.revision,filter:{...filter},group,entries:[...drafts.values()]};
 if(!group){
  data.ids=[...selected];if(!validSelection(data.ids))return;
  data.entries=data.entries.filter(e=>selected.has(e.version));
  if($('operation').value==='target'){
   data.target=state.tags[$('value').value];if(!data.target)return toast('请选择目标标签');
  }
 }
 return perform('核对批量判定',stage=>confirmBatch(data,stage),count=>'已保存 '+count+' 张');
}
async function confirmBatch(data,stage){
 const sum=await api('board',{...data,preview:true});
 const prompt='目录 · '+folderName(filter.folder||'')+'\n'+Object.entries(sum.paths).map(([k,n])=>k+' · '+n+' 张').join('\n')+
  '\n当前筛选 '+$('title').textContent+' · '+[$('filterScheme'),$('filterFlag'),$('filter')].map(s=>s.selectedOptions[0]?.text).join(' / ')+
  ' '+[filter.q,filter.semantic,filter.fromDate,filter.toDate,filter.similar].filter(Boolean).join(' ')+
  '\n涉及 '+sum.total+' 张 / '+sum.pages+' 页 · 可确认 '+sum.count+' 张 · 跳过 '+(sum.total-sum.count)+' 张\n'+
  Object.entries(sum.skipped).map(([k,n])=>k+' '+n).join('\n');
 if(!sum.count){alert(prompt);return false}
 if(!confirm(prompt+'\n保存每张图各自的标签和唯一目标？不会移动文件。'))return false;
 stage('保存 '+sum.count+' 张判定');
 await api('board',{...data,digest:sum.digest});
 stage('刷新图库','已保存 '+sum.count+' 张');
 await refresh();return sum.count;
}
function applyBoard(){
 const action=$('operation').value;
 if(['accept','target'].includes(action))return batch(false);
 if(['skip','reopen'].includes(action)){
  const entries=state.items.filter(x=>selected.has(x.version)).map(({version,sha256,stamp})=>({version,sha256,stamp,action}));
  if(validSelection([...selected])&&confirm('对勾选的 '+entries.length+' 张图片执行'+(action==='skip'?'跳过':'重新审核，暂停整理')+'？'))return boardSave(entries);
  return;
 }
 return edit(action,[...selected],{tag:Number($('value').value)});
}
$('apply').onclick=applyBoard;
