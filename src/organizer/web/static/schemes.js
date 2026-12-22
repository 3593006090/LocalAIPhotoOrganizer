'use strict';
const examples={
 siglip:['同一角色的正面、侧面、背面三视图，旁边有配色色块','单幅场景插画、聊天贴图'],
 qwen:['选择展示角色不同视角或局部设计细节的图片','仅有单幅头像时不选'],
 qwen4:['结合多视图、局部结构细节及配色图例判断是否为角色设计资料','多个无关角色同框且没有设计分解时不选']
};
const promptExamples=[
 ['角色设定图',
  '以展示角色外观设计为主要目的的图片。包含同一角色的正面、侧面、背面、多角度视图、配色色块、身体局部细节、服装设计或角色资料说明。即使只有单个全身角色，只要具有明显的设定展示特征也可以选择。',
  '普通单幅插画、具有完整故事场景的绘画、单独的角色头像、多个无关角色的合照、漫画分镜。'],
 ['Furry（兽人）',
  '具有明显动物头部、口鼻、毛发、兽耳、尾巴等动物特征，同时具有拟人化身体结构、表情、动作或社会行为的角色。包括拟人化的狼、狐狸、犬、猫、龙及其他动物角色。',
  '普通野生动物、真实宠物、仅佩戴兽耳或尾巴的人类角色、保留完整人类面部的兽耳娘。'],
 ['角色立绘',
  '主要展示单个角色完整或接近完整的身体外观，角色轮廓清晰，通常采用站姿或展示性动作，背景为纯色、透明或简单装饰，重点突出角色本身及服装设计。',
  '角色三视图、带有大量设计说明的设定图、仅展示头部的头像、具有复杂环境和叙事情节的场景插画。'],
 ['场景插画',
  '具有完整构图、明确环境背景、光影氛围或叙事情节的绘画作品。角色与周围环境存在明显互动，包括室内、城市、森林、自然风景和幻想世界等场景。',
  '纯色背景角色立绘、角色设定表、聊天表情包、漫画分镜、软件界面截图。'],
 ['表情包 / Sticker',
  '用于聊天交流的贴纸或表情图片，通常具有夸张的面部表情、简化的身体比例、明确的情绪表达、透明或简单背景，可能包含短文字或白色描边。',
  '普通角色头像、精细绘制的完整插画、角色设定图、连续剧情漫画、聊天软件界面截图。']
];

function promptGuide(){
 const guide=el('details',null,'prompt-guide'),tabs=el('div',null,'prompt-topics'),content=el('div');
 tabs.setAttribute('role','group');
 tabs.setAttribute('aria-label','示例类别');
 guide.append(el('summary','提示词示例'),tabs,content,
  el('small','以上示例适用于 Qwen3-VL。使用 SigLIP 2 时，建议只保留简短的画面特征。'));
 function field(title,text,status){
  const row=el('div',null,'prompt-field');
  const copy=button('复制'+title,async()=>{
   try{
    await navigator.clipboard.writeText(text);
    status.textContent='已复制'+title;
   }catch{
    status.textContent='请手动选中上方的'+title+'并复制';
   }
  });
  const heading=el('div',null,'prompt-heading');
  heading.append(el('b',title),copy);
  row.append(heading,el('p',text));
  return row;
 }
 function show(index){
  const [name,hint,exclude]=promptExamples[index];
  Array.from(tabs.children).forEach((tab,i)=>tab.setAttribute('aria-pressed',String(i===index)));
  const status=el('small');
  status.setAttribute('role','status');
  content.replaceChildren(field('识别说明',hint,status),field('排除条件',exclude,status),status);
  if(name==='Furry（兽人）')content.append(el('small','Furry 标签还会经过内置的兽人特征判断。'));
 }
 promptExamples.forEach(([name],i)=>tabs.append(button(name,()=>show(i))));
 show(0);
 return guide;
}

let selectedScheme;
function currentScheme(info){
 return info.list.find(x=>x.id===selectedScheme)||info.list.find(x=>x.id===info.last)||info.list[0];
}
async function schemesPanel(saved=false){
 const info=await api('schemes',{edit:true}),d=modal('分类方案');
 const field=(id,placeholder='',value='')=>{
  const input=el('input');input.id=id;input.placeholder=placeholder;input.value=value||'';return input;
 };
 const blank=()=>({name:'',labels:[],model:'siglip'});
 let draft=structuredClone(currentScheme(info)||blank()),modified=false;
 const row=el('div',null,'line'),pick=el('select'),name=field('schemeName','方案名称'),model=el('select'),
 note=el('p'),choices=el('section'),add=field('newTagName','已有标签或新名称'),catalog=el('datalist'),
 status=el('small',saved?'方案已保存。':''),next=button('前往 AI 识别',()=>{selectedScheme=draft.id;return aiPanel()});
 pick.id='schemePick';model.id='tagModel';choices.id='tagChoices';
 pick.setAttribute('aria-label','选择方案');name.setAttribute('aria-label','方案名称');
 model.setAttribute('aria-label','识别模型');status.setAttribute('role','status');
 options(pick,Object.fromEntries(info.list.map(s=>[s.id,s.name])),'新方案');
 options(model,tagModels);
 catalog.id='vocabulary';add.setAttribute('list',catalog.id);
 const vocabulary=[...info.options];
 for(const label of vocabulary)catalog.append(new Option(label,label));
 const dirty=()=>{modified=true;status.textContent='有未保存的修改';next.hidden=true};
 const discard=()=>!modified||confirm('放弃本次未保存的修改？');
 function draw(){
  // Switching schemes must not carry local candidate names into another draft.
  if(catalog.options.length!==vocabulary.length)
   catalog.replaceChildren(...vocabulary.map(n=>new Option(n,n)));
  next.hidden=modified||!draft.id||!draft.labels.length;
  pick.value=draft.id||'';name.value=draft.name;model.value=draft.model;
  choices.replaceChildren();
  note.textContent=(model.value==='siglip'?'分段比较名称和说明的画面相似度，负例单独比较。建议填写简短画面特征。':
   '逐组向本地视觉模型提供名称、说明和排除条件，按编号选标。')+' 排除可能失效，建议均未校准。'+
   (model.value==='qwen4'&&!info.largeReady?' 4B 尚未安装，请先运行 install_qwen4.bat 或切换模型。':'');
  const archive=draft.labels.filter(t=>!t.search);
  if(!draft.labels.length)choices.append(el('p','请至少勾选一个标签，或在上方新建。'));
  for(const t of [...archive,...draft.labels.filter(x=>x.search)]){
   const i=draft.labels.indexOf(t),line=el('div',null,'candidate'),pos=archive.indexOf(t);
   const label=field('label'+i,'标签名称',t.name),path=field('path'+i,'默认同名子目录',t.path);
   const [hint,exclude]=examples[draft.model],desc=field('hint'+i,hint,t.hint),neg=field('exclude'+i,exclude,t.exclude);
   const use=el('select');options(use,{archive:'参与归档',search:'仅用于搜索'});use.value=t.search?'search':'archive';
   path.disabled=!!t.search;
   for(const [input,k,title] of [[label,'name','标签名'],[path,'path','子目录'],[desc,'hint','识别说明'],[neg,'exclude','排除条件']]){
    input.setAttribute('aria-label',title);input.title=title;input.oninput=()=>{t[k]=input.value;dirty()};
   }
   use.onchange=()=>{t.search=use.value==='search';dirty();draw()};
   const shift=delta=>{
    const j=draft.labels.indexOf(archive[pos+delta]);
    [draft.labels[i],draft.labels[j]]=[draft.labels[j],draft.labels[i]];dirty();draw();
   };
   const up=button('↑',()=>shift(-1)),down=button('↓',()=>shift(1));
   up.disabled=pos<=0;down.disabled=pos<0||pos===archive.length-1;
   line.append(el('b',pos<0?'检索':String(pos+1)),label,use,path,up,down,button('移出',()=>{
    draft.labels.splice(i,1);dirty();draw()
   }),desc,neg);choices.append(line);
  }
 }
 function addLabel(){
  const n=add.value.trim();if(!n)return;
  if(draft.labels.some(t=>t.name===n))throw Error('已在方案中');
  draft.labels.push({name:n});add.value='';dirty();draw()
 }
 async function save(){
  if(modified||!draft.id){
   draft=await api('schemes/save',draft);
   if(!taskView)await refresh();
  }
  selectedScheme=draft.id;
  await schemesPanel(true);
 }
 function selectScheme(scheme){
  if(discard()){draft=structuredClone(scheme||blank());modified=false;status.textContent=''}
  draw();
 }
 pick.onchange=()=>selectScheme(info.list.find(s=>s.id==pick.value));
 name.oninput=()=>{draft.name=name.value;dirty()};
 model.onchange=()=>{draft.model=model.value;dirty();draw()};
 add.onkeydown=e=>{if(e.key==='Enter')addLabel()};
 row.append(pick,button('空白新建',()=>selectScheme()),
  button('复制',()=>{draft={...draft,id:null,name:draft.name+' 副本'};dirty();draw()}),
  button('删除方案',async()=>{if(draft.id&&confirm('仅删除此方案，保留图片和审核历史？')){
   await api('schemes/save',{...draft,delete:true});await schemesPanel()
  }}));
 row.append(button('清理方案与标签',()=>{if(discard())return catalogPanel(true)}));
 const survey=samplePanel(info.scopes,()=>draft.labels,(labels,append)=>{
  if(append){
   const names=new Set(draft.labels.map(t=>t.name.trim().toLowerCase()));
   const missing=labels.filter(t=>!names.has(t.name.toLowerCase()));
   if(!missing.length)return false;
   draft.labels.push(...missing);
   dirty();draw();
   choices.lastElementChild?.scrollIntoView({block:'nearest'});
   return true;
  }
  if(!discard())return false;
  const used=new Set([...info.reservedNames,...info.list.map(s=>s.name)]);
  let title='抽样推荐方案';
  for(let i=2;used.has(title);i++)title='抽样推荐方案 '+i;
  draft={...blank(),name:title,labels};
  dirty();draw();name.focus();
  return true;
 });
 const actions=el('div',null,'scheme-actions');
 actions.append(button('保存方案',save,'primary'),next,status);
 d.append(el('p','保存方案后，到「AI 识别」选择索引并启动任务。'),
  survey,row,name,el('b','识别模型'),model,note,promptGuide(),el('h3','候选标签 · 归档顺序从上到下'),
  el('small','上排填写名称、用途和子目录，下排填写可选说明和排除条件。'),catalog,add,
  button('新建并勾选',addLabel),button('全选已有标签',()=>{
   for(const n of vocabulary)if(!draft.labels.some(t=>t.name===n))draft.labels.push({name:n});dirty();draw()
  }),button('清空',()=>{draft.labels=[];dirty();draw()}),choices,actions);
 draw();
}
async function aiPanel(run=null){
 const info=await api('schemes',{run}),d=modal('AI 识别');
 if(info.runs.length){
  const history=section(d,'继续或重试历史任务（沿用原方案）');
  history.open=!!run||!info.list.length;
  for(const r of info.runs){
   history.append(el('p','任务 #'+r.id+' · 索引 #'+r.task+' · '+r.name+' v'+r.revision));
   if(r.resume)history.append(button('按原方案继续',()=>analyzeTask(r.task,null,{resume:r.id}),'write-action'));
   if(r.failed)history.append(button('仅重试失败图片',()=>analyzeTask(r.task,r.id),'write-action'));
  }
 }
 if(run){
  if(!info.runs.length)d.append(el('p','该任务已无可继续或重试的图片。'));
  d.append(button('查看全部识别任务',()=>aiPanel()));
  return;
 }
 if(!info.list.length){
  d.append(el('p','还没有分类方案，请先创建并保存。'),button('前往分类方案',()=>schemesPanel(),'primary'));
  return;
 }
 const pick=el('select'),summary=el('div',null,'scheme-summary'),profile=el('select'),tasks=el('section');
 pick.id='aiScheme';pick.setAttribute('aria-label','已保存的分类方案');
 options(pick,Object.fromEntries(info.list.map(s=>[s.id,s.name])));
 pick.value=currentScheme(info).id;
 profile.id='tagProfile';profile.setAttribute('aria-label','运行模式');
 options(profile,{standard:'标准',light:'低占用'});
 d.append(el('b','已保存的分类方案'),pick,summary,el('h3','运行模式'),profile,
  tagOption('forceTags','强制重新识别（仅本次）',false),el('h3','选择索引 · 跳过已确认图片'),tasks);
 function drawTasks(){
  const s=info.list.find(x=>x.id==pick.value);
  summary.replaceChildren(el('b',tagModels[s.model]),el('p','版本 '+s.revision+' · '+s.labels.length+' 个候选标签'));
  if(s.labels.length){
   const labels=section(summary,'查看标签和归档顺序');
   for(const t of [...s.labels.filter(t=>t.path),...s.labels.filter(t=>!t.path)]){
    labels.append(el('p',t.name+' → '+(t.path||'仅用于搜索')));
    if(t.hint)labels.append(el('div','识别说明：'+t.hint,'tag-hint'));
    if(t.exclude)labels.append(el('div','排除条件：'+t.exclude,'tag-hint'));
   }
  }
  tasks.replaceChildren();
  if(!s.labels.length){
   tasks.append(el('p','此方案没有候选标签，请先在「分类方案」中添加并保存。'));
   return;
  }
  const unavailable=s.model==='qwen4'&&!info.largeReady;
  if(unavailable)summary.append(el('p','4B 尚未安装，请先安装或选择其他方案。','risk'));
  if(!info.tasks.length)tasks.append(el('p','暂无待识别图片。请先建立索引，或选中已确认图片重审。'));
  for(const item of info.tasks){
   const row=el('div',null,'ai-index');
   row.append(el('b',item.roots.join('、')),el('p',item.total+' 张 · HEIC '+item.heic+
    (item.state==='cancelled'?' · 已取消，仅已保存部分':'')+
    (!$('forceTags').checked&&item.key===s.id?' · 可复用 '+(item.total-item.pending)+' 张':'')));
   if(!unavailable)row.append(button('预览打标签 #'+item.task,()=>analyzeTask(item.task,null,
    {scheme:s.id,lowUsage:profile.value==='light',force:$('forceTags').checked}),'primary write-action'));
   row.append(button('导入旧确认',async()=>{
    if(confirm('按同名标签导入旧分类建议？仅处理无新版记录的图片。未映射项待补选，所有目标仍需确认。')){
     const result=await api('schemes/import',{id:s.id,task:item.task});
     $('modal').close();await loadWorkspace();toast('已导入 '+result.count+' 条历史建议')
    }
   },'write-action'));
   tasks.append(row);
  }
 }
 pick.onchange=()=>{selectedScheme=Number(pick.value);drawTasks()};
 $('forceTags').onchange=drawTasks;
 drawTasks();
}
$('plans').onclick=()=>schemesPanel();
$('ai').onclick=()=>aiPanel();
$('boardHome').onclick=async()=>{await clearFilters();$('grid').scrollIntoView({block:'nearest'})};
async function analyzeTask(task,retry=null,settings={}){
 const request={task,retry,...settings},plan=await api('ai/preview',request),s=plan.scheme;
 if(!confirm('索引 #'+task+' · '+plan.roots.join('、')+'\n'+s.name+' v'+s.revision+' · '+plan.count+' 张 · '+tagModels[s.model]+
  (plan.lowUsage?' · 低占用':' · 标准')+(plan.force?' · 强制重算':'')+'\n'+s.labels.map(t=>t.name+' → '+(t.path||'仅搜索')).join('\n')+
  '\n排除条件可能失效。仅生成建议，保留人工记录，不移动文件。开始识别？'))return;
 await startTask('ai/start',{...request,plan});
}
