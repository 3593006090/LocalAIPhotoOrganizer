'use strict';
const $=id=>document.getElementById(id);
const [session,shortcut]=location.hash.slice(1).split(':');
const token=session||sessionStorage.getItem('session')||'';
sessionStorage.setItem('session',token);
const taskView=shortcut==='tasks'||(!session&&history.state?.taskView===true);
history.replaceState({taskView},'','/');
const classes={'01':'照片','02':'截图','03':'插画','04':'学习资料','05':'其他'};
const statusNames={pending:'待确认',confirmed:'已确认',ignored:'本次忽略',excluded:'永久排除'};
const actions={class:'修改并确认分类',confirm:'确认当前分类',pending:'标为待确认',ignore:'本次忽略',exclude:'永久排除',restore:'恢复显示',add:'添加标签',remove:'移除标签',create:'新建标签',rename:'更名',merge:'合并标签',delete:'删除标签'};
actions.reject='否认分类';
actions.judgeTags='审核 AI 标签';
const filter={page:0,pageSize:20,status:'',category:'',tag:'',q:''};
let state,focus,serial=0,detailSerial=0,noticeTimer,searchTimer,busy=false;
const selected=new Set(),photos=new Map();
let loadingPage=false;
function el(type,text,cls){
 const node=document.createElement(type);
 if(text!=null)node.textContent=text;
 if(cls)node.className=cls;
 return node;
}
function button(label,fn,cls){
 const b=el('button',label,cls);b.onclick=fn;return b;
}
function options(select,items,first){
 const fragment=document.createDocumentFragment();
 if(first)fragment.append(new Option(first,''));
 for(const [id,name] of Object.entries(items))fragment.append(new Option(name,id));
 select.replaceChildren(fragment);
}
function toast(msg){
 if($('modal').open){alert(msg);return}
 clearTimeout(noticeTimer);$('notice').textContent=msg;$('notice').hidden=false;
 noticeTimer=setTimeout(()=>$('notice').hidden=true,4500);
}
window.onunhandledrejection=e=>{toast(e.reason.message);e.preventDefault()};
async function api(route,data={}){
 const res=await fetch('/'+route,{method:'POST',headers:{'X-Review':token,'Content-Type':'application/json'},body:JSON.stringify(data)});
 if(!res.ok)throw Error((await res.json()).error);
 return route==='thumb'?res.blob():res.json();
}
function modal(title){
 $('heading').textContent=title;$('body').replaceChildren();
 if(!$('modal').open)$('modal').showModal();
 return $('body');
}
$('close').onclick=()=>$('modal').close();
// Leave browser connections available for navigation, status and pause during slow HEIC loads.
const previewQueue=[];
let loadingPreviews=0;
function drainPreviews(){
 while(loadingPreviews<2&&previewQueue.length){
  const {id,resolve,request}=previewQueue.shift();
  if(photos.get(id)!==request){resolve(null);continue}
  loadingPreviews++;
  api('thumb',{version:id,sha256:request.digest}).then(blob=>resolve(URL.createObjectURL(blob))).catch(()=>resolve(null))
   .finally(()=>{loadingPreviews--;drainPreviews()});
 }
}
function photo(id,priority=false){
 const img=el('img');img.alt='';img.decoding='async';img.setAttribute('aria-label','正在加载图片');
 if(!photos.has(id)){
  let resolve;
  const request=new Promise(done=>{resolve=done});
  request.digest=state?.items?.find(row=>row.version===id)?.sha256;
  photos.set(id,request);previewQueue.push({id,resolve,request});
 }
 if(priority){
  const index=previewQueue.findIndex(job=>job.request===photos.get(id));
  if(index>0)previewQueue.unshift(...previewQueue.splice(index,1));
 }
 drainPreviews();
 const pending=photos.get(id);
 pending.then(url=>{
  if(photos.get(id)!==pending)return;
  if(!url)photos.delete(id);
  img.removeAttribute('aria-label');
  if(url){img.src=url;img.alt='图片预览'}else img.alt='暂时无法预览';
 });
 return img;
}
function nav(id,field,items){
 const group=$(id);group.replaceChildren();
 for(const [key,name,count] of items){
  const b=button(name,()=>{filter[field]=key;reset()},filter[field]===key?'active':'');
  b.append(el('span',count));group.append(b);
 }
}
function reset(){filter.page=0;focus=null;selected.clear();return refresh()}
// Keep one in-flight read and only the latest pending interaction per route.
function latestRead(route){
 let active=null;
 return async(data,current)=>{
  if(active)await active.catch(()=>{});
  if(!current())return;
  const request=active=api(route,data);
  try{return await request}
  catch(error){if(current())throw error}
  finally{if(active===request)active=null}
 };
}
const readPage=latestRead('list'),readDetail=latestRead('detail'),readFeedback=latestRead('feedback');
function releasePhotos(visible){
 for(const [key,val] of photos)if(!visible.has(key)||visible.get(key)!==val.digest){
  val.then(u=>u&&URL.revokeObjectURL(u));photos.delete(key);
 }
}
function failedPage(){
 // Do not leave the previous page selectable under a different filter.
 detailSerial++;focus=null;
 selected.clear();
 if(state)state={...state,items:[],total:0};
 releasePhotos(new Map());
 $('grid').replaceChildren();$('detail').replaceChildren();
 $('total').textContent='';$('page').textContent='—';
 $('prev').disabled=$('next').disabled=true;
 $('select').textContent='全选本页';$('number').textContent='已选 0 张';
 $('empty').hidden=false;
 $('empty').replaceChildren(el('h2','图片列表加载失败'),button('重新加载',refresh,'primary'),button('清除筛选',clearFilters));
}
async function refresh(){
 const ticket=++serial;
 loadingPage=true;
 selected.clear();
 for(const box of $('grid').querySelectorAll('input:checked')){
  box.checked=false;box.closest('.card').classList.remove('picked');
 }
 $('bulk').hidden=true;
 lockWrites();
 let r;
 try{
  r=filter.semantic||filter.similar?await api('list',filter):await readPage({...filter},()=>ticket===serial);
 }catch(error){
  if(ticket!==serial)return;
  failedPage();
  throw error;
 }finally{
  if(ticket===serial){loadingPage=false;lockWrites()}
 }
 if(ticket!==serial)return;
 selected.clear();
 state=r;filter.page=r.page;
 updateSearchInfo();
 const s=r.statuses,n=(s.pending||0)+(s.confirmed||0);
 const tabs=[['','全部图片',n],['pending','待确认',s.pending||0],['confirmed','已确认',s.confirmed||0],['hidden','已忽略',(s.ignored||0)+(s.excluded||0)]];
 nav('statuses','status',tabs);
 nav('categories','category',[['','全部分类',n],...Object.entries({...classes,'00':'未分类'}).map(([k,v])=>[k,v,r.counts[k]||0])]);
 $('title').textContent=tabs.find(t=>t[0]===filter.status)[1];
 options($('filter'),r.tags,'全部标签');$('filter').value=filter.tag;
 $('total').textContent='共 '+r.total+' 张';$('page').textContent=(r.page+1)+' / '+Math.max(1,Math.ceil(r.total/r.pageSize));
 $('prev').disabled=!r.page;$('next').disabled=(r.page+1)*r.pageSize>=r.total;
 $('settings').textContent=r.config.roots?'更新索引':'建立索引';
 const grid=$('grid');grid.replaceChildren();
 if(!r.items.some(x=>x.version===focus))focus=r.items[0]?.version;
 const visible=new Map(r.items.filter(x=>x.status!=='excluded').map(x=>[x.version,x.sha256]));
 releasePhotos(visible);
 const cards=document.createDocumentFragment();
 for(const row of r.items){
  const id=row.version,card=el('article',null,'card'),box=el('input');
  card.dataset.id=id;card.tabIndex=0;box.type='checkbox';box.setAttribute('aria-label','选择 '+row.name);
  box.onclick=e=>e.stopPropagation();
  box.onchange=()=>{if(loadingPage||state!==r)return;if(box.checked)selected.add(id);else selected.delete(id);bulk()};
  card.onclick=()=>show(id);card.onkeydown=e=>{if(e.key==='Enter')show(id)};
  card.append(row.status==='excluded'?el('p','已排除'):photo(id,id===focus),box,el('p',row.name),el('small',(classes[row.category]||'未分类')+' · '+(row.rejected?'已否认 · 待复核':statusNames[row.status])));cards.append(card);
  if(row.score!=null)card.append(el('small','相似度 '+row.score.toFixed(3),'match'));
  if(filter.fromDate||filter.toDate)card.append(el('small',row.day+' · '+row.dateSource));
 }
 grid.append(cards);
 const empty=$('empty');empty.hidden=!!r.items.length;
 const start=!n&&!s.ignored&&!s.excluded;
 if(start&&s.trash){
  empty.replaceChildren(el('h2','图库中的图片已移至待删除'),el('p','可在文件整理记录中撤销移动。'),
   button('查看整理记录',()=>organizePanel(),'primary'));
 }else empty.replaceChildren(el('h2',start?'从一个图片目录开始':'没有符合条件的图片'),
 el('p',start?'先建立索引即可浏览图片。需要分类时，再点上方的“AI 打标签”。':'试试其他筛选条件。'),
 button(start?'设置图片目录':'清除筛选',start?settings:clearFilters,'primary'));
 bulk();lockWrites();await show(focus);
}
function clearFilters(){
 clearTimeout(searchTimer);
 Object.assign(filter,{status:'',category:'',q:'',tag:'',semantic:'',similar:0,fromDate:'',toDate:''});
 $('search').value='';$('mode').value='name';$('search').placeholder='搜索文件名';return reset();
}
function confidence(v){return v==null?'未校准':(v*100).toFixed(1)+'%'}
function reviewStatus(row){
 const last=row.history.find(r=>['reject','class','confirm','pending'].includes(r.action));
 return row.status==='pending'&&last?.action==='reject'?'已否认 · 待复核':statusNames[row.status];
}
function historyLine(r){
 const describe=s=>{const v=JSON.parse(s);return v.status?[classes[v.category]||'未分类',statusNames[v.status],...v.tags].join(' · '):Object.values(v).join('、')};
 const judgments=JSON.parse(r.after_json).judgments||[];
 return el('p',new Date(r.created.replace(' ','T')+'Z').toLocaleString()+' '+actions[r.action]+'：'+describe(r.before_json)+' → '+describe(r.after_json)+
  judgments.map(([name,value])=>' · '+(value?'确认':'否认')+'「'+name+'」').join(''));
}
function section(parent,name){
 const d=el('details');d.append(el('summary',name));parent.append(d);return d;
}
async function show(id){
 focus=id;const ticket=++detailSerial;
 for(const c of $('grid').children)c.classList.toggle('focus',Number(c.dataset.id)===id);
 const d=$('detail');d.replaceChildren(el('h2','图片详情'));
 if(!id){d.append(el('p','选择图片查看分类和审核记录','blank'));return}
 const item=state.items.find(x=>x.version===id);
 const preview=item&&!['excluded','ignored'].includes(item.status)?photo(id,true):null;
 if(preview)d.append(el('h3',item.name),preview);
 let row;
 try{row=await readDetail({version:id},()=>ticket===detailSerial)}
 catch(error){
  if(ticket===detailSerial)d.replaceChildren(el('p',error.message));
  return;
 }
 if(ticket!==detailSerial)return;
 if(!item||item.sha256!==row.sha256){
  d.replaceChildren(el('p','图片已变更，请点击“刷新图库”重新选择。'));return;
 }
 if(['excluded','ignored'].includes(row.status)){
  d.replaceChildren(el('h2','图片详情'));
  d.append(el('h3',row.name),el('p',statusNames[row.status]),button('恢复显示',()=>edit('restore',[id]),'primary'));lockWrites();return;
 }
 const choice=el('select');options(choice,classes,'请选择主分类');choice.value=row.category||'';
 if(!preview)d.append(el('h3',row.name),photo(id,true));
 else d.querySelector('h3').textContent=row.name;
 d.append(el('p',row.format+' · '+row.width+' × '+row.height+' · '+reviewStatus(row)),
 el('p',row.dateSource+' · '+(row.day||'未知')),button('查找相似图片',()=>similarTo(row),'similar'),
 el('h3','主分类'),choice,button('确认分类',()=>edit('class',[id],{category:choice.value}),'primary'),
 button('标为待确认',()=>edit('pending',[id])));
 const heading=el('div',null,'tag-heading');
 heading.append(el('h3','当前标签'),button('＋ 自定义标签',()=>customTags([id]),'quick-tags'));
 d.append(heading);
 for(const t of row.tags)d.append(button(t.name+' ×',()=>edit('remove',[id],{tag:t.id}),'chip'));
 const tag=el('select');options(tag,state.tags,'选择标签');
 d.append(tag,button('添加标签',()=>edit('add',[id],{tag:Number(tag.value)})),button('管理标签',manage));
 const tips=el('div');
 d.append(tips);
 setTimeout(()=>showFeedback(tips,row,ticket),250);
 const evidence=JSON.parse(row.evidence||'null');
 d.append(el('h3','AI 建议'),el('p',row.description||'尚未分析'));
 if(evidence){
  if(evidence.disputed?.length)d.append(el('p','不同帧的判断冲突，以下标签留待审核 · '+evidence.disputed.join('、')));
  d.append(el('p','主类置信度：'+confidence(row.confidence)));
  const why=section(d,'判断依据与各标签置信度');
  why.append(el('p','标签模型 · '+(evidence.needsTags?'Qwen 尚未完成，暂显示 SigLIP 2 建议':tagModels[evidence.tagModel]||'SigLIP 2')));
  why.append(el('p',evidence.reasons.join('、')||'视觉候选分差较大'),el('p',evidence.device?'有设备信息':'无设备信息'));
  if(row.second){const [code,f]=JSON.parse(row.second);why.append(el('p','复判：'+(classes[code]||'未知')+' · 兽人'+({Y:'是',N:'否',U:'未知'}[f])))}
  for(const t of row.predictions)why.append(el('p',t.name+' · '+({Y:'是',N:'否',U:'未知'}[t.decision])+' · '+confidence(t.confidence)));
 }
 const info=section(d,'文件路径与拍摄信息'),e=row.exif;
 for(const x of ['原文件名：'+row.original_name,'原路径：'+row.original_path,'当前路径：'+row.path,
 '拍摄时间：'+(e.capture_time||'未知'),'设备：'+([e.make,e.model,e.lens].filter(Boolean).join(' ')||'未知'),'方向：'+(e.orientation||'未知')])info.append(el('p',x));
 const log=section(d,'修改记录 ('+row.history.length+')');for(const record of row.history)log.append(historyLine(record));
 lockWrites();
}
async function showFeedback(box,row,ticket){
 if(ticket!==detailSerial||!box.isConnected)return;
 const version=row.version,revision=state.revision;
 let tips;
 try{tips=await readFeedback({version,revision},()=>ticket===detailSerial&&box.isConnected)}
 catch(error){
  if(ticket===detailSerial)box.append(el('p','暂时无法读取纠正建议，请刷新图库。'));
  return;
 }
 if(ticket!==detailSerial||!tips?.length||revision!==state.revision)return;
 box.append(el('h3','根据人工审核推荐'),el('p','仅供参考，确认后才会保存到这张图。'));
 for(const tip of tips){
  const basis=tip.exact?'内容完全相同的副本':tip.count+' 张不同的相似图片';
  const category=tip.action==='class';
  const label=category?'采纳分类 · '+classes[tip.category]:actions[tip.action]+' · '+tip.name;
  const extra=category?{category:tip.category}:{tag:tip.tag};
  const conflict=category&&row.candidate&&row.candidate!==tip.category;
  box.append(el('p',basis+(conflict?' · 与 AI 建议不同，请核对':'')),
   button(label,()=>edit(tip.action,[version],extra)));
 }
 lockWrites();
}
let bulkCatalog,bulkOperation;
function bulk(){
 $('bulk').hidden=!selected.size;$('number').textContent='已选 '+selected.size+' 张';
 for(const c of $('grid').children){
  const yes=selected.has(+c.dataset.id);c.querySelector('input').checked=yes;c.classList.toggle('picked',yes);
 }
 $('select').textContent=selected.size&&state.items.length===selected.size?'取消全选':'全选本页';
 const operation=$('operation').value;
 $('value').hidden=!['class','add','remove'].includes(operation);
 if(bulkCatalog!==state.tags||bulkOperation!==operation){
  bulkCatalog=state.tags;bulkOperation=operation;
  if(!$('value').hidden)options($('value'),operation==='class'?classes:state.tags,'请选择');
 }
 if(!selected.size)$('value').value='';
}
function validSelection(ids){
 if(loadingPage||!ids.length||new Set(ids).size!==ids.length||
    !ids.every(id=>state.items.some(row=>row.version===id&&row.name?.trim()))){
  toast('图片列表已变化或文件名缺失，请刷新后重新选择');return false;
 }
 return true;
}
async function edit(action,ids,extra={}){
 if(loadingPage)return;
 if(!['create','rename','merge','delete'].includes(action)&&!validSelection(ids))return;
 if((action==='class'&&!extra.category)||(['add','remove','rename','delete','merge'].includes(action)&&!extra.tag))return toast('请先选择分类或标签');
 const label=extra.names?.join('、')||classes[extra.category]||state.tags[extra.tag]||'';
 const change=extra.name||state.tags[extra.target]||'';
 const text=actions[action]+' '+label+(change?' → '+change:'')+'\n'+(ids.length?ids.length+' 张：'+state.items.filter(r=>ids.includes(r.version)).map(r=>r.name).join('、'):'影响整个标签库')+'\n只修改索引，不改变原图。';
 if(!confirm(text))return;
 await api('edit',{action,ids,...extra,revision:state.revision});
 selected.clear();if(!ids.length)filter.tag='';
 $('modal').close();await refresh();toast('审核记录已保存');
}
$('apply').onclick=()=>edit($('operation').value,[...selected],{category:$('operation').value==='class'?$('value').value:null,tag:Number($('value').value)});
$('operation').onchange=bulk;
$('clear').onclick=()=>{selected.clear();bulk()};
$('select').onclick=()=>{if(selected.size===state.items.length)selected.clear();else state.items.forEach(r=>selected.add(r.version));bulk()};
$('pageSize').onchange=()=>{filter.pageSize=Number($('pageSize').value);reset()};
$('prev').onclick=()=>{filter.page--;selected.clear();refresh()};
$('next').onclick=()=>{filter.page++;selected.clear();refresh()};
$('filter').onchange=e=>{filter.tag=e.target.value;reset()};
function manage(){
 const d=modal('管理标签'),name=el('input'),source=el('select'),target=el('select');
 name.placeholder='输入标签名称';options(source,state.tags,'选择已有标签');options(target,state.tags,'选择合并目标');
 d.append(el('label','新标签名或修改后的名称'),name,button('新建标签',()=>edit('create',[],{name:name.value}),'primary'),
 el('h3','编辑已有标签'),source,button('更名',()=>edit('rename',[],{tag:+source.value,name:name.value})),
 button('删除标签',()=>edit('delete',[],{tag:+source.value})),el('h3','合并到'),target,
 button('合并标签',()=>edit('merge',[],{tag:+source.value,target:+target.value})));
}
$('manage').onclick=manage;
function settings(){
 const d=modal('目录设置'),roots=el('textarea'),exclude=el('textarea'),target=el('input');
 roots.rows=2;roots.value=(state.config.roots||[]).join('\n');exclude.value=(state.config.exclude||[]).join('\n');target.value=state.config.target||'';
 const form=el('div',null,'directory-form');
 const checkMode=el('select');
 checkMode.setAttribute('aria-label','索引检查方式');
 options(checkMode,{fast:'快速索引 · HEIC 按需解码',deep:'深度检查 · 重算文件哈希并完整解码 HEIC（较慢）'});
 checkMode.value=state.config.deep?'deep':'fast';
 const warning=el('div',null,'directory-warning');
 warning.setAttribute('role','alert');
 warning.id='directory-warning';
 function clearWarning(){
  warning.textContent='';
  for(const field of [roots,target])field.removeAttribute('aria-invalid');
 }
 function missing(field,message){
  warning.textContent=message;
  field.setAttribute('aria-invalid','true');
  field.focus();
  field.scrollIntoView({block:'center'});
 }
 const lines=n=>n.value.split('\n').map(x=>x.trim().replace(/^"|"$/g,'')).filter(Boolean);
 async function preview(){
  const data={roots:lines(roots),exclude:lines(exclude),target:lines(target)[0],deep:checkMode.value==='deep'};
  clearWarning();
  if(!data.roots.length)return missing(roots,'请选择或粘贴图片目录。');
  if(!data.target)return missing(target,'请选择整理目标目录，用于存放以后整理好的图片。');
  let plan;
  try{plan=await api('plan',data)}
  catch(error){return missing(error.message.includes('目标目录')?target:roots,error.message)}
  const summary='读取：'+plan.roots.join('、')+'\n排除：'+[...plan.exclude,plan.target].join('、')+'\n内部备份与索引：'+plan.folder+'\n只建立或更新索引，不运行 AI，不更改原图。';
  const mode=plan.deep?'深度检查会重新校验全部文件并解码 HEIC。':'快速索引仅读取 HEIC 文件信息。部分损坏可能在看图或打标签时才发现。';
  if(!confirm(summary+'\n'+mode))return;
  await startTask('start',{...data,plan});
 }
 function directory(parent,field,id,label,action,hint){
  const row=el('div',null,'directory-row'),title=el('label',label);
  title.htmlFor=field.id=id;
  field.placeholder=hint;
  if(field!==exclude){
   field.required=true;
   field.setAttribute('aria-describedby',warning.id);
   field.oninput=clearWarning;
  }
  row.append(title,button(action,async()=>{
   const {path}=await api('pick');
   if(!path)return;
   field.value=field===target?path:[...new Set([...lines(field),path])].join('\n');
   if(field!==exclude)clearWarning();
   field.focus();
  }));
  parent.append(row,field);
 }
 directory(form,roots,'scan-roots','1. 图片目录（必填）','选择图片目录','粘贴图片所在的文件夹路径，每行一个');
 directory(form,target,'scan-target','2. 整理目标目录（必填）','选择目标目录','例如 E:\\整理结果');
 form.append(warning,el('small','只建立索引，不运行 AI。扫描会跳过整理目标目录，不会复制或移动图片。'));
 const optional=section(form,'排除的子目录（可选）');
 optional.open=!!exclude.value;
 directory(optional,exclude,'scan-exclude','不扫描这些文件夹','选择排除目录','每行一个目录');
 d.append(form,checkMode,button('预览索引',preview,'primary'));
 $('modal').scrollTop=0;
}
$('settings').onclick=settings;
let lowUsage=false;
const tagModels={siglip:'SigLIP 2 · 快速匹配',qwen:'Qwen3-VL 2B · 看图选标签',qwen4:'Qwen3-VL 4B · 4 位量化 · 高清识别'};
function tagOption(id,title,checked){
 const label=el('label',null,'tag-option'),box=el('input');
 box.id=id;box.type='checkbox';box.checked=checked;
 label.append(box,title);
 return label;
}
$('ai').onclick=async()=>{
 const initial=await api('ai/tasks'),d=modal('AI 打标签');
 if(!initial.tasks.length){
  d.append(el('p','还没有可打标签的图片。请先完成索引，或检查图片是否被忽略或排除。'),button('目录设置',settings));
  return;
 }
 let data=initial,requestId=0,timer;
 const choices=el('div'),count=el('strong'),name=el('input'),addRow=el('div'),toolbar=el('div');
 choices.id='tagChoices';count.id='choiceCount';name.id='newTagName';name.maxLength=40;
 name.placeholder='新标签，例如 食物';name.setAttribute('aria-label','新标签名称');
 addRow.className='tag-add';toolbar.className='tag-toolbar';
 const add=button('新建并勾选',createTag);
 addRow.append(name,add);
 name.onkeydown=e=>{if(e.key==='Enter'&&!e.isComposing){e.preventDefault();add.click()}};
 toolbar.append(count,button('全选',()=>selectAll(true)),button('清空',()=>selectAll(false)));
 d.append(el('h3','1. 选择本轮允许 AI 建议的标签'),toolbar,choices,addRow,
  el('small','新建会立即保存到标签库。重新识别会替换旧 AI 建议，未选标签不再建议。人工判定保留。'));
 const model=el('select'),hint=el('p'),profile=el('select');
 model.id='tagModel';profile.id='tagProfile';
 options(model,tagModels);model.value=initial.tagModel;
 model.querySelector('[value="qwen4"]').disabled=!initial.largeReady;
 options(profile,{standard:'标准 · GPU 批量处理',light:'低占用 · 逐张复判，减少 CPU 线程'});
 profile.value=lowUsage?'light':'standard';
 profile.onchange=()=>{lowUsage=profile.value==='light'};
 const label=el('label','标签模型'),mode=el('label','运行模式');
 label.htmlFor=model.id;mode.htmlFor=profile.id;
 d.append(el('h3','2. 选择模型和索引'),label,model,hint);
 if(!initial.largeReady)d.append(el('p','如需启用 4B，请先运行 install_qwen4.bat，完成后重新打开此窗口。'));
 const list=el('div');
 d.append(mode,profile,tagOption('forceTags','强制重新打标签（仅本次，跳过识别缓存）',false),list);
 const force=$('forceTags');
 let boxes=[];
 function renderTags(selected){
  choices.replaceChildren();boxes=[];
  for(const [title,keys] of Object.entries(data.options)){
   const label=tagOption('candidate'+boxes.length,title,selected(title,keys));
   const box=label.firstChild;
   boxes.push({box,keys,title});
   box.onchange=update;choices.append(label);
  }
  showCount();
 }
 function showCount(){
  const n=boxes.filter(x=>x.box.checked).length;
  count.textContent='已选 '+n+' / '+boxes.length;
  return n;
 }
 function selectAll(value){
  for(const {box} of boxes)box.checked=value;
  update();
 }
 function omitted(){return boxes.filter(x=>!x.box.checked).flatMap(x=>x.keys)}
 function draw(){
  const descriptions={
   qwen:'标准模式最多 4 张并行选标签，适合日常照片。',
   qwen4:'输入长边最高 672 像素，标准模式最多 4 张并行。需要 NVIDIA 显卡，处理较慢。',
   siglip:'按画面与标签文字的相似度快速匹配。疑难分类由 Qwen 复判。'
  };
  hint.textContent=descriptions[model.value];
  list.replaceChildren();
  if(!showCount()){list.append(el('p','请至少勾选一个标签。'));return}
  for(const row of data.tasks){
   const when=new Date(row.started.replace(' ','T')+'Z').toLocaleString();
   const suffix={partial:' · 部分异常',cancelled:' · 已取消，仅已保存部分'}[row.state]||'';
   const pending=force.checked?row.total:row.pending;
   list.append(el('h3','索引 #'+row.task+' · '+when+suffix),
    el('pre',row.roots.join('\n')),el('p','共 '+row.total+' 张'+(row.heic?'（含 HEIC / HEIF '+row.heic+' 张）':'')+' · 待处理 '+pending+' 张 · 可复用 '+(row.total-pending)+' 张'),
    button('预览打标签 #'+row.task,()=>analyzeTask(row.task,null,{tagModel:model.value,useCustom:true,omitTags:omitted(),revision:data.revision,force:force.checked}),pending?'primary':''));
  }
 }
 function update(){
  const id=++requestId;
  clearTimeout(timer);showCount();
  list.textContent='正在核对已有结果…';force.disabled=true;
  timer=setTimeout(async()=>{
   try{
    const result=await api('ai/tasks',{tagModel:model.value,useCustom:true,omitTags:omitted()});
    if(id!==requestId)return;
    if(result.revision!==data.revision)throw Error('图库已更新，请重新打开 AI 打标签');
    data=result;model.value=result.tagModel;force.disabled=false;draw();
   }catch(e){if(id===requestId)list.replaceChildren(el('p',e.message),button('重试',update))}
  },120);
 }
 async function createTag(){
  const title=name.value.trim();
  if(!title)return name.focus();
  const same=boxes.find(x=>x.title.toLowerCase()===title.toLowerCase());
  if(same){same.box.checked=true;same.box.focus();name.value='';update();return}
  add.disabled=name.disabled=force.disabled=true;
  ++requestId;clearTimeout(timer);list.textContent='正在保存新标签…';
  try{
   const saved=await api('edit',{action:'create',name:title,ids:[],revision:data.revision});
   const result=await api('ai/tasks');
   if(result.revision!==saved.revision)throw Error('图库已更新，请重新打开 AI 打标签');
   const selected=new Set(boxes.filter(x=>x.box.checked).map(x=>x.title));
   data=result;
   renderTags(t=>t===title||selected.has(t));
   choices.scrollTop=choices.scrollHeight;name.value='';
   if(!taskView)await refresh();
  }finally{
   add.disabled=name.disabled=false;name.focus();update();
  }
 }
 model.onchange=update;force.onchange=draw;
 renderTags((title,keys)=>keys.some(k=>!initial.omitTags.includes(k)&&(initial.useCustom||!/^\d+$/.test(k))));
 draw();
};
async function analyzeTask(task,retry=null,settings={}){
 const request={task,retry,lowUsage,...settings};
 const plan=await api('ai/preview',request);
 const reuse=plan.force?'强制重新打标签，跳过所有识别缓存。':'仅复用模型和候选标签一致的结果。';
 if(!confirm('为索引 #'+task+' 中的 '+plan.count+' 张图片执行 AI 分类和打标签？\n'+tagModels[plan.tagModel]+' · '+(plan.lowUsage?'低占用模式':'标准模式')+
  '\n已选 '+plan.tagCount+' 个标签 · '+plan.examples.join('、')+(plan.tagCount>12?' 等':'')+'\n'+reuse+'\n'+plan.roots.join('\n')+'\n保留人工修改并保存本地报告，不修改原图。'))return;
 await startTask('ai/start',{...request,plan});
}
function reportErrors(parent,errors,labels){
 if(!errors.length)return;
 const pageSize=20, pages=Math.ceil(errors.length/pageSize);
 const list=el('div'), counter=el('span');
 let page=0;
 const previous=button('上一页异常',()=>showPage(page-1));
 const next=button('下一页异常',()=>showPage(page+1));
 function showPage(index){
  page=index;
  previous.disabled=page===0;
  next.disabled=page===pages-1;
  counter.textContent=' '+(page+1)+' / '+pages+' ';
  const start=page*pageSize;
  list.replaceChildren();
  for(const error of errors.slice(start,start+pageSize)){
   const state=labels[error.state]||'其他异常';
   const source=error.path||state+' · 版本 '+error.version;
   list.append(el('p',source+' · '+error.reason));
  }
 }
 if(pages>1)parent.append(previous,counter,next);
 parent.append(list);
 showPage(0);
}
async function reports(){
 const r=await api('reports'),d=modal('任务报告');
 for(const [type,title,items] of [['scan','扫描任务',r.tasks],['ai','本地 AI 分析',r.runs]]){
  d.append(el('h3',title));
  if(!items.length)d.append(el('p','暂无记录'));
  for(const row of items){
   const more=section(d,'#'+row.id+' · '+row.started+' UTC · '+row.total+' 项 · '+row.errors+' 条异常');
   more.ontoggle=async()=>{
    if(!more.open||more.children.length>1)return;
    const data=await api('report',{type,id:row.id});
    const labels={new:'新增',unchanged:'无变化',updated:'更新',failed:'失败',pending:'待处理或待审核',cached:'复用结果',review:'需复核',moved:'位置变化',verified:'已校验',restored:'重新找到',
      video:'跳过视频',system_file:'跳过系统文件',unreadable_cache:'跳过无法识别的缓存文件'};
    more.append(el('pre',Object.entries(data.counts).map(([k,v])=>(labels[k]||k)+' '+v).join('，')||'暂无统计'));
    if(type==='ai')more.append(el('p','主类建议 · '+Object.entries(data.classes).map(([k,v])=>k+' '+v).join('，')));
    if(type==='ai'&&data.counts.failed)more.append(button('仅重试失败图片',()=>analyzeTask(row.task,row.id),'write-action'));
    if(type==='ai'&&['done','partial'].includes(row.state))more.append(button('重新生成报告',async()=>{
     if(!confirm('在本机索引目录生成新的 HTML 文件，包含本次任务图片的当前 AI 建议，不重新推理。'))return;
     const result=await api('report/write',{id:row.id});
     more.append(el('pre','已保存 '+result.path));
    },'write-action'));
    reportErrors(more,data.errors,labels);
    if(type==='scan'&&['running','paused','enumerating'].includes(row.state))more.append(button('结束未完成扫描',async()=>{if(confirm('保留已提交记录，取消剩余工作？')){await api('cancel',{id:row.id});reports()}},'write-action'));
    lockWrites();
   };
  }
 }
 d.append(el('h3','最近修改'));for(const r0 of r.edits)d.append(historyLine(r0));
}
$('reports').onclick=reports;
