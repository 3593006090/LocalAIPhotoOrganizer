'use strict';
const $=id=>document.getElementById(id);
const [session,shortcut]=location.hash.slice(1).split(':');
const token=session||sessionStorage.getItem('session')||'';
sessionStorage.setItem('session',token);
history.replaceState(null,'','/');
const classes={'01':'照片','02':'截图','03':'插画','04':'学习资料','05':'其他'};
const statusNames={pending:'待确认',confirmed:'已确认',ignored:'本次忽略',excluded:'永久排除'};
const actions={class:'修改并确认分类',confirm:'确认当前分类',pending:'标为待确认',ignore:'本次忽略',exclude:'永久排除',restore:'恢复显示',add:'添加标签',remove:'移除标签',create:'新建标签',rename:'更名',merge:'合并标签',delete:'删除标签'};
const filter={page:0,status:'',category:'',tag:'',q:''};
let state,focus,serial=0,detailSerial=0,noticeTimer,searchTimer,busy=false;
const selected=new Set(),photos=new Map();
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
 select.replaceChildren();
 if(first)select.add(new Option(first,''));
 for(const [id,name] of Object.entries(items))select.add(new Option(name,id));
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
function photo(id){
 const img=el('img');img.alt='正在加载…';
 if(!photos.has(id))photos.set(id,api('thumb',{version:id}).then(b=>URL.createObjectURL(b)).catch(()=>null));
 photos.get(id).then(url=>{if(url){img.src=url;img.alt='图片预览'}else img.alt='暂时无法预览'});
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
async function refresh(){
 const ticket=++serial;
 const r=await api('list',filter);
 if(ticket!==serial)return;
 state=r;filter.page=r.page;
 updateSearchInfo();
 const s=r.statuses,n=(s.pending||0)+(s.confirmed||0);
 const tabs=[['','全部图片',n],['pending','待确认',s.pending||0],['confirmed','已确认',s.confirmed||0],['hidden','已忽略',(s.ignored||0)+(s.excluded||0)]];
 nav('statuses','status',tabs);
 nav('categories','category',[['','全部分类',n],...Object.entries({...classes,'00':'未分类'}).map(([k,v])=>[k,v,r.counts[k]||0])]);
 $('title').textContent=tabs.find(t=>t[0]===filter.status)[1];
 options($('filter'),r.tags,'全部标签');$('filter').value=filter.tag;
 $('total').textContent='共 '+r.total+' 张';$('page').textContent=(r.page+1)+' / '+Math.max(1,Math.ceil(r.total/24));
 $('prev').disabled=!r.page;$('next').disabled=(r.page+1)*24>=r.total;
 $('begin').textContent=r.config.roots?'扫描与分析':'＋ 添加图片目录';
 const grid=$('grid');grid.replaceChildren();
 if(!r.items.some(x=>x.version===focus))focus=r.items[0]?.version;
 for(const [key,val] of photos)if(!r.items.some(x=>x.version===key&&x.status!=='excluded')){val.then(u=>u&&URL.revokeObjectURL(u));photos.delete(key)}
 for(const row of r.items){
  const id=row.version,card=el('article',null,'card'),box=el('input');
  card.dataset.id=id;card.tabIndex=0;box.type='checkbox';box.setAttribute('aria-label','选择 '+row.name);
  box.onclick=e=>e.stopPropagation();
  box.onchange=()=>{if(box.checked)selected.add(id);else selected.delete(id);bulk()};
  card.onclick=()=>show(id);card.onkeydown=e=>{if(e.key==='Enter')show(id)};
  card.append(row.status==='excluded'?el('p','已排除'):photo(id),box,el('p',row.name),el('small',(classes[row.category]||'未分类')+' · '+statusNames[row.status]));grid.append(card);
  if(row.score!=null)card.append(el('small','相似度 '+row.score.toFixed(3),'match'));
  if(filter.fromDate||filter.toDate)card.append(el('small',row.day+' · '+row.dateSource));
 }
 const empty=$('empty');empty.hidden=!!r.items.length;
 const start=!n&&!s.ignored&&!s.excluded;
 empty.replaceChildren(el('h2',start?'从一个图片目录开始':'没有符合条件的图片'),
 el('p',start?'选择要读取的位置，预览后再开始本地分析。':'试试其他筛选条件。'),
 button(start?'设置图片目录':'清除筛选',start?settings:clearFilters,'primary'));
 bulk();await show(focus);
}
function clearFilters(){
 clearTimeout(searchTimer);
 Object.assign(filter,{status:'',category:'',q:'',tag:'',semantic:'',similar:0,fromDate:'',toDate:''});
 $('search').value='';$('mode').value='name';$('search').placeholder='搜索文件名';return reset();
}
function confidence(v){return v==null?'未校准':(v*100).toFixed(1)+'%'}
function historyLine(r){
 const describe=s=>{const v=JSON.parse(s);return v.status?[classes[v.category]||'未分类',statusNames[v.status],...v.tags].join(' · '):Object.values(v).join('、')};
 return el('p',new Date(r.created.replace(' ','T')+'Z').toLocaleString()+' '+actions[r.action]+'：'+describe(r.before_json)+' → '+describe(r.after_json));
}
function section(parent,name){
 const d=el('details');d.append(el('summary',name));parent.append(d);return d;
}
async function show(id){
 focus=id;const ticket=++detailSerial;
 for(const c of $('grid').children)c.classList.toggle('focus',Number(c.dataset.id)===id);
 const d=$('detail');d.replaceChildren(el('h2','图片详情'));
 if(!id){d.append(el('p','选择图片查看分类和审核记录','blank'));return}
 const row=await api('detail',{version:id});if(ticket!==detailSerial)return;
 if(['excluded','ignored'].includes(row.status)){
  d.append(el('h3',row.name),el('p',statusNames[row.status]),button('恢复显示',()=>edit('restore',[id]),'primary'));return;
 }
 const choice=el('select');options(choice,classes,'请选择主分类');choice.value=row.category||'';
 d.append(el('h3',row.name),photo(id),el('p',row.format+' · '+row.width+' × '+row.height+' · '+statusNames[row.status]),
 el('p',row.dateSource+' · '+(row.day||'未知')),button('查找相似图片',()=>similarTo(row)),
 el('h3','主分类'),choice,button('确认分类',()=>edit('class',[id],{category:choice.value}),'primary'),
 button('标为待确认',()=>edit('pending',[id])),el('h3','当前标签'));
 for(const t of row.tags)d.append(button(t.name+' ×',()=>edit('remove',[id],{tag:t.id}),'chip'));
 const tag=el('select');options(tag,state.tags,'选择标签');
 d.append(tag,button('添加标签',()=>edit('add',[id],{tag:Number(tag.value)})),button('管理标签',manage));
 const evidence=JSON.parse(row.evidence||'null');
 d.append(el('h3','AI 建议'),el('p',row.description||'尚未分析'));
 if(evidence){
  d.append(el('p','主类置信度：'+confidence(row.confidence)));
  const why=section(d,'判断依据与各标签置信度');
  why.append(el('p',evidence.reasons.join('、')||'视觉候选分差较大'),el('p',evidence.device?'有设备信息':'无设备信息'));
  if(row.second){const [code,f]=JSON.parse(row.second);why.append(el('p','复判：'+(classes[code]||'未知')+' · 兽人'+({Y:'是',N:'否',U:'未知'}[f])))}
  for(const t of row.predictions)why.append(el('p',t.name+' · '+({Y:'是',N:'否',U:'未知'}[t.decision])+' · '+confidence(t.confidence)));
 }
 const info=section(d,'文件路径与拍摄信息'),e=row.exif;
 for(const x of ['原文件名：'+row.original_name,'原路径：'+row.original_path,'当前路径：'+row.path,
 '拍摄时间：'+(e.capture_time||'未知'),'设备：'+([e.make,e.model,e.lens].filter(Boolean).join(' ')||'未知'),'方向：'+(e.orientation||'未知')])info.append(el('p',x));
 const log=section(d,'修改记录 ('+row.history.length+')');for(const record of row.history)log.append(historyLine(record));
}
function bulk(){
 $('bulk').hidden=!selected.size;$('number').textContent='已选 '+selected.size+' 张';
 for(const c of $('grid').children){
  const yes=selected.has(+c.dataset.id);c.querySelector('input').checked=yes;c.classList.toggle('picked',yes);
 }
 $('select').textContent=selected.size&&state.items.length===selected.size?'取消全选':'全选本页';
 $('value').hidden=!['class','add','remove'].includes($('operation').value);
 options($('value'),$('operation').value==='class'?classes:state.tags,'请选择');
}
async function edit(action,ids,extra={}){
 if((action==='class'&&!extra.category)||(['add','remove','rename','delete','merge'].includes(action)&&!extra.tag))return toast('请先选择分类或标签');
 const label=classes[extra.category]||state.tags[extra.tag]||'';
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
 async function preview(analyse){
  const data={roots:lines(roots),exclude:lines(exclude),target:lines(target)[0],analyse};
  clearWarning();
  if(!data.roots.length)return missing(roots,'请选择或粘贴图片目录。');
  if(!data.target)return missing(target,'请选择整理目标目录，用于存放以后整理好的图片。');
  const plan=await api('plan',data);
  const summary='读取：'+plan.roots.join('、')+'\n排除：'+[...plan.exclude,plan.target].join('、')+'\n内部备份与索引：'+plan.folder+'\n'+(analyse?'扫描后运行本地 AI 并生成报告':'只扫描或继续未完成扫描')+'。不更改原图。';
  if(!confirm(summary))return;
  await api('start',{...data,plan});$('modal').close();busy=true;poll();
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
 form.append(warning,el('small','请选择另一个文件夹存放整理结果。扫描时会跳过它，不会复制或移动图片。'));
 const optional=section(form,'排除的子目录（可选）');
 optional.open=!!exclude.value;
 directory(optional,exclude,'scan-exclude','不扫描这些文件夹','选择排除目录','每行一个目录');
 d.append(form,
 button('预览扫描与分析',()=>preview(true),'primary'),button('仅预览扫描',()=>preview(false)));
 $('modal').scrollTop=0;
}
$('settings').onclick=$('begin').onclick=settings;
async function analyzeTask(task,retry=null){
 const plan=await api('ai/preview',{task,retry});
 if(!confirm('在本机分析 '+plan.count+' 张，复用已有结果并保存本地报告。不会移动图片。\n'+plan.roots.join('\n')))return;
 await api('ai/start',{task,retry,plan});$('modal').close();busy=true;poll();
}
async function reports(ai=false){
 const r=await api('reports'),d=modal('任务报告');
 if(ai===true)d.append(el('p','请选择一次已结束的扫描。分析仅处理仍属于该任务的在线图片，复用已有结果。'));
 for(const [type,title,items] of [['scan','扫描任务',r.tasks],['ai','本地 AI 分析',r.runs]]){
  d.append(el('h3',title));
  if(!items.length)d.append(el('p','暂无记录'));
  for(const row of items){
   const more=section(d,'#'+row.id+' · '+row.started+' UTC · '+row.total+' 项 · '+row.errors+' 条异常');
   if(type==='scan'&&['done','partial'].includes(row.state)){
    d.append(button('分析扫描任务 #'+row.id,()=>analyzeTask(row.id)));
   }
   more.ontoggle=async()=>{
    if(!more.open||more.children.length>1)return;
    const data=await api('report',{type,id:row.id});
    const labels={new:'新增',unchanged:'无变化',updated:'更新',failed:'失败',pending:'待处理或待审核',cached:'复用结果',review:'需复核',moved:'位置变化',verified:'已校验',restored:'重新找到'};
    more.append(el('pre',Object.entries(data.counts).map(([k,v])=>(labels[k]||k)+' '+v).join('，')||'暂无统计'));
    if(type==='ai')more.append(el('p','主类建议 · '+Object.entries(data.classes).map(([k,v])=>k+' '+v).join('，')));
    if(type==='ai'&&data.counts.failed)more.append(button('仅重试失败图片',()=>analyzeTask(row.task,row.id)));
    if(type==='ai'&&['done','partial'].includes(row.state))more.append(button('重新生成报告',async()=>{
     if(!confirm('在本机索引目录生成新的 HTML 文件，包含本次任务图片的当前 AI 建议，不重新推理。'))return;
     const result=await api('report/write',{id:row.id});
     more.append(el('pre','已保存 '+result.path));
    }));
    for(const e of data.errors)more.append(el('p',(e.path||'版本 '+e.version)+' · '+e.reason));
    if(type==='scan'&&['running','paused','enumerating'].includes(row.state))more.append(button('结束未完成扫描',async()=>{if(confirm('保留已提交记录，取消剩余工作？')){await api('cancel',{id:row.id});reports()}}));
   };
  }
 }
 d.append(el('h3','最近修改'));for(const r0 of r.edits)d.append(historyLine(r0));
}
$('reports').onclick=reports;
$('pause').onclick=()=>api('pause');
async function poll(){
 const status=await api('status');
 $('job').textContent=status.message;$('pause').hidden=!status.busy;
 for(const node of [$('layout'),$('begin'),$('reports'),$('settings'),$('organize'),$('backups')])node.inert=status.busy;
 const finished=busy&&!status.busy;
 busy=status.busy;
 if(!busy&&(!state||finished)){
  if(finished&&window.checkingDuplicates){window.checkingDuplicates=false;await duplicatesPanel()}
  else await clearFilters();
 }
}
window.addEventListener('DOMContentLoaded',()=>{
 poll().then(()=>{
  if(!busy&&shortcut==='ai')reports(true);
  else if(!busy&&['settings','reports','organize','duplicates','characters','backups'].includes(shortcut))$(shortcut).click();
 });
 setInterval(()=>poll().catch(()=>{$('job').textContent='连接已断开，请重新启动'}),2500);
});
