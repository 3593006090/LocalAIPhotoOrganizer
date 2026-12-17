'use strict';
const examples={
 siglip:['同一角色的正面、侧面、背面三视图，旁边有配色色块','单幅场景插画、聊天贴图'],
 qwen:['选择展示角色不同视角或局部设计细节的图片','仅有单幅头像时不选'],
 qwen4:['结合多视图、局部结构细节及配色图例判断是否为角色设计资料','多个无关角色同框且没有设计分解时不选']
};
async function schemesPanel(key,run=false){
 const info=await api('schemes'),d=modal('分类方案与本地识别');
 let draft=info.list.find(x=>x.id===key)||info.list.find(x=>x.id===info.last)||info.list[0];
 const field=(id,placeholder='',value='')=>{
  const input=el('input');input.id=id;input.placeholder=placeholder;input.value=value||'';return input;
 };
 const blank=()=>({name:'',labels:[],model:'siglip'});
 draft=structuredClone(draft||blank());
 const row=el('div',null,'line'),pick=el('select'),name=field('schemeName','方案名称'),model=el('select'),
 note=el('p'),choices=el('section'),add=field('newTagName','已有标签或新名称'),catalog=el('datalist'),
 profile=el('select'),tasks=el('section'),status=el('small');
 pick.id='schemePick';model.id='tagModel';choices.id='tagChoices';profile.id='tagProfile';
 options(pick,Object.fromEntries(info.list.map(s=>[s.id,s.name])),'新方案');
 options(model,tagModels);options(profile,{standard:'标准',light:'低占用'});
 catalog.id='vocabulary';add.setAttribute('list',catalog.id);
 for(const label of info.options)catalog.append(new Option(label,label));
 const dirty=()=>{status.textContent='有未保存的修改，启动前会先保存。';tasks.querySelectorAll('small').forEach(x=>x.textContent='')};
 const discard=()=>!status.textContent.startsWith('有未')||confirm('放弃本次未保存的修改？');
 function draw(){
  if($('forceTags').onchange)$('forceTags').onchange();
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
  if(status.textContent.startsWith('有未')||!draft.id){
   draft=await api('schemes/save',draft);
   status.textContent='已保存';if(!taskView)await refresh();
  }
  return draft.id;
 }
 pick.onchange=()=>{if(discard()){draft=structuredClone(info.list.find(s=>s.id==pick.value)||blank());status.textContent=''}draw()};
 name.oninput=()=>{draft.name=name.value;dirty()};
 model.onchange=()=>{draft.model=model.value;dirty();draw()};
 add.onkeydown=e=>{if(e.key==='Enter')addLabel()};
 row.append(pick,button('空白新建',()=>{if(discard()){draft=blank();status.textContent='';draw()}}),
  button('复制',()=>{draft={...draft,id:null,name:draft.name+' 副本'};dirty();draw()}),
  button('删除方案',async()=>{if(draft.id&&confirm('仅删除此方案，保留图片和审核历史？')){
   await api('schemes/save',{...draft,delete:true});await schemesPanel()
  }}));
 d.append(row,name,el('b','识别模型'),model,note,el('h3','候选标签 · 归档顺序从上到下'),
  el('small','上排填写名称、用途和子目录，下排填写可选说明和排除条件。'),catalog,add,
  button('新建并勾选',addLabel),button('全选已有标签',()=>{
   for(const n of info.options)if(!draft.labels.some(t=>t.name===n))draft.labels.push({name:n});dirty();draw()
  }),button('清空',()=>{draft.labels=[];dirty();draw()}),choices,
  button('保存方案',async()=>schemesPanel(await save()),'primary'),status,
  el('h3','启动识别 · 跳过已确认图片'),profile,tagOption('forceTags','强制重新识别（仅本次）',false),tasks);
 draw();
 if(!info.tasks.length)tasks.append(el('p','暂无待识别图片。请先建立索引，或选中已确认图片重审。'));
 for(const item of info.tasks){
  const cache=el('small','');
  cache.dataset.key=item.key;cache.dataset.count='可复用 '+(item.total-item.pending)+' 张';
  tasks.append(el('p',item.roots.join('、')+' · '+item.total+' 张 · HEIC '+item.heic+(item.state==='cancelled'?' · 已取消，仅已保存部分':'')),cache,
   button('预览打标签 #'+item.task,async()=>analyzeTask(item.task,null,{scheme:await save(),lowUsage:profile.value==='light',force:$('forceTags').checked}),'primary'),
   button('导入旧确认',async()=>{
    if(confirm('按同名标签导入旧分类建议？仅处理无新版记录的图片。未映射项待补选，所有目标仍需确认。')){
     const result=await api('schemes/import',{id:await save(),task:item.task});
     $('modal').close();await refresh();toast('已导入 '+result.count+' 条历史建议')
    }
   }));
 }
 $('forceTags').onchange=()=>tasks.querySelectorAll('small').forEach(x=>x.textContent=(!$('forceTags').checked&&!status.textContent.startsWith('有未')&&x.dataset.key==draft.id)?x.dataset.count:'');
 $('forceTags').onchange();
 if(run&&info.list.length)tasks.scrollIntoView();
}
$('plans').onclick=()=>schemesPanel();
$('ai').onclick=()=>schemesPanel(null,true);
$('boardHome').onclick=async()=>{await clearFilters();$('grid').scrollIntoView({block:'nearest'})};
async function analyzeTask(task,retry=null,settings={}){
 const request={task,retry,...settings},plan=await api('ai/preview',request),s=plan.scheme;
 if(!confirm('索引 #'+task+' · '+plan.roots.join('、')+'\n'+s.name+' v'+s.revision+' · '+plan.count+' 张 · '+tagModels[s.model]+
  (plan.lowUsage?' · 低占用':' · 标准')+(plan.force?' · 强制重算':'')+'\n'+s.labels.map(t=>t.name+' → '+(t.path||'仅搜索')).join('\n')+
  '\n排除条件可能失效。仅生成建议，保留人工记录，不移动文件。开始识别？'))return;
 await startTask('ai/start',{...request,plan});
}
