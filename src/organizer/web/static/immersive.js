'use strict';

// The single-image viewer owns preloading, the write queue and session revision.
// This mode only chooses the complete decision for the picture on screen.
function immersiveReview(dialog,catalog,commit){
 const panel=$('singleEditor'),yes=$('singleYes'),no=$('singleNo');
 const recent=new Set();
 let correcting=false,choices=[],roles=new Set();
 dialog.classList.add('immersive');
 dialog.setAttribute('aria-label','沉浸选图');
 dialog.querySelector('.single-bar b').textContent='沉浸选图';
 $('singleAuto').parentElement.hidden=true;
 $('singleAll').hidden=true;
 $('singleSkip').textContent='跳过此图';
 $('singleSave').before($('singlePending'));
 $('singleSave').title='写入待保存的判定 · Ctrl + S';
 const sizes=el('datalist');
 sizes.id='immersiveSizes';
 for(const n of [10,20,50,100])sizes.append(new Option(n,n));
 $('singleBatch').setAttribute('list',sizes.id);
 dialog.append(sizes);
 const bar=dialog.querySelector('.single-actions');
 bar.prepend($('singleSkip'));
 bar.querySelector('span').textContent='← → 浏览 · Ctrl + S 保存';
 yes.setAttribute('aria-keyshortcuts','Space E P');
 const progress=el('progress');
 progress.setAttribute('aria-label','本轮浏览位置');
 dialog.querySelector('.single-stage').append(progress);

 function render(row,value,queued,index,total){
  correcting=false;
  progress.max=total;progress.value=index+1;
  const b=row.board;
  panel.replaceChildren(el('small',b.scheme?.name||'手动标注'));
  const title=queued?'本次判定':b.state==='pending'?'建议标签':phases[b.state];
  panel.append(el('h3',title));
  const chips=el('div',null,'immersive-tags');
  for(const name of value.selected)chips.append(el('b',name));
  if(!value.selected.length)chips.append(el('p','暂无建议，请改选标签'));
  panel.append(chips);
  if(b.evidence.filenameHint)panel.append(el('small','文件名线索 · '+b.evidence.filenameHint));
  const target=[...b.labels,...value.add].find(t=>t.name===value.target);
  panel.append(el('p',queued==='skip'?'已跳过':target?'归档到 '+target.path:'尚未选择归档目标'));
  if(!queued&&(b.evidence.low||b.evidence.conflict))panel.append(el('p',b.evidence.conflict?'建议有冲突，请仔细核对':'AI 把握较低，请仔细核对','risk'));
  if(row.tags.some(t=>t.manual))panel.append(el('small','已有人工标签 · '+row.tags.filter(t=>t.manual).map(t=>t.name).join('、')));
  yes.replaceChildren(el('kbd','空格'),'正确，下一张');
  no.replaceChildren(el('kbd','Q'),'不正确，改选');
  no.setAttribute('aria-keyshortcuts','Q');

 }
 function correct(row){
  correcting=true;
  const b=row.board;
  const normalize=name=>name.toLowerCase();
  const labels=new Map(b.labels.map(t=>[normalize(t.name),t]));
  const blocked=new Set([...roles,...b.evidence.extras].map(normalize));
  const available=new Set(b.labels.filter(t=>t.path).map(t=>t.name));
  for(const name of [...recent,...Object.values(catalog)]){
   if(!labels.has(normalize(name))&&!blocked.has(normalize(name)))available.add(name);
  }
  const names=[...available];
  const input=el('input'),list=el('div',null,'immersive-options'),error=el('p',null,'risk');
  error.setAttribute('role','alert');
  input.id='immersiveLabel';input.placeholder='搜索或输入新标签';input.maxLength=40;
  input.setAttribute('aria-label','搜索或新建归档标签');
  const apply=button('选择并继续',()=>choose(input.value));
  function choose(text){
   if(!correcting||no.disabled||!panel.contains(input))return;
   const raw=text.trim(),key=normalize(raw),label=labels.get(key);
   const name=label?.name||names.find(n=>normalize(n)===key)||raw;
   if(!name){input.focus();return}
   if((label&&!label.path)||blocked.has(key)){
    error.textContent='仅搜索标签、额外建议和角色分组不能作为归档目标';return;
   }
   if(!label&&(/[<>:"/\\|?*\x00-\x1f]|\.$/.test(name)||/^(?:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)/i.test(name)||name==='待删除')){
    error.textContent='标签将用作文件夹名，请换一个有效的名称';return;
   }
   if(!label)recent.add(name);
   correcting=false;
   const entry=initial(row);
   entry.selected=[name];entry.target=name;
   if(!label)entry.add=[{name,path:name,save:false}];
   commit(entry);
  }
  function search(){
   const key=normalize(input.value.trim());
   error.textContent='';
   const matches=names.filter(n=>normalize(n).includes(key));
   apply.textContent=key&&!matches.some(n=>normalize(n)===key)?'新建并继续':'选择并继续';
   apply.disabled=!key;
   choices=matches.slice(0,50).map((name,i)=>{
    const option=button(name,()=>choose(name));
    if(i<9)option.prepend(el('kbd',i+1));
    return option;
   });
   list.replaceChildren(...choices);
   if(matches.length>50)list.append(el('small','输入关键词查找更多标签'));
  }
  input.oninput=search;
  input.onkeydown=e=>{
   if(e.key==='Enter'&&!e.isComposing){
    e.preventDefault();
    if(!e.repeat)choose(input.value);
   }
  };
  const form=el('div',null,'immersive-new');
  form.append(input,apply);
  panel.replaceChildren(el('h3','改选一个归档标签'),
   el('small','1–9 快选 · N 输入标签 · 回车提交'),form,error,list,
   el('small','选中即替换本图的方案建议并进入下一张。'));
  dialog.querySelector('.single-info').scrollTop=0;
  yes.disabled=true;
  no.replaceChildren(el('kbd','Esc'),'取消改选');
  no.setAttribute('aria-keyshortcuts','Escape');
  search();
  no.focus({preventScroll:true});
 }
 function key(e){
  if(!correcting)return false;
  if(e.key.toLowerCase()==='n')$('immersiveLabel')?.focus();
  else if(/^[1-9]$/.test(e.key))choices[Number(e.key)-1]?.click();
  else if(e.key.toLowerCase()==='q')no.click();
  else return false;
  return true;
 }
 return {render,correct,key,get correcting(){return correcting},
  setRoles(ids){roles=new Set(ids.map(id=>catalog[id]).filter(Boolean))}};
}
