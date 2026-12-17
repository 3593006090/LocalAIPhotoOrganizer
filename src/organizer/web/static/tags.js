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
