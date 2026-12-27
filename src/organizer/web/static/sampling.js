'use strict';

// Retain only the current sample in this tab. Closing the modal releases previews.
let lastSurvey=null;
function samplePanel(scopes,getLabels,createDraft){
 const panel=el('details',null,'sample-panel'),heading=el('summary','随机抽样与分类推荐');
 panel.append(heading);
 if(!scopes.length){
  panel.append(el('p','请先建立图片索引，再回来抽样。'));
  return panel;
 }
 const models={siglip:'SigLIP 2',qwen:'Qwen3-VL 2B',qwen4:'Qwen3-VL 4B'};
 const model=el('select'),modelField=el('label','抽样推荐模型'),help=el('small');
 model.id='sampleModel';modelField.className='sample-model';
 model.setAttribute('aria-label','抽样推荐模型');
 options(model,models);
 modelField.append(model);
 model.onchange=()=>{
  help.textContent=model.value==='siglip'?'快速匹配，每张最多推荐一类。适合大批量抽样。':
   (model.value==='qwen4'?'需要 NVIDIA 显卡及量化依赖。':'支持 CPU。')+'逐张看图，可推荐多类。大批量耗时较长，建议先试 60 张。';
 };
 model.onchange();
 const total=scopes.reduce((n,s)=>n+s.total,0);
 const scope=el('select'),count=el('input'),form=el('div',null,'sample-form');
 scope.id='sampleScope';scope.setAttribute('aria-label','抽样范围');
 scope.append(new Option('全部索引 · '+total+' 张','0'));
 for(const s of scopes)scope.append(new Option('#'+s.task+' · '+s.total+' 张 · '+s.roots.join('、'),s.task));
 count.id='sampleCount';count.type='number';count.min=1;count.max=5000;count.value=Math.min(total,60);
 count.setAttribute('aria-label','抽样张数');
 const status=el('p'),gallery=el('div',null,'sample-grid'),pages=el('div',null,'sample-pages');
 const result=el('div'),notice=el('p'),controls=el('div',null,'sample-actions');
 status.setAttribute('role','status');notice.setAttribute('role','status');
 let sample=null,page=0,serial=0,urls=[],running=false;
 const only=el('input'),restrict=el('label',null,'sample-restrict');
 only.type='checkbox';only.id='sampleOnlyCurrent';restrict.append(only,'仅从当前方案中推荐');
 const draw=button('随机抽样',async()=>{
  if(!count.value||!count.checkValidity()){
   status.textContent='请填写 1 至 5000 的整数';count.focus();return;
  }
  lock(true);status.textContent='正在按目录和月份随机抽样…';
  try{
   const response=await api('sample/draw',{task:Number(scope.value),count:Number(count.value)});
   sample=lastSurvey={...response,model:model.value,scope:scope.value,requested:count.value};
   if(panel.isConnected&&$('modal').open)show();
  }catch(e){status.textContent=e.message}
  finally{lock(false)}
 });
 draw.id='sampleDraw';
 const analyze=button('推荐候选分类',async()=>{
  lock(true);notice.textContent='正在启动本地 '+models[model.value]+'…';
  try{
   const names=getLabels().map(t=>t.name.trim()).filter(Boolean);
   await api('sample/analyze',{token:sample.token,model:model.value,names,onlyCurrent:only.checked});
   sample.model=model.value;
   delete sample.result;
   result.replaceChildren();
   sample.onlyCurrent=only.checked;
   sample.running=true;
   await waitForResult();
  }catch(e){notice.textContent=e.message}
  finally{lock(false)}
 },'primary');
 analyze.id='sampleAnalyze';
 function lock(flag){
  running=flag;
  model.disabled=only.disabled=count.disabled=scope.disabled=draw.disabled=analyze.disabled=flag;
 }
 function cleanup(){
  serial++;
  for(const url of urls)URL.revokeObjectURL(url);
  urls=[];
 }
 function reset(){
  cleanup();page=0;sample=null;lastSurvey=null;
  status.textContent=notice.textContent='';
  controls.hidden=true;restrict.hidden=false;
  gallery.replaceChildren();pages.replaceChildren();result.replaceChildren();
 }
 scope.onchange=count.oninput=reset;
 function previews(){
  cleanup();gallery.replaceChildren();pages.replaceChildren();
  const ticket=serial,items=sample.items.slice(page*12,page*12+12),jobs=[];
  for(const [i,item] of items.entries()){
   const card=el('figure'),img=el('img'),label=sample.result?.labels?.[item.version];
   img.alt='样本 '+(page*12+i+1);
   card.append(img,el('figcaption',label===''?'待辨认':label??(sample.result?'已跳过':img.alt)));
   gallery.append(card);
   jobs.push(async()=>{
    try{
     const blob=await api('thumb',item);
     if(ticket!==serial||!panel.isConnected)return;
     img.src=URL.createObjectURL(blob);urls.push(img.src);
    }catch{img.alt='无法预览'}
   });
  }
  async function worker(){while(jobs.length&&ticket===serial&&panel.isConnected)await jobs.shift()()}
  worker();worker();
  const n=Math.ceil(sample.items.length/12);
  if(n>1){
   const prev=button('上一组',()=>{page--;previews()}),next=button('下一组',()=>{page++;previews()});
   prev.disabled=!page;next.disabled=page+1>=n;
   pages.append(prev,el('span',(page+1)+' / '+n),next);
  }
 }
 function recommendations(){
  const {recommendations:tags,uncertain,failed}=sample.result;
  notice.textContent=models[sample.result.model]+' · '+(sample.onlyCurrent?'仅当前方案':'当前方案和常见分类')+' · 已分析 '+(sample.items.length-failed)+' 张 · 待辨认 '+uncertain+' 张 · 读取或分析失败，已跳过 '+failed+' 张';
  analyze.textContent='重新推荐';
  result.replaceChildren();
  if(!tags.length){
   result.append(el('p','未得到可用推荐，请重新抽样或手工设计分类。'));return;
  }
  result.append(el('h3','推荐分类 · 可加入方案的候选标签'),el('small',(sample.result.model==='siglip'?'每张取最相近的一类。':'每张可匹配多类，分类计数之和可能超过样本数。')+'勾选后可生成新方案，或追加到当前方案。已有同名分类和归档顺序保持不变。'));
  const fields=el('div',null,'sample-types');
  function apply(append){
   const existing=new Map(getLabels().map(t=>[t.name.trim(),t]));
   const labels=tags.filter((t,i)=>checks[i].checked).map(({name,hint})=>
    existing.has(name)?structuredClone(existing.get(name)):{name,hint,path:name});
   if(!labels.length)return;
   if(createDraft(labels,append)){
    panel.open=false;
    notice.textContent='已更新草稿，检查后请保存方案。';
   }else if(append)notice.textContent='勾选的分类已在当前方案中。';
  }
  const use=button('生成新方案草稿',()=>apply(false),'primary');
  const append=button('添加到当前方案',()=>apply(true));
  use.id='sampleUse';append.id='sampleAppend';
  const checks=tags.map(t=>{
   const field=el('label'),box=el('input');box.type='checkbox';box.checked=true;
   box.onchange=()=>{use.disabled=append.disabled=!checks.some(x=>x.checked)};
   field.append(box,el('span',t.name),el('b',t.count+' 张'));fields.append(field);
   return box;
  });
  result.append(fields,use,append);
 }
 async function waitForResult(){
  while(panel.isConnected&&$('modal').open){
   const response=await api('sample/result',{token:sample.token});
   if(response.result){
    sample.running=false;
    if(response.result.error){notice.textContent=response.result.error;return}
    sample.result=response.result;
    recommendations();
    if(panel.open)previews();
    return;
   }
   notice.textContent=response.message;
   await new Promise(resolve=>setTimeout(resolve,650));
  }
 }
 function show(){
  model.value=sample.model||'siglip';model.onchange();
  only.checked=!!sample.onlyCurrent;
  analyze.textContent='推荐候选分类';
  page=0;result.replaceChildren();notice.textContent='';
  const n=sample.items.length;
  status.textContent='从 '+sample.total+' 张中抽取 '+n+' 张'+(n<Number(sample.requested)?'（不足指定数量，已全选）':'')+' · 仅预览，不写入图片标签';
  draw.textContent='重新抽样';controls.hidden=false;analyze.hidden=restrict.hidden=false;
  if(panel.open)previews();
  if(sample.result)recommendations();
 }
 const field=el('label','抽取');field.append(count,'张');
 form.append(scope,field,draw);
 controls.append(restrict,analyze,notice);controls.hidden=true;
 panel.append(el('p','每次可抽取 1 至 5000 张。按子目录和修改月份分层随机抽取，包含已确认图片。样本可能漏掉少见类型。'),
  form,modelField,help,status,gallery,pages,controls,result,
  el('small','随机选图不使用模型。推荐时默认比较当前方案的分类名称和 25 个常见分类。请核对后保存方案，再启动正式识别。'));
 panel.ontoggle=()=>{
  if(!panel.open){cleanup();return}
  if(!sample&&lastSurvey&&[...scope.options].some(o=>o.value===lastSurvey.scope)){
   sample=lastSurvey;scope.value=sample.scope;count.value=sample.requested;show();
  }else if(sample)previews();
  if(sample?.running&&!running){
   lock(true);
   waitForResult().catch(e=>{notice.textContent=e.message}).finally(()=>lock(false));
  }
 };
 $('modal').addEventListener('close',cleanup,{once:true});
 return panel;
}
