'use strict';
const examples={
 siglip:['同一角色的正面、侧面、背面三视图，旁边有配色色块','单幅场景插画、聊天贴图'],
 qwen:['选择展示角色不同视角或局部设计细节的图片','仅有单幅头像时不选'],
 qwen4:['结合多视图、局部结构细节及配色图例判断是否为角色设计资料','多个无关角色同框且没有设计分解时不选']
};
// Ordered by archive priority. Loading always creates a separate draft.
const dailyPreset=[
 ["票据凭证","以支付成功、订单凭据、发票、收据、证件或实体票为主体","商品详情、普通二维码或聊天转账提及"],
 ["游戏画面","游戏实机画面，有角色操作、战斗界面或游戏菜单","游戏宣传插画、视频列表"],
 ["截图","整幅为手机或电脑界面，含状态栏、聊天气泡、画布工具栏或导航","实拍显示器、纸面、单独导出的画作"],
 ["文档资料","主体是书页、试卷、笔记、表格、课件、板书或技术资料","普通聊天文字、街头招牌、票据"],
 ["兽装照片","实拍拟人动物毛装、兽装头套或穿兽装的人，可见毛绒材质和真实环境","插画、真实动物、普通玩偶"],
 ["表情贴图","独立聊天贴纸、夸张情绪小图或配文梗图","聊天窗口、完整角色立绘或普通头像"],
 ["兽人插画","手绘或数字绘制的拟人动物角色、兽人立绘、头像、线稿或设定图","兽装实拍、软件界面、表情贴纸"],
 ["卫衣","实拍连帽卫衣，衣服本身是展示主体","仅穿着卫衣的人像、绘画、购物截图"],
 ["美食","以餐食、零食、饮品为主体的实拍","菜单、包装广告、应用截图"],
 ["宠物","实拍猫狗、鸟、爬行动物或野生动物","兽装、玩具、绘画"],
 ["人像","实拍人物肖像、自拍或合影，人物为主体","兽装、路人背景、仅出现手、屏幕内人物"],
 ["交通工具","实拍车辆、列车、船舶或飞机，以交通工具为重点","街景中的远处车辆、模型玩具"],
 ["城市建筑","实拍建筑、校园、街道、桥梁或城市天际线","室内物品特写、仅为人物背景的楼房"],
 ["自然风光","自然景观为主的天空、山林、湖海、岩岸或草地","城市楼群占主体、动物特写"],
 ["物品","实拍设备、工具、商品或日用品，以单件物品为主","食品、票据、卫衣、交通工具、兽装、文档和界面截图"]
];
const originalPreset=[
 ["兽人插画","兽人插画 手绘或数字绘画作品、furry角色插图",""],
 ["人像","人物肖像、自拍或人物特写","手绘或数字绘画作品、兽人插画、兽人cosplay"],
 ["城市建筑","楼宇、街道、桥梁或城市天际线",""],
 ["截图","手机或电脑软件界面截图",""],
 ["宠物","宠物 猫、狗猫狗、鸟类或野生动物的照片","手绘或数字绘画作品、兽人插画"],
 ["兽装照片","毛绒服装照片，兽人cosplay照片","手绘或数字绘画作品"],
 ["物品","商品、设备或日用品特写照片",""],
 ["美食","美食、食物的照片",""],
 ["交通工具","交通工具 汽车、地铁、火车、飞机的照片",""],
 ["表情贴图","聊天表情贴纸或搞笑表情包",""],
 ["文档资料","书页、文档、笔记或表格、课堂投影、课件或教学板书",""],
 ["自然风光","山川、湖海、森林等自然景色",""],
 ["游戏画面","电子游戏截图",""],
 ["票据凭证","证件、发票、收据、车票或订单凭证",""],
 ["卫衣","连帽卫衣为主体的照片","手绘或数字绘画作品"]
];
const schemeTemplates=new Map([
 ['original',['自用原版',originalPreset]],
 ['daily',['日常与兽装',dailyPreset]],
 ['phone',['手机相册', ['票据凭证','截图','文档资料','人像','宠物','美食','城市建筑','自然风光','物品']]],
 ['art',['兽设与创作',['截图','兽装照片','表情贴图',
  ['角色设定图','多视角立绘、配色卡或角色结构分解','普通单幅插画'],
  ['线稿草图','未上色的手绘轮廓、草稿或练习','完整上色作品、软件界面'],
  '兽人插画',['其他插画','非兽人的手绘、漫画或数字绘画','实拍、截图、兽人作品']]]],
 ['records',['截图与资料',['票据凭证','游戏画面',
  ['聊天记录','以聊天气泡、消息列表和对话为主体','独立贴图、动态信息流'],
  ['地图路线','地图导航、位置标记、运动轨迹','实拍街景'],
  ['购物页面','含商品价格、详情与购买按钮的页面','订单凭证、实物照片'],
  '文档资料','截图']]],
 ['travel',['旅行随拍',['票据凭证','截图','人像','美食','交通工具','城市建筑','自然风光','宠物']]]
]);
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
function openSchemes(){
 return perform('加载分类方案',schemesPanel);
}
async function schemesPanel(){
 const info=await api('schemes',{edit:true}),d=modal('分类方案');
 const field=(id,placeholder='',value='')=>{
  const input=el('input');input.id=id;input.placeholder=placeholder;input.value=value||'';return input;
 };
 const blank=()=>({name:'',labels:[],model:'siglip'});
 let draft=structuredClone(currentScheme(info)||blank()),modified=false;
 schemeDraft=()=>$('modal').open&&$('body').contains(name)&&modified;
 const row=el('div',null,'line'),pick=el('select'),name=field('schemeName','方案名称'),
 choices=el('section'),add=field('newTagName','已有标签或新名称'),catalog=el('datalist'),
 status=el('small'),next=button('前往 AI 识别',()=>{selectedScheme=draft.id;return aiPanel()});
 pick.id='schemePick';choices.id='tagChoices';
 pick.setAttribute('aria-label','选择方案');name.setAttribute('aria-label','方案名称');
 status.setAttribute('role','status');
 let templateKey='';
 function fillPicker(){
  options(pick,Object.fromEntries(info.list.map(s=>[s.id,s.name])),'新方案');
  for(const [key,[title,labels]] of schemeTemplates){
   pick.add(new Option('（预设）'+title+' · '+labels.length+' 类',key));
  }
 }
 fillPicker();
 catalog.id='vocabulary';add.setAttribute('list',catalog.id);
 const vocabulary=[...info.options];
 for(const label of vocabulary)catalog.append(new Option(label,label));
 const dirty=()=>{clearNotice();modified=true;status.textContent='有未保存的修改';next.hidden=true};
 const discard=()=>!modified||confirm('放弃本次未保存的修改？');
 function draw(){
  // Switching schemes must not carry local candidate names into another draft.
  if(catalog.options.length!==vocabulary.length)
   catalog.replaceChildren(...vocabulary.map(n=>new Option(n,n)));
  next.hidden=modified||!draft.id||!draft.labels.length;
  pick.value=draft.id||templateKey;row.querySelector('[data-delete]').disabled=!draft.id;name.value=draft.name;
  choices.replaceChildren();
  const archive=draft.labels.filter(t=>!t.search);
  if(!draft.labels.length)choices.append(el('p','请至少勾选一个标签，或在上方新建。'));
  for(const t of [...archive,...draft.labels.filter(x=>x.search)]){
   const i=draft.labels.indexOf(t),line=el('div',null,'candidate'),pos=archive.indexOf(t);
   const label=field('label'+i,'标签名称',t.name),path=field('path'+i,'默认同名子目录',t.path);
   const desc=field('hint'+i,'识别说明，例如角色三视图',t.hint),neg=field('exclude'+i,'排除条件，例如单幅头像',t.exclude);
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
  const n=add.value.trim();
  if(!n||draft.labels.some(t=>t.name===n)){
   add.focus();return toast(n?'此标签已在方案中':'请先填写标签名称','error');
  }
  draft.labels.push({name:n});add.value='';dirty();draw()
 }
 const save=button('保存方案',()=>perform('保存方案',async stage=>{
  if(!modified&&draft.id){selectedScheme=draft.id;return}
  save.disabled=true;save.textContent='保存中…';
  try{
   draft=await api('schemes/save',draft);
   selectedScheme=draft.id;templateKey='';modified=false;
   info.list=info.list.filter(s=>s.id!==draft.id);
   info.list.push(structuredClone(draft));
   fillPicker();
   for(const {name} of draft.labels)if(!info.options.includes(name)){
    info.options.push(name);catalog.append(new Option(name,name));
   }
   status.textContent='';draw();
   if(!taskView){stage('刷新图库','方案已保存');await refresh()}
  }finally{save.disabled=false;save.textContent='保存方案'}
 },'方案已保存'),'primary');
 function selectScheme(scheme){
  if(discard()){templateKey='';clearNotice();draft=structuredClone(scheme||blank());modified=false;status.textContent=''}
  draw();
 }
 pick.onchange=()=>{
  const key=pick.value;
  if(!schemeTemplates.has(key))return selectScheme(info.list.find(s=>s.id==key));
  if(!discard()){pick.value=draft.id||templateKey;return}
  const [title,entries]=schemeTemplates.get(key),base=title+' '+entries.length+' 类';
  const used=new Set([...info.reservedNames,...info.list.map(s=>s.name)]);
  let unique=base;
  for(let i=2;used.has(unique);i++)unique=base+' '+i;
  const labels=entries.map(entry=>{
   const [name,hint,exclude]=typeof entry==='string'?dailyPreset.find(t=>t[0]===entry):entry;
   return {name,hint,exclude,path:name};
  });
  templateKey=key;
  draft={name:unique,model:'qwen4',labels};
  dirty();draw();choices.scrollTop=0;
 };
 name.oninput=()=>{draft.name=name.value;dirty()};
 add.onkeydown=e=>{if(e.key==='Enter')addLabel()};
 row.append(pick,button('空白新建',()=>selectScheme()),
  button('复制',()=>{templateKey='';draft={...draft,id:null,name:draft.name+' 副本'};dirty();draw()}),
  button('删除方案',async()=>{if(draft.id&&confirm('仅删除此方案，保留图片和审核历史？')){
   await perform('删除方案',async stage=>{
    await api('schemes/save',{...draft,delete:true});stage('刷新方案列表','方案已删除');await schemesPanel()
   },'方案已删除')
  }}));
 row.lastElementChild.dataset.delete='';
 row.append(button('清理方案与标签',()=>{if(discard())return catalogPanel(true)}));
 const survey=samplePanel(info.scopes,()=>draft.labels,(labels,append,model)=>{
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
  templateKey='';draft={...blank(),name:title,labels,model};
  dirty();draw();name.focus();
  return true;
 });
 const actions=el('div',null,'scheme-actions');
 actions.append(save,next,status);
 d.append(el('p','保存方案后，到「AI 识别」选择模型和索引并启动任务。'),
  survey.jump,survey,row,name,promptGuide(),el('h3','候选标签 · 归档顺序从上到下'),
  el('small','上排填写名称、用途和子目录，下排填写可选说明和排除条件。'),catalog,add,
  button('新建并勾选',addLabel),button('全选已有标签',()=>{
   for(const n of vocabulary)if(!draft.labels.some(t=>t.name===n))draft.labels.push({name:n});dirty();draw()
  }),button('清空',()=>{draft.labels=[];dirty();draw()}),choices,actions);
 draw();
}
function aiPanel(run=null){
 return perform('加载识别设置',()=>showAI(run));
}
async function showAI(run){
 const info=await api('schemes',{run}),d=modal('AI 识别');
 d.append(button('模型管理',openModels));
 if(info.runs.length){
  const history=section(d,'继续或重试历史任务（沿用原方案）');
  history.open=!!run||!info.list.length;
  for(const r of info.runs){
   history.append(el('p','任务 #'+r.id+' · 索引 #'+r.task+' · '+r.name+' v'+r.revision+' · '+tagModels[r.model]));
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
  d.append(el('p','还没有分类方案，请先创建并保存。'),button('前往分类方案',openSchemes,'primary'));
  return;
 }
 const pick=el('select'),summary=el('div',null,'scheme-summary'),profile=el('select'),tasks=el('section');
 pick.id='aiScheme';pick.setAttribute('aria-label','已保存的分类方案');
 options(pick,Object.fromEntries(info.list.map(s=>[s.id,s.name])));
 pick.value=currentScheme(info).id;
 const model=el('select'),note=el('div'),sample=el('div');
 model.id='tagModel';model.setAttribute('aria-label','识别模型');
 options(model,tagModels);
 model.value=(info.last===currentScheme(info).id&&info.lastModel)||currentScheme(info).model;
 const help=section(sample,'查看当前模型的填写示例');
 const example=el('p');help.append(example);
 profile.id='tagProfile';profile.setAttribute('aria-label','运行模式');
 options(profile,{standard:'标准',light:'低占用'});
 const schemeLabel=el('label','已保存的分类方案','ai-scheme-label');
 schemeLabel.htmlFor=pick.id;
 d.append(schemeLabel,pick,summary,el('h3','识别模型'),model,note,sample,el('h3','运行模式'),profile,
  tagOption('forceTags','强制重新识别（仅本次）',false),el('h3','选择索引 · 跳过已确认图片'),tasks);
 function drawTasks(){
  const s=info.list.find(x=>x.id==pick.value);
  summary.replaceChildren(el('b','版本 '+s.revision+' · '+s.labels.length+' 个候选标签'));
  const assist=section(summary,'来源辅助 · '+({legacy:'现有逻辑',display:'仅展示来源',assist:'新辅助规则'}[info.sourceMode]));
  const mode=el('select'),roles=new Map();
  options(mode,{legacy:'现有逻辑',display:'仅展示来源',assist:'新辅助规则（实验）'});
  mode.value=info.sourceMode;
  assist.append(mode,el('p','模式对当前工程生效。为本方案明确指定画面角色，未绑定的标签不做来源加分。'));
  for(const t of s.labels){
   const role=sourcePick(t.name,[...sourceVisual.slice(0,5),'活动线索'],info.bindings[s.id]?.[info.tagIds[t.name]],'不绑定');
   roles.set(t.name,role);assist.append(el('label',t.name),role);
  }
  assist.append(button('保存辅助设置',async()=>{
   await saveSource(state.revision,{action:'mode',scheme:s.id,mode:mode.value,
     roles:Object.fromEntries([...roles].map(([name,role])=>[name,role.value]))});
   await aiPanel();
  },'write-action'));
  const needed=model.value==='qwen4'?'qwen4':'qwen';
  const missing=(info.missing||[]).filter(key=>key==='siglip'||key===needed);
  const unavailable=missing.length>0||(needed==='qwen4'&&!info.largeReady);
  note.replaceChildren(el('p',model.value==='siglip'?'比较画面与标签、简短说明及负例的相似度。':'按候选标签、说明和排除条件看图选标。'));
  if(missing.length)note.append(el('p','请先在模型管理中下载 '+missing.map(key=>({siglip:'SigLIP 2',qwen:'Qwen3-VL 2B',qwen4:'Qwen3-VL 4B'})[key]).join('、'),'risk'));
  else if(unavailable)note.append(el('p','请运行 install_qwen4.bat 安装量化依赖，或选择其他模型。','risk'));
  const [hint,exclude]=examples[model.value];
  example.textContent='识别说明：'+hint+'。排除条件：'+exclude+'。';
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
  if(!info.tasks.length)tasks.append(el('p','暂无待识别图片。请先建立索引，或选中已确认图片重审。'));
  if(info.tasks.length&&!unavailable){
   tasks.append(button('仅识别当前筛选',()=>analyzeTask('all',null,
    {filter:{...filter},scheme:s.id,tagModel:model.value,lowUsage:profile.value==='light',force:$('forceTags').checked}),'write-action'));
   const total=info.tasks.reduce((n,t)=>n+t.total,0);
   tasks.append(button('识别全部索引 · '+total+' 张',()=>analyzeTask('all',null,
    {scheme:s.id,tagModel:model.value,lowUsage:profile.value==='light',force:$('forceTags').checked}),'primary write-action'));
  }
  for(const item of info.tasks){
   const row=el('div',null,'ai-index');
   row.append(el('b',item.roots.join('、')),el('p',item.total+' 张 · HEIC '+item.heic+
    (item.state==='cancelled'?' · 已取消，仅已保存部分':'')+
    (!$('forceTags').checked&&item.key===s.id&&model.value===info.lastModel?' · 可复用 '+(item.total-item.pending)+' 张':'')));
   if(!unavailable)row.append(button('预览打标签 #'+item.task,()=>analyzeTask(item.task,null,
    {scheme:s.id,tagModel:model.value,lowUsage:profile.value==='light',force:$('forceTags').checked}),'primary write-action'));
   row.append(button('导入旧确认',async()=>{
    if(confirm('按同名标签导入旧分类建议？仅处理无新版记录的图片。未映射项待补选，所有目标仍需确认。')){
     await perform('导入旧确认',async stage=>{
      const result=await api('schemes/import',{id:s.id,task:item.task});
      $('modal').close();stage('刷新图库','旧确认已导入');await loadWorkspace();return result;
     },result=>'已导入 '+result.count+' 条历史建议')
    }
   },'write-action'));
   tasks.append(row);
  }
 }
 pick.onchange=()=>{selectedScheme=Number(pick.value);drawTasks()};
 model.onchange=$('forceTags').onchange=drawTasks;
 drawTasks();
}
$('plans').onclick=openSchemes;
$('ai').onclick=()=>aiPanel();
$('boardHome').onclick=async()=>{await clearFilters();$('grid').scrollIntoView({block:'nearest'})};
function analyzeTask(task,retry=null,settings={}){
 return perform('预览识别任务',stage=>previewRecognition(task,retry,settings,stage));
}
async function previewRecognition(task,retry,settings,stage){
 const request={task,retry,...settings},plan=await api('ai/preview',request),s=plan.scheme;
 if(!confirm((task==='all'?(plan.scopeDigest?'仅当前筛选 · ':'全部索引 · ' )+plan.batches.length+' 批':'索引 #'+task)+' · '+plan.roots.join('、')+'\n'+s.name+' v'+s.revision+' · '+plan.count+' 张 · '+tagModels[s.model]+
  (plan.lowUsage?' · 低占用':' · 标准')+(plan.force?' · 强制重算':'')+'\n'+s.labels.map(t=>t.name+' → '+(t.path||'仅搜索')).join('\n')+
  '\n排除条件可能失效。仅生成建议，保留人工记录，不移动文件。开始识别？'))return;
 stage('启动 AI 识别');
 await startTask('ai/start',{...request,plan},stage);
}
