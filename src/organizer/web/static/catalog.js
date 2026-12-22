'use strict';

// List visibility is independent of the photo selection and of saved AI evidence.
$('cleanCatalog').onclick=()=>catalogPanel(false);
async function catalogPanel(fromEditor){
 let data=await api('schemes/choices');
 const d=modal('清理方案与标签');
 const render=(restore,message='')=>{
  d.replaceChildren();$('modal').scrollTop=0;
  const picked=new Set(),nodes=new Map();
  const tabs=el('div',null,'line catalog-tools');
  const toggle=button(restore?'返回可清理项':'已清理 · 恢复',()=>render(!restore));
  const action=restore?'恢复':'清理';
  const submit=button(action+'所选',save,'primary'),counter=el('small');
  const rows=data.schemes.filter(x=>x.hidden===restore),tags=data.tags.filter(x=>x.hidden===restore);
  const owners=new Map();
  for(const plan of data.schemes){
   for(const key of plan.tags){
    if(!owners.has(key))owners.set(key,[]);
    owners.get(key).push(plan);
   }
  }
  function update(){
   counter.textContent='已选 '+picked.size+' 项';
   submit.disabled=!picked.size;
   related.disabled=!rows.some(p=>picked.has(p.key));
  }
  function option(row,text,note){
   const box=el('input'),label=el('label'),body=el('span',text);
   box.type='checkbox';box.value=row.key;
   box.onchange=()=>{if(box.checked)picked.add(row.key);else picked.delete(row.key);update()};
   if(note)body.append(el('small',note));
   label.append(box,body);nodes.set(row.key,box);
   return label;
  }
  const related=button('勾选方案独有标签',()=>{
   for(const t of tags){
    const uses=owners.get(t.key)||[];
    if(uses.length&&uses.every(p=>picked.has(p.key))){
     nodes.get(t.key).checked=true;picked.add(t.key);
    }
   }
   update();
  });
  const start=el('div',null,'line');
  start.append(el('h3',restore?'已清理的选项':'可清理的选项'),toggle);
  if(fromEditor)start.append(button('返回分类方案',()=>schemesPanel()));
  d.append(start,el('p','清理后，方案从归档筛选、分类方案和新识别列表移除，标签从内容筛选与候选词库移除。可随时恢复。'),
   el('small','保留原图、已有标签、已保存方案中的分类、归档目标和历史任务。要修改方案内容，请在方案内点「移出」并保存。'));
  if(message)d.append(el('strong',message));
  if(!rows.length&&!tags.length){d.append(el('p','没有可'+action+'的选项。'));return}
  tabs.append(counter,button('取消选择',()=>{picked.clear();for(const n of nodes.values())n.checked=false;update()}),submit);
  d.append(tabs);
  if(rows.length){
   const plans=el('div',null,'catalog-grid');
   for(const row of rows){
    const alias=row.history&&row.history!==row.name?' · 归档筛选名「'+row.history+'」':'';
    plans.append(option(row,row.name,(row.saved?'已保存':'仅历史任务')+alias+' · '+row.tags.length+' 个分类'));
   }
   d.append(el('h3','归档目录 · 分类方案'),plans);
   if(!restore)d.append(related,el('p','只追加勾选所选方案独有的标签。其他方案共用的标签请单独勾选。'));
  }
  if(tags.length){
   const search=el('input'),list=el('div',null,'catalog-grid');
   search.type='search';search.placeholder='搜索标签';search.setAttribute('aria-label','搜索清理标签');
   for(const row of tags){
    const uses=owners.get(row.key)||[];
    list.append(option(row,row.name,uses.length>1?'共用 · '+uses.length+' 个方案':uses[0]?.name));
   }
   search.oninput=()=>{
    for(const t of tags)nodes.get(t.key).parentElement.hidden=!t.name.toLowerCase().includes(search.value.trim().toLowerCase());
   };
   d.append(el('h3','内容标签'),search,list);
  }
  update();
  async function save(){
   const selectedRows=[...rows,...tags].filter(x=>picked.has(x.key));
   const names=selectedRows.map(x=>x.name);
   if(!names.length||!confirm('确认'+action+'这 '+names.length+' 项？\n'+names.slice(0,12).join('、')+
       (names.length>12?' 等':'')+'\n只更改选项列表，不更改图片和归档记录。'))return;
   d.inert=true;$('close').disabled=true;
   try{
    data=await api('schemes/cleanup',{revision:data.revision,keys:[...picked],restore});
    if(!restore&&picked.has('scheme:'+selectedScheme))selectedScheme=undefined;
    lastSurvey=null;
    render(restore,'已'+action+' '+names.length+' 项');
    if(!taskView){
     if(!restore&&picked.has('scheme:'+filter.scheme))filter.scheme='';
     if(!restore&&state?.tags[filter.tag]&&names.includes(state.tags[filter.tag]))filter.tag='';
     await reset();
    }
   }finally{d.inert=false;$('close').disabled=false}
  }
 };
 render(false);
}
