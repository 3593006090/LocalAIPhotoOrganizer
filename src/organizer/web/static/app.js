'use strict';
const $=id=>document.getElementById(id);
const [session,requestedPage]=location.hash.slice(1).split(':');
const shortcut=requestedPage||history.state?.projectShortcut||'';
const token=session||sessionStorage.getItem('session')||'';
sessionStorage.setItem('session',token);
const taskView=shortcut==='tasks'||(!session&&history.state?.taskView===true);
history.replaceState({taskView,projectShortcut:shortcut},'','/');
const classes={'01':'照片','02':'截图','03':'插画','04':'学习资料','05':'其他'};
const statusNames={pending:'待确认',confirmed:'已确认',ignored:'本次忽略',excluded:'永久排除'};
const actions={class:'修改并确认分类',confirm:'确认当前分类',pending:'标为待确认',ignore:'本次忽略',exclude:'永久排除',restore:'恢复显示',add:'添加标签',remove:'移除标签',create:'新建标签',rename:'更名',merge:'合并标签',delete:'删除标签'};
actions.reject='否认分类';
actions.judgeTags='审核 AI 标签';
Object.assign(actions,{accept:'确认标签和目标',skip:'跳过',reopen:'重审',deny:'否认建议'});
const filter={grouped:true,board:true,page:0,pageSize:20,status:'',category:'',tag:'',q:''};
let state,focus,serial=0,detailSerial=0,noticeTimer,searchTimer,busy=false;
const selected=new Set(),photos=new Map();
let loadingPage=false;
function el(type,text,cls){
 const node=document.createElement(type);
 if(text!=null)node.textContent=text;
 if(cls)node.className=cls;
 return node;
}
function icon(name){
 const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');
 const use=document.createElementNS(svg.namespaceURI,'use');
 svg.setAttribute('class','icon');
 svg.setAttribute('aria-hidden','true');
 svg.setAttribute('viewBox','0 0 24 24');
 use.setAttribute('href','#i-'+name);
 svg.append(use);
 return svg;
}
for(const node of document.querySelectorAll('[data-icon]'))node.prepend(icon(node.dataset.icon));
function indexLabel(config){
 $('settings').replaceChildren(icon('index'),config.roots?'更新索引':'建立索引');
}
function pane(id){
 $('layout').dataset.pane=id;
 for(const b of $('panes').children)b.setAttribute('aria-pressed',String(b.getAttribute('aria-controls')===id));
}
for(const b of $('panes').children)b.onclick=()=>pane(b.getAttribute('aria-controls'));
function button(label,fn,cls){
 const b=el('button',label,cls);b.onclick=fn;return b;
}
function options(select,items,first){
 const fragment=document.createDocumentFragment();
 if(first)fragment.append(new Option(first,''));
 for(const [id,name] of Object.entries(items))fragment.append(new Option(name,id));
 select.replaceChildren(fragment);
}
let actionPending=false;
function clearNotice(){
 clearTimeout(noticeTimer);
 $('notice').hidden=$('modalNotice').hidden=true;
}
function toast(msg,kind='info'){
 clearNotice();
 const node=$($('modal').open?'modalNotice':'notice');
 node.dataset.kind=kind;node.textContent=msg;node.hidden=false;
 if(kind!=='pending'&&!(kind==='error'&&$('modal').open))
  noticeTimer=setTimeout(()=>node.hidden=true,kind==='error'?9000:4200);
}
// Keep feedback across the write and the following UI refresh. Background
// polling and thumbnail requests must not replace the user's action.
async function perform(label,work,success){
 if(actionPending)return;
 actionPending=true;
 const dialog=$('modal'),inside=dialog.open,trigger=document.activeElement;
 const start=performance.now();
 let completed='';
 if(inside){
  $('body').inert=true;$('close').disabled=true;
  $('body').setAttribute('aria-busy','true');
 }
 if(trigger?.matches('button'))trigger.setAttribute('aria-busy','true');
 lockWrites();
 const update=()=>{
  const seconds=Math.floor((performance.now()-start)/1000);
  toast(completed+'正在'+label+'…'+(seconds>=3?' 已等待 '+seconds+' 秒':''),'pending');
 };
 // A failed refresh must not suggest repeating a committed write.
 function stage(next,done){
  label=next;completed=done?done+'，':'';update();
 }
 update();
 const timer=setInterval(update,3000);
 try{
  const result=await work(stage);
  clearNotice();
  if(result===false)return;
  if(result?.errors?.length)toast(result.message||'部分操作失败，请查看详情','error');
  else if(success)toast(typeof success==='function'?success(result):success,'success');
 }catch(error){
  toast(completed+label+'失败 · '+error.message,'error');
 }finally{
  clearInterval(timer);
  actionPending=false;
  if(inside){
   $('body').inert=false;$('close').disabled=false;
   $('body').removeAttribute('aria-busy');
  }
  trigger?.removeAttribute('aria-busy');
  lockWrites();
  if(inside&&dialog.open){
   const invalid=$('body').querySelector('[aria-invalid=true]');
   if(invalid)invalid.focus();
   else if(trigger?.isConnected)trigger.focus({preventScroll:true});
   else $('close').focus({preventScroll:true});
  }
 }
}
window.onunhandledrejection=e=>{
 // The workspace uses no media playback. Keep unrelated browser media failures in the console.
 if(e.reason?.name==='NotAllowedError'&&e.reason.message.includes('play()'))return;
 toast(e.reason?.message||'操作未完成，请重试','error');
 e.preventDefault();
};
async function api(route,data={}){
 const control=projectRequest(route), writing=!control&&projectMutations.has(route);
 if(!control&&(projectChanged||projectFrozen))throw Error('工程已切换或正在等待切换');
 if(writing)projectWrites++;
 const generation=projectPage?.generation;
 try{
  let res;
  try{res=await fetch('/'+route,{method:'POST',headers:{'X-Review':token,'Content-Type':'application/json',
   ...projectHeaders()},body:JSON.stringify(data)})}
  catch{throw Error('本地服务连接中断，请先核对操作结果再重试')}
  const result=route==='thumb'&&res.ok?await res.blob():await res.json().catch(()=>null);
  if(result?.code==='PROJECT_CHANGED'){changedProject();throw Error(result.error)}
  if(!control&&(projectChanged||generation!==projectPage?.generation))
   throw Error('当前工程已切换，请重新载入');
  if(!res.ok)throw Error(result?.error||'本地服务返回错误（'+res.status+'），请先核对操作结果');
  return result;
 }finally{if(writing)projectWrites--}
}

function modal(title){
 clearNotice();
 $('heading').textContent=projectPage?.current?title+' · '+projectPage.current.name:title;$('body').replaceChildren();
 if(!$('modal').open)$('modal').showModal();
 $('modal').scrollTop=0;
 return $('body');
}
function canCloseModal(){
 return !projectPage?.current||!schemeDraft?.()||confirm('放弃本次未保存的分类方案修改？');
}
$('close').onclick=()=>{if(canCloseModal())$('modal').close()};
$('modal').oncancel=e=>{if($('body').inert||!canCloseModal())e.preventDefault()};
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
  if(url){img.src=url;img.alt='图片预览'}else img.alt=projectPage?.current?'原图不可用':'暂时无法预览';
 });
 return img;
}
function nav(id,field,items){
 const group=$(id);group.replaceChildren();
 const symbols={'':'gallery',pending:'clock',confirmed:'done',hidden:'hidden'};
 for(const [key,name,count] of items){
  const b=button(null,()=>{filter[field]=key;pane('gallery');reset()});
  b.setAttribute('aria-pressed',String((filter[field]||'')===key));
  b.append(icon(id==='statuses'?symbols[key]:'folder'),el('span',name),el('span',count,'count'));group.append(b);
 }
}
function reset({preserveFocus=false}={}){
 filter.page=0;
 if(!preserveFocus)focus=null;
 return refresh();
}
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
 $('layout').classList.remove('fresh');
 $('detailTab').disabled=true;
 pane('gallery');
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
 $('gallery').setAttribute('aria-busy','true');
 const waiting=setTimeout(()=>{if(ticket===serial)$('total').textContent='正在加载…'},180);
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
  clearTimeout(waiting);
  if(ticket===serial){$('gallery').removeAttribute('aria-busy');loadingPage=false;lockWrites()}
 }
 if(ticket!==serial)return;
 selected.clear();
 // Another tab can retire an option while it is still selected here.
 if((filter.scheme&&!Object.hasOwn(r.schemes,filter.scheme))||(filter.tag&&!Object.hasOwn(r.tags,filter.tag))){
  if(!Object.hasOwn(r.schemes,filter.scheme))filter.scheme='';
  if(!Object.hasOwn(r.tags,filter.tag))filter.tag='';
  return reset();
 }
 state=r;filter.page=r.page;
 if(!busy)refreshRejectCount();
 $('reviewProgress').max=Math.max(1,r.statuses.visible);
 $('reviewProgress').value=r.statuses.confirmed;
 $('progressText').textContent=r.statuses.confirmed+' / '+r.statuses.visible;
 $('guidance').textContent=r.statuses.confirmed?'已确认的图片可在「文件整理」中预览。审核不会移动原图。':
 Object.keys(r.schemes).length?'按目录核对建议，或进入逐张审核。审核不会移动原图。':'保存分类方案后，到「AI 识别」启动任务，也可在详情中手动添加标签。';
 updateSearchInfo();
 const s=r.statuses,n=s.visible;
 for(const x of r.items)if(drafts.has(x.version)&&drafts.get(x.version).stamp!==x.stamp)drafts.delete(x.version);
 $('existingLabels').replaceChildren(...Object.values(r.tags).map(n=>new Option(n,n)));
 const tabs=[['','全部图片',n],['pending','待确认',s.pending||0],['confirmed','已确认',s.confirmed||0],['hidden','已忽略',(s.ignored||0)+(s.excluded||0)]];
 nav('statuses','status',tabs);
 boardNav(r);
 $('title').textContent=tabs.find(t=>t[0]===filter.status)[1];
 options($('filter'),r.tags,'全部标签');$('filter').value=filter.tag;
 $('total').textContent='共 '+r.total+' 张';$('page').textContent=(r.page+1)+' / '+Math.max(1,Math.ceil(r.total/r.pageSize));
 $('prev').disabled=!r.page;$('next').disabled=(r.page+1)*r.pageSize>=r.total;
 indexLabel(r.config);
 const grid=$('grid');grid.replaceChildren();
 if(!r.items.some(x=>x.version===focus)){
  // Never leave a narrow detail view open on an unrelated replacement image.
  if($('layout').dataset.pane==='detail')pane('gallery');
  focus=r.items[0]?.version;
 }
 const visible=new Map(r.items.filter(x=>x.status!=='excluded').map(x=>[x.version,x.sha256]));
 releasePhotos(visible);
 const cards=document.createDocumentFragment();let group=null;
 for(const row of r.items){
  if(filter.grouped&&!filter.folder&&!filter.semantic&&!filter.similar&&group!==row.group){
   group=row.group;
   const label=button(null,()=>{filter.folder=row.group;reset()},'directory');
   label.append(icon('folder'),el('span',folderName(group)),el('small',(r.groups[group]||0)+' 张'));
   label.hidden=filter.status==='hidden';cards.append(label);
  }
  const id=row.version,card=el('article',null,'card'),box=el('input');
  card.dataset.id=id;card.tabIndex=0;box.type='checkbox';box.setAttribute('aria-label','选择 '+row.name);
  box.onclick=e=>e.stopPropagation();
  box.onchange=()=>{if(loadingPage||state!==r)return;if(box.checked)selected.add(id);else selected.delete(id);bulk()};
  card.onclick=e=>{if(consumeDrag(e))return;pane('detail');show(id)};
  card.onkeydown=e=>{if(e.key==='Enter'&&e.target===card)card.click()};
  const caption=el('p',row.name);
  const dimensions=row.width&&row.height?row.width+' × '+row.height:'尺寸未知';
  caption.title=row.name+' · '+dimensions;
  const meta=el('small',(row.folder?row.folder+' · ':'')+phases[row.phase]+(row.conflict?' · 冲突':row.low?' · 低把握':''),'phase');
  meta.title=meta.textContent;
  meta.dataset.state=row.conflict||row.low?'warning':row.phase;
  card.append(row.status==='excluded'?el('div','已排除','excluded'):photo(id,id===focus),box,caption,meta,el('small',dimensions,'pixel-size'));cards.append(card);
  if(row.score!=null)card.append(el('small','相似度 '+row.score.toFixed(3),'match'));
  if(filter.fromDate||filter.toDate)card.append(el('small',row.day+' · '+row.dateSource));
 }
 grid.append(cards);
 const empty=$('empty');empty.hidden=!!r.items.length;
 $('detailTab').disabled=!r.items.length;
 const start=!n&&!s.ignored&&!s.excluded;
 $('layout').classList.toggle('fresh',start&&!s.trash);
 if(start&&s.trash){
  empty.replaceChildren(el('h2','图库中的图片已移至待删除'),el('p','可在文件整理记录中撤销移动。'),
   button('查看整理记录',()=>organizePanel(),'primary'));
 }else empty.replaceChildren(el('h2',start?'从一个图片目录开始':'没有符合条件的图片'),
 el('p',start?'建立索引后即可浏览和标注，不会移动原图。':'试试其他筛选条件。'),
 button(start?'设置图片目录':'清除筛选',start?settings:clearFilters,'primary'));
 bulk();lockWrites();await show(focus);
}
function clearFilters(){
 clearTimeout(searchTimer);
 pane('gallery');
 Object.assign(filter,{subjectIds:[],source:null,formats:[],pixels:null,folder:'',scheme:'',flag:'',status:'',category:'',q:'',tag:'',semantic:'',similar:0,fromDate:'',toDate:''});
 $('search').value='';$('mode').value='name';$('search').placeholder='搜索文件名';return reset();
}
function confidence(v){return v==null?'未校准':(v*100).toFixed(1)+'%'}
function reviewStatus(row){
 const last=row.history.find(r=>['reject','class','confirm','pending'].includes(r.action));
 if(row.board)return phases[row.board.state];
 return row.status==='pending'&&last?.action==='reject'?'已否认 · 待复核':statusNames[row.status];
}
function historyLine(r){
 const describe=s=>{
  const v=JSON.parse(s),b=v.board;
  if(b)return [phases[b.state],b.destination||b.recommended||'待补选',...b.selected].join(' · ');
  if(!v.status)return Object.values(v).join('、');
  return [classes[v.category],statusNames[v.status],...v.tags].filter(Boolean).join(' · ');
 };
 const judgments=JSON.parse(r.after_json).judgments||[];
 return el('p',new Date(r.created.replace(' ','T')+'Z').toLocaleString()+' '+(actions[r.action]||'更新标签')+'：'+describe(r.before_json)+' → '+describe(r.after_json)+
  judgments.map(([name,value])=>' · '+(value?'确认':'否认')+'「'+name+'」').join(''));
}
function section(parent,name){
 const d=el('details');d.append(el('summary',name));parent.append(d);return d;
}
async function show(id){
 focus=id;const ticket=++detailSerial;
 for(const c of $('grid').querySelectorAll('.card'))c.classList.toggle('focus',Number(c.dataset.id)===id);
 const d=$('detail');d.replaceChildren(el('h2','图片详情'));d.scrollTop=0;
 if(!id){d.append(el('p','选择图片查看分类和审核记录','blank'));return}
 const item=state.items.find(x=>x.version===id);
 const preview=item&&!['excluded','ignored'].includes(item.status)?photo(id,true):null;
 if(preview)d.append(el('h3',item.name),preview);
 const progress=el('p','正在加载详情…');
 d.append(progress);
 let row;
 try{row=await readDetail({version:id},()=>ticket===detailSerial)}
 catch(error){
  if(ticket===detailSerial)d.replaceChildren(el('p',error.message));
  return;
 }
 if(ticket!==detailSerial)return;
 progress.remove();
 if(!item||item.sha256!==row.sha256){
  d.replaceChildren(el('p','图片已变更，请点击“刷新图库”重新选择。'));return;
 }
 if(['excluded','ignored'].includes(row.status)){
  d.replaceChildren(el('h2','图片详情'));
  d.append(el('h3',row.name),el('p',statusNames[row.status]),button('恢复显示',()=>edit('restore',[id]),'primary'));lockWrites();return;
 }
 if(!preview)d.append(el('h3',row.name),photo(id,true));
 else d.querySelector('h3').textContent=row.name;
 const metadata=el('div',null,'metadata');
 const similar=button('查找相似图片',()=>similarTo(row),'similar');
 similar.prepend(icon('search'));
 metadata.append(el('p',row.format+(row.preview==='dng-jpeg'?' · 仅预览尺寸':'')+' · '+row.width+' × '+row.height+' · '+reviewStatus(row)),
 el('p',row.dateSource+' · '+(row.day||'未知')),similar);
 if(row.format==='RAW'&&preview){
  const dimensions=()=>{
   const {naturalWidth:w,naturalHeight:h}=preview;
   if(w&&h)metadata.append(el('p','缩略图 '+w+' × '+h+(Math.max(w,h)<448?' · 预览分辨率有限':'')));
  };
  if(preview.naturalWidth)dimensions();else preview.addEventListener('load',dimensions,{once:true});
 }
 d.append(metadata);
 boardDetail(d,row);
 sourceDetail(d,row);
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
  const why=section(d,'判断依据与各标签置信度');
  why.append(el('p','标签模型 · '+(evidence.needsTags?'Qwen 尚未完成，暂显示 SigLIP 2 建议':tagModels[evidence.tagModel]||'SigLIP 2')));
  why.append(el('p',evidence.reasons.join('、')||'视觉候选分差较大'),el('p',evidence.device?'有设备信息':'无设备信息'));
  if(row.second){const [,f]=JSON.parse(row.second);why.append(el('p','复判 · 兽人'+({Y:'是',N:'否',U:'未知'}[f])))}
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
  if(tip.action==='class')continue;
  const basis=tip.exact?'内容完全相同的副本':tip.count+' 张不同的相似图片';
  const label=actions[tip.action]+' · '+tip.name;
  box.append(el('p',basis),button(label,()=>edit(tip.action,[version],{tag:tip.tag})));
 }
 lockWrites();
}
let bulkCatalog,bulkOperation;
function bulk(){
 $('bulk').hidden=!selected.size;$('number').textContent='已选 '+selected.size+' 张';
 for(const c of $('grid').querySelectorAll('.card')){
  const yes=selected.has(+c.dataset.id);c.querySelector('input').checked=yes;c.classList.toggle('picked',yes);
 }
 $('select').textContent=selected.size&&state.items.length===selected.size?'取消全选':'全选本页';
 const operation=$('operation').value;
 $('value').hidden=!['target','add','remove'].includes(operation);
 if(bulkCatalog!==state.tags||bulkOperation!==operation){
  bulkCatalog=state.tags;bulkOperation=operation;
  if(!$('value').hidden)options($('value'),state.tags,'请选择');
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
 return perform(actions[action]||'保存修改',async stage=>{
  await api('edit',{action,ids,...extra,revision:state.revision});
  selected.clear();if(!ids.length)filter.tag='';
  $('modal').close();stage('刷新图库','修改已保存');await refresh();
 },'修改已保存');
}
$('operation').onchange=bulk;
$('clear').onclick=()=>{selected.clear();bulk()};
$('select').onclick=()=>{if(selected.size===state.items.length)selected.clear();else state.items.forEach(r=>selected.add(r.version));bulk()};
$('order').onchange=()=>{filter.grouped=$('order').value==='folder';reset()};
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
  clearNotice();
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
  return perform('预览索引',async stage=>{
   let plan;
   try{plan=await api('plan',data)}
   catch(error){missing(error.message.includes('目标目录')?target:roots,error.message);throw error}
   const summary='读取：'+plan.roots.join('、')+'\n排除：'+[...plan.exclude,plan.target].join('、')+'\n内部备份与索引：'+plan.folder+'\n只建立或更新索引，不运行 AI，不更改原图。';
   const mode=plan.deep?'深度检查会重新校验全部文件并解码 HEIC。':'快速索引仅读取 HEIC 文件信息。部分损坏可能在看图或打标签时才发现。';
   if(!confirm(summary+'\n'+mode))return;
   stage('启动索引任务');
   await startTask('start',{...data,plan},stage);
  });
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
  row.append(title,button(action,()=>perform('等待系统窗口选择目录（可按 Alt + Tab 切换）',async()=>{
   const {path}=await api('pick');
   if(!path||!field.isConnected||!$('modal').open)return false;
   field.value=field===target?path:[...new Set([...lines(field),path])].join('\n');
   if(field!==exclude)clearWarning();
   field.focus();
  },'已选择目录')));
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
const tagModels={siglip:'SigLIP 2 · 快速匹配',qwen:'Qwen3-VL 2B · 看图选标签',qwen4:'Qwen3-VL 4B · 4 位量化 · 高清识别'};
function tagOption(id,title,checked){
 const label=el('label',null,'tag-option'),box=el('input');
 box.id=id;box.type='checkbox';box.checked=checked;
 label.append(box,title);
 return label;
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
   const more=section(d,'#'+row.id+' · '+(row.started?row.started+' UTC':'时间未知')+' · '+row.total+' 项 · '+row.errors+' 条异常');
   more.ontoggle=async()=>{
    if(!more.open||more.children.length>1)return;
    const loading=el('p','正在加载报告…');
    more.append(loading);
    let data;
    try{data=await api('report',{type,id:row.id})}
    finally{loading.remove()}
    const labels={new:'新增',unchanged:'无变化',updated:'更新',failed:'失败',pending:'待处理或待审核',cached:'复用结果',review:'需复核',moved:'位置变化',verified:'已校验',restored:'重新找到',
      video:'跳过视频',system_file:'跳过系统文件',unreadable_cache:'跳过无法识别的缓存文件'};
    more.append(el('pre',Object.entries(data.counts).map(([k,v])=>(labels[k]||k)+' '+v).join('，')||'暂无统计'));
    if(type==='ai')more.append(el('p',(row.scheme?row.scheme+' · 推荐目录 · ':'旧版主类建议 · ')+Object.entries(row.scheme?data.destinations:data.classes).map(([k,v])=>k+' '+v).join('，')));
    if(type==='ai'&&row.scheme&&(['interrupted','running'].includes(row.state)||data.counts.failed))
     more.append(button('前往 AI 识别继续或重试',()=>aiPanel(row.id),'write-action'));
    if(type==='ai'&&['done','partial'].includes(row.state))more.append(button('重新生成报告',async()=>{
     if(!confirm('在本机索引目录生成报告？方案任务同时生成 HTML 和 CSV，含路径、缩略图或哈希，请勿公开分享。'))return;
     await perform('生成报告',async()=>{
      const result=await api('report/write',{id:row.id});
      more.append(el('pre','已保存 '+result.path+(result.csv?'\nCSV · '+result.csv:'')));
     },'报告已保存');
    },'write-action'));
    reportErrors(more,data.errors,labels);
    if(type==='scan'&&['running','paused','enumerating'].includes(row.state))more.append(button('结束未完成扫描',()=>{
     if(confirm('保留已提交记录，取消剩余工作？'))return perform('结束扫描',async stage=>{
      await api('cancel',{id:row.id});stage('刷新任务报告','扫描已结束');await reports()
     },'已结束扫描，已提交的记录已保留')
    },'write-action'));
    lockWrites();
   };
  }
 }
 d.append(el('h3','最近修改'));for(const r0 of r.edits)d.append(historyLine(r0));
}
$('reports').onclick=()=>perform('加载任务报告',reports);
