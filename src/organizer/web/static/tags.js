'use strict';

actions.custom='自定义标签';
const batchTags=button('＋ 自定义标签',()=>customTags([...selected]),'quick-tags');
$('apply').after(batchTags);

function customTags(ids){
 const rows=state.items.filter(row=>ids.includes(row.version));
 if(!rows.length||busy)return;
 if(rows.some(row=>['ignored','excluded'].includes(row.status)))return toast('请先恢复已忽略或排除的图片');
 const body=modal('自定义标签');
 const input=el('textarea'),preview=el('div',null,'tag-list'),suggestions=el('div',null,'tag-list');
 const label=el('label','输入标签，用逗号、顿号或换行分隔');
 label.htmlFor=input.id='tagNames';
 input.rows=2;
 input.placeholder='例如：旅行、海边、我的收藏';
 const help=el('p',null,'tag-hint');
 help.setAttribute('aria-live','polite');
 const existing=Object.values(state.tags);
 const save=button('确认添加',()=>{
  const names=read();
  if(!names.length||names.length>20||names.some(n=>Array.from(n).length>40)){
   input.focus();
   return;
  }
  return edit('custom',ids,{names});
 },'primary write-action');
 const chosen=new Map();
 const key=name=>name.trim().toLowerCase();
 function read(){
  const names=new Map(chosen);
  for(const part of input.value.split(/[,，、\n]/)){
   const name=part.trim();
   if(name&&!names.has(key(name)))names.set(key(name),name);
  }
  return [...names.values()];
 }
 function render(){
  const names=read();
  const selectedNames=new Set(names.map(key));
  preview.replaceChildren();
  for(const name of names.slice(0,20)){
   preview.append(button(name+' ×',()=>{
    chosen.delete(key(name));
    input.value=input.value.split(/[,，、\n]/).filter(n=>key(n)!==key(name)).join('、');
    render();
   },'chip'));
  }
  help.textContent=names.length>20?'一次最多添加 20 个标签':names.some(n=>Array.from(n).length>40)?
   '每个标签最多 40 个字符':names.length?'已选 '+names.length+' 个标签，同名标签会自动复用。':'请输入新名称，或点击下方已有标签。';
  suggestions.replaceChildren();
  const query=input.value.split(/[,，、\n]/).pop().trim().toLowerCase();
  const matches=existing.filter(n=>!selectedNames.has(key(n))&&key(n).includes(query));
  for(const name of matches.slice(0,18)){
   suggestions.append(button(name,()=>{
    if(query)input.value=input.value.slice(0,input.value.search(/[^,，、\n]*$/));
    chosen.set(key(name),name);
    render();
    input.focus();
   },'chip'));
  }
  if(matches.length>18)suggestions.append(el('small','输入部分名称可缩小范围'));
 }
 input.oninput=render;
 body.append(el('p',rows.length===1?'当前图片 · '+rows[0].name:'已勾选 '+rows.length+' 张图片'),
             label,input,preview,help);
 if(existing.length)body.append(el('h3','已有标签'),suggestions);
 body.append(el('p','只更新图库中的标签，不修改原图或归档目标。','tag-hint'),save,
             button('取消',()=>$('modal').close()));
 render();
 lockWrites();
 input.focus();
}

actions.clear_tags='清除全部标签';
$('clearTags').onclick=async()=>{
 if(busy||!state)return;
 const request={action:'clear_tags',revision:state.revision};
 const body=modal('清除全部标签');
 const summary=el('h3','正在统计图库…');
 body.append(summary);
 try{
  const preview=await api('edit',{...request,preview:true});
  if(!summary.isConnected||!$('modal').open)return;
  if(!preview.count){
   summary.textContent='当前图库没有可清除的标签';
   return;
  }
  summary.textContent='将清除 '+preview.count+' 张图片的标签，重置 '+preview.confirmed+' 个已确认的归档目标';
  const cancel=button('取消',()=>$('modal').close());
  const save=button('备份并清除全部标签',async()=>{
   save.disabled=cancel.disabled=$('close').disabled=true;
   body.inert=true;
   save.textContent='正在备份并清除…';
   try{
    const result=await api('edit',{...request,confirm:preview.token});
    drafts.clear();
    selected.clear();
    $('modal').close();
    await clearFilters();
    toast('已备份并清除 '+result.count+' 张图片的标签');
   }catch(error){
    save.remove();
    summary.textContent=error.message+'，请关闭后重新预览';
   }finally{
    body.inert=false;
    cancel.disabled=$('close').disabled=false;
   }
  },'write-action');
  save.id='confirmClearTags';
  body.append(el('p','范围是整个在线图库，包括已忽略和排除的图片，不受当前筛选或勾选限制。回收站除外。','risk'),
   el('p','清除人工标签、当前 AI 建议和本页草稿。保留标签名称、分类方案、角色分组与历史记录。不会移动或删除原图。'),
   el('p','操作前自动备份图库。之后可在「备份与恢复」中恢复整库。'),cancel,save);
  cancel.focus();
 }catch(error){summary.textContent=error.message}
};
