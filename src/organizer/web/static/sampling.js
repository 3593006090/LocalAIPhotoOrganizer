'use strict';

// Retain only the current sample in this tab. Closing the modal releases previews.
let lastSurvey=null;
function samplePanel(scopes,getLabels,createDraft){
 const panel=el('details',null,'sample-panel'),heading=el('summary','随机抽样与分类推荐');
 panel.append(heading);
 if(!scopes.length){
  panel.append(el('p','请先建立图片索引，再回来抽样。'));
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
  if(mode.value==='discover')help.textContent=models[model.value]+' 负责提取特征和命名，CPU 负责相似度分组。'+(model.value==='qwen4'?'需要 NVIDIA 显卡及量化依赖。':'优先使用 GPU。');
 };
 const config=el('div',null,'sample-config'),mode=el('select'),limit=el('select'),lo=el('input'),hi=el('input'),direction=el('textarea');
 function fieldFor(text,node,id){
  const label=el('label',text);node.id=id;node.setAttribute('aria-label',text);label.append(node);config.append(label);
 }
 options(mode,{preset:'从候选分类推荐',discover:'AI 自主发现'});
 options(limit,{auto:'自动推荐',exact:'指定数量',range:'指定范围'});
 for(const input of [lo,hi]){input.type='number';input.min=1;input.max=100;input.value=10}
 hi.value=20;
 fieldFor('分类方式',mode,'surveyMode');fieldFor('分类数量',limit,'surveyLimit');
 fieldFor('目标 / 最少',lo,'surveyMin');fieldFor('最多',hi,'surveyMax');
 direction.placeholder='例如，按角色种类和场景分类，忽略画面颜色';direction.maxLength=240;
 fieldFor('分类方向（可选）',direction,'surveyDirection');
 limit.onchange=()=>{lo.parentNode.hidden=limit.value==='auto';hi.parentNode.hidden=limit.value!=='range'};
 limit.onchange();
 const gpu=el('input'),gpuLabel=el('label',null,'sample-restrict');
 gpu.type='checkbox';gpu.id='sampleGpuOnly';
 gpuLabel.append(gpu,'仅使用 GPU 推理（显存不足时停止，不切换到 CPU）');
 const jump=button('查看抽样结果',()=>{
  panel.open=true;
  requestAnimationFrame(()=>result.scrollIntoView({block:'start'}));
 });
 jump.hidden=!lastSurvey?.result&&!lastSurvey?.running;
 if(lastSurvey?.running)jump.textContent='查看抽样进度与结果';
 panel.jump=jump;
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
 mode.onchange=()=>{
  const auto=mode.value==='discover';
  model.options[0].disabled=auto;
  if(auto&&model.value==='siglip')model.value='qwen';
  restrict.hidden=auto;model.onchange();
 };
 mode.onchange();
 const history=el('div'),historyButton=button('抽样历史',async()=>{
  if(history.childElementCount){history.replaceChildren();return}
  try{renderHistory(await api('sample/history/list'))}catch(e){status.textContent=e.message}
 });
 function renderHistory({rows}){
  history.replaceChildren(el('h3','已保存的分析 · '+rows.length));
  for(const row of rows){
   const line=el('div',null,'sample-actions');
   line.append(el('span',row.title+' · '+row.count+' 张 · '+row.saved.replace('T',' ')),button('查看结果',async()=>{
    if(running||!canReplace())return;
    try{
     const data=await api('sample/history/load',{id:row.id});
     sample=lastSurvey={...data.sample,...data.edit,requested:data.sample.items.length};
     sample.picks=sample.picks.map(ids=>ids?.map(i=>sample.tags[i].name)??null);
     scope.value=sample.scope;count.value=sample.requested;history.replaceChildren();show();
     result.scrollIntoView({block:'start'});
    }catch(e){status.textContent=e.message}
   }),button('删除记录',async()=>{
    if(!confirm('删除「'+row.title+'」的抽样历史？不影响图片和分类方案。'))return;
    try{renderHistory(await api('sample/history/delete',{id:row.id}))}catch(e){status.textContent=e.message}
   },'library-delete'));
   history.append(line);
  }
 }
 function canReplace(){return !sample?.dirty||confirm('当前抽样结果未保存，继续将替换它。')}
 const draw=button('随机抽样',async()=>{
  if(!count.value||!count.checkValidity()){
   status.textContent='请填写 1 至 5000 的整数';count.focus();return;
  }
  if(!canReplace())return;
  lock(true);status.textContent='正在按目录和月份随机抽样…';
  try{
   const response=await api('sample/draw',{task:Number(scope.value),count:Number(count.value)});
   sample=lastSurvey={...response,model:model.value,scope:scope.value,requested:count.value};
   if(panel.isConnected&&$('modal').open)show();
  }catch(e){status.textContent=e.message}
  finally{lock(false)}
 });
 draw.id='sampleDraw';
 const analyze=button('推荐候选分类',()=>start(),'primary');
 async function start(subset=null){
  if(running||(!subset&&!canReplace()))return;
  lock(true);notice.textContent='正在启动本地 '+models[model.value]+'…';
  try{
   const names=(subset?sample.tags:getLabels()).map(t=>t.name.trim()).filter(Boolean);
   const min=limit.value==='auto'?0:Number(lo.value),max=limit.value==='range'?Number(hi.value):min;
   if(limit.value!=='auto'&&(!min||!max))throw Error('请输入分类数量');
   const settings={gpuOnly:gpu.checked,mode:mode.value,low:min,high:max,direction:direction.value,model:model.value,onlyCurrent:mode.value==='preset'&&(!!subset||only.checked)};
   await api('sample/analyze',{token:sample.token,...settings,min,max,names,subset});
   sample.pending={settings,subset};sample.running=true;
   jump.hidden=false;jump.textContent='查看抽样进度与结果';
   notice.scrollIntoView({block:'nearest'});
   await waitForResult();
  }catch(e){notice.textContent=e.message}
  finally{lock(false)}
 }
 analyze.id='sampleAnalyze';
 function lock(flag){
  running=flag;config.inert=result.inert=history.inert=flag;historyButton.disabled=flag;
  gpu.disabled=model.disabled=only.disabled=count.disabled=scope.disabled=draw.disabled=analyze.disabled=flag;
 }
 function cleanup(){
  serial++;
  for(const url of urls)URL.revokeObjectURL(url);
  urls=[];
 }
 const marked=new Set();
 let filter=null;
 function visible(){
  return sample.items.map((item,i)=>({item,i})).filter(({i})=>{
   const names=sample.picks?.[i];
   return filter===null||(filter===false?!names?.length:names?.includes(filter));
  });
 }
 function restoreGallery(){
  result.className="";controls.before(gallery,pages);filter=null;marked.clear();page=0;
 }
 function previews(){
  cleanup();gallery.replaceChildren();pages.replaceChildren();
  const all=visible(),ticket=serial,items=all.slice(page*12,page*12+12),jobs=[];
  for(const {item,i} of items){
   const card=el('figure'),img=el('img'),label=sample.picks?.[i]?.join("、");
   img.alt='样本 '+(i+1);
   if(sample.tags){
    const check=el('input');check.type='checkbox';check.checked=marked.has(i);
    check.setAttribute('aria-label','选择'+img.alt);
    check.onchange=()=>{if(check.checked)marked.add(i);else marked.delete(i);updateMarked()};
    img.onclick=()=>check.click();card.append(check);
   }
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
  const n=Math.ceil(all.length/12);
  if(n>1){
   const prev=button('上一组',()=>{page--;previews()}),next=button('下一组',()=>{page++;previews()});
   prev.disabled=!page;next.disabled=page+1>=n;
   pages.append(prev,el('span',(page+1)+' / '+n),next);
  }
 }
 const selected=el('small');
 function updateMarked(){selected.textContent='已选 '+marked.size+' 张'}
 function recommendations(){
  const {tags,picks}=sample;
  const failed=picks.filter(x=>x===null).length,uncertain=picks.filter(x=>x?.length===0).length;
  notice.textContent=models[sample.model]+' · '+(sample.mode==='discover'?'AI 自主发现':sample.onlyCurrent?'仅当前方案':'候选分类')+' · 已分析 '+(picks.length-failed)+' 张 · 待辨认 '+uncertain+' 张 · 已跳过 '+failed+' 张';
  analyze.textContent='重新推荐';
  jump.hidden=false;jump.textContent='查看抽样结果';result.className='survey-results';
  const head=el('div',null,'line'),body=el('div',null,'survey-body'),sidebar=el('div'),main=el('div');
  const fields=el('div',null,'sample-types'),tools=el('div',null,'sample-actions'),footer=el('div',null,'sample-actions');
  const feedback=el('p');feedback.setAttribute('role','status');
  const active=tags.find(t=>t.name===filter);
  function refresh(next=filter,dirty=true){
   filter=next;page=0;marked.clear();if(dirty)sample.dirty=true;recommendations();
  }
  function add(name){
   name=name?.trim();
   if(!name||name.length>40||tags.some(t=>t.name.toLowerCase()===name.toLowerCase())){
    feedback.textContent='请填写不重复的分类名称，最多 40 字';return;
   }
   tags.push({name,hint:'',checked:true});return name;
  }
  function replace(old,next){
   sample.picks=picks.map(names=>names&&[...new Set(names.map(n=>n===old?next:n).filter(Boolean))]);
   tags.splice(tags.indexOf(active),1);refresh(next||null);
  }
  const save=button('保存抽样结果',async()=>{
   const title=prompt('保存到当前工程的抽样历史','抽样分析 '+new Date().toLocaleDateString());
   if(!title)return;
   const {scope,tags,picks}=sample;
   const index=new Map(tags.map((t,i)=>[t.name,i]));
   lock(true);
   try{
    await api('sample/history/save',{title,token:sample.token,edit:{scope,tags,picks:picks.map(names=>names?.map(n=>index.get(n))??null)}});
    sample.dirty=false;history.replaceChildren();feedback.textContent='已保存，可在抽样历史中查看。';
   }catch(e){feedback.textContent=e.message}finally{lock(false)}
  });
  head.append(el('h3','抽样分析结果 · '+picks.length+' 张 · '+tags.length+' 类'),save);
  const all=button('全部图片',()=>refresh(null,false),filter===null?'primary':'');
  sidebar.append(all,button('待辨认 / 跳过',()=>refresh(false,false)),fields,
   button('全选分类',()=>{tags.forEach(t=>t.checked=true);refresh()}),
   button('反选',()=>{tags.forEach(t=>t.checked=!t.checked);refresh()}),
   button('新增分类',()=>{const name=add(prompt('新分类名称'));if(name)refresh(name)}));
  const counts=new Map();
  for(const names of picks)for(const n of names||[])counts.set(n,(counts.get(n)||0)+1);
  for(const t of tags){
   const row=el('div',null,'survey-class'),label=el('label'),check=el('input');
   check.type='checkbox';check.checked=t.checked;
   check.onchange=()=>{t.checked=check.checked;sample.dirty=true;updateApply()};
   label.append(check,el('span',t.name),el('b',(counts.get(t.name)||0)+' 张'));
   row.append(label,button('查看',()=>refresh(t.name,false),t===active?'primary':''));
   fields.append(row);
  }
  main.append(el('h3',active?.name||(filter===false?'待辨认 / 跳过':'全部图片')));
  const target=el('select');target.setAttribute('aria-label','目标分类');
  for(const t of tags)target.append(new Option(t.name,t.name));
  if(active){
   const name=el('input'),hint=el('input'),role=el('select');
   name.value=active.name;hint.value=active.hint;hint.maxLength=240;
   name.setAttribute('aria-label','分类名称');hint.placeholder='分类说明';
   options(role,{archive:'主分类 · 参与归档',search:'内容标签 · 仅搜索'});
   role.value=active.search?'search':'archive';
   const edit=el('div',null,'sample-actions');
   edit.append(name,hint,role,button('更新分类',()=>{
    const n=name.value.trim();
    if(!n||n.length>40||tags.some(t=>t!==active&&t.name.toLowerCase()===n.toLowerCase())){
     feedback.textContent='请检查名称长度或重复分类';return;
    }
    for(const names of picks)if(names?.includes(filter))names[names.indexOf(filter)]=n;
    Object.assign(active,{name:n,hint:hint.value,search:role.value==='search',edited:true});refresh(n);
   }),button('删除分类',()=>{if(confirm('从抽样结果移除该分类？图片仍保留。'))replace(filter,null)}),
   button('重新分析此类',()=>{
    const ids=visible().map(x=>x.item.version);
    if(!ids.length){feedback.textContent='该类暂无图片';return}
    if(confirm('按上方模型和数量设置重新分析此类图片，替换这些图片的全部抽样标签？'))start(ids);
   }));
   main.append(edit);
   tools.append(button('合并到目标类',()=>{
    if(target.value&&target.value!==filter&&confirm('将此类合并到「'+target.value+'」？'))replace(filter,target.value);
   }));
  }
  function move(name,keep=false){
   if(!name||!marked.size){feedback.textContent='请先勾选图片并选择目标分类';return}
   for(const i of marked)picks[i]=keep?[...new Set([...(picks[i]||[]),name])]:[name];
   refresh(name);
  }
  tools.prepend(target);
  tools.append(button('移动所选',()=>move(target.value)),button('追加标签',()=>move(target.value,true)),
   button('拆分为新类',()=>{
    if(!marked.size){feedback.textContent='请先勾选要拆分的图片';return}
    const name=add(prompt('新分类名称'));if(name)move(name);
   }),selected);
  updateMarked();
  main.append(tools,gallery,pages);
  body.append(sidebar,main);
  function apply(append){
   const existing=new Map(getLabels().map(t=>[t.name.trim(),t]));
   const labels=tags.filter(t=>t.checked).map(t=>existing.has(t.name)&&!t.edited?
    structuredClone(existing.get(t.name)):{name:t.name,hint:t.hint,path:t.search?null:t.name,search:!!t.search});
   if(!labels.length)return;
   if(createDraft(labels,append,sample.model)){
    panel.open=false;
    $('schemeName').scrollIntoView({block:'center'});
    notice.textContent='已更新草稿，检查后请保存方案。';
   }else if(append)notice.textContent='勾选的分类已在当前方案中。';
  }
  const use=button('生成新方案草稿',()=>apply(false),'primary');
  const append=button('添加到当前方案',()=>apply(true));
  use.id='sampleUse';append.id='sampleAppend';
  const tally=el('b');
  function updateApply(){
   const n=tags.filter(t=>t.checked).length;
   tally.textContent='已勾选 '+n+' 项';append.disabled=use.disabled=!n;
  }
  updateApply();footer.append(tally,append,use);
  const hardware=sample.result.featureDevice?' · 特征提取 '+sample.result.featureDevice+' · 命名 '+sample.result.device:
   sample.result.device?' · '+sample.result.device:'';
  const summary=el('small',models[sample.model]+hardware+' · '+(sample.mode==='discover'?'自主发现':'候选推荐')+' · 待辨认 '+uncertain+' 张 · 跳过 '+failed+' 张'+(sample.direction?' · '+sample.direction:''));
  result.replaceChildren(head,summary,el('small','勾选分类决定应用范围，点「查看」编辑。可选多个内容标签，归档时按方案顺序取首个匹配主分类。'),feedback,body,footer);
  previews();
 }
 async function waitForResult(){
  while(panel.isConnected&&$('modal').open){
   const response=await api('sample/result',{token:sample.token});
   if(!panel.isConnected||!$('modal').open)return;
   if(response.result){
    sample.running=false;
    if(response.result.error){notice.textContent=response.result.error;return}
    const {settings,subset}=sample.pending;
    Object.assign(sample,settings);
    const r=response.result;
    if(!subset){sample.tags=[];sample.picks=sample.items.map(()=>null)}
    for(const t of r.recommendations){
     if(!sample.tags.some(x=>x.name===t.name))sample.tags.push({...t,checked:true});
    }
    sample.items.forEach(({version},i)=>{if(version in r.matches)sample.picks[i]=r.matches[version]});
    sample.result=r;sample.dirty=true;sample.pending=null;
    restoreGallery();
    recommendations();
    if(panel.open)result.scrollIntoView({block:'start'});
    return;
   }
   notice.textContent=response.message;
   await new Promise(resolve=>setTimeout(resolve,650));
  }
 }
 function show(){
  restoreGallery();jump.hidden=!sample.result&&!sample.running;
  if(sample.mode){
   gpu.checked=!!sample.gpuOnly;
   mode.value=sample.mode;direction.value=sample.direction;limit.value=!sample.low?'auto':sample.low===sample.high?'exact':'range';
   lo.value=sample.low||10;hi.value=sample.high||20;limit.onchange();
  }
  model.value=sample.model||'siglip';model.onchange();
  only.checked=!!sample.onlyCurrent;
  analyze.textContent='推荐候选分类';
  page=0;result.replaceChildren();notice.textContent='';
  const n=sample.items.length;
  status.textContent='从 '+sample.total+' 张中抽取 '+n+' 张'+(n<Number(sample.requested)?'（不足指定数量，已全选）':'')+' · 仅预览，不写入图片标签';
  draw.textContent='重新抽样';controls.hidden=false;analyze.hidden=false;mode.onchange();
  if(sample.result)recommendations();else if(panel.open)previews();
 }
 const field=el('label','抽取');field.append(count,'张');
 form.append(scope,field,draw);
 if(!scopes.length)form.hidden=true;
 scope.onchange=count.oninput=()=>{if(sample)status.textContent='点击「重新抽样」应用新的数量和范围。当前结果仍保留。'};
 controls.append(restrict,analyze,notice);controls.hidden=true;
 panel.append(el('p','每次可抽取 1 至 5000 张。按子目录和修改月份分层随机抽取，包含已确认图片。样本可能漏掉少见类型。'),
  historyButton,history,form,config,modelField,help,gpuLabel,status,gallery,pages,controls,result,
  el('small','自主发现按相似度分组。候选模式按命中数选类，指定数量时可能包含 0 张的类别。应用只更新方案草稿，保存后再进行正式识别。'));
 panel.ontoggle=()=>{
  if(!panel.open){cleanup();return}
  if(!sample&&lastSurvey){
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
