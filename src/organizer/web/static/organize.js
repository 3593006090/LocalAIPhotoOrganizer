'use strict';
const operations={trash:'移至待删除',copy:'复制',move:'移动第一步 · 创建副本',finish:'完成移动 · 移除源文件',undo_move:'撤销移动',undo_copy:'撤销复制',backup:'备份索引',restore:'恢复备份',recheck:'核对中断记录'};
const warnings={
 undo_batch:'逐项撤销本批。已移动的文件将恢复到原位置，复制和待完成移动产生的副本将被移除。请核对下面的操作明细。',
 trash:'确认后将图片移至整理目标下的“待删除”文件夹。校验通过后移除来源文件，可在文件整理记录中撤销。不会自动清空此文件夹。',
 copy:'保留所有原图。目标中同名文件会自动编号。',
 move:'先复制并校验。源文件暂时保留，下一步需单独确认移除。',
 finish:'目标校验通过后将移除下列源文件。请确保需要保留的是目标位置的文件。',
 undo_copy:'将移除本次整理产生的副本。原图将保留。',
 undo_move:'将复制回原位置并校验，再移除整理目录中的文件。若原位置被占用将停止。',
 backup:'仅备份数据库、配置和操作记录，不包含图片或模型。',
 restore:'当前索引和人工审核结果将回到所选备份。先自动备份现状，保留最新文件操作日志。不移动图片，不自动执行旧操作。',
 recheck:'重新核实两处文件并调整索引，不移除图片。'
};
operations.undo_batch='撤销本批';

function tagOrganizer(draft){
 const d=modal('按标签整理'),panel=el('div',null,'route-panel');
 d.append(panel);
 const saved=draft?.routing||state.config.organizeTags;
 const scope=el('select'),rules=el('div',null,'route-rows'),count=el('strong');
 scope.setAttribute('aria-label','整理范围');
 if(selected.size)scope.add(new Option('已勾选的 '+selected.size+' 张','selected'));
 scope.add(new Option('全部筛选结果 · '+state.total+' 张（跨页）','all'));
 if(draft)scope.value=draft.scope;
 panel.append(el('h3','1. 整理范围'),scope,el('small','默认只用人工确认或添加的标签，包括已确认的角色。未命中的图片留在原处。'),
  tagOption('routeAI','也使用已确认主分类图片上仍有效的 AI 建议',!!draft?.routing.includeAI),
  tagOption('routeEmpty','无标签且主分类已确认的图片放入「未分类」',!!saved?.untagged),
  el('h3','2. 标签与目标目录'),el('p','整理目标 · '+state.config.target),
  el('small','留空时按标签名建文件夹。也可填写子目录，或选择独立于图片来源的已有目录。上方优先，执行后记住规则。'));
 const entries=[],known=new Set();
 function add(id,path,checked){
  const name=state.tags[id];
  if(!name||known.has(id))return;
  known.add(id);
  const row=el('div',null,'route-row'),label=tagOption('route-'+id,name,checked);
  const box=label.firstChild,input=el('input');
  input.value=path;input.placeholder=name;input.setAttribute('aria-label',name+' 的目标目录');
  const pick=button('选择',async()=>{
   const {path}=await api('pick');
   if(path){input.value=path;box.checked=true;update()}
  });
  const up=button('↑',()=>{if(row.previousElementSibling)rules.insertBefore(row,row.previousElementSibling)});
  const down=button('↓',()=>{if(row.nextElementSibling)rules.insertBefore(row.nextElementSibling,row)});
  for(const [b,title] of [[up,'上移'],[down,'下移'],[pick,'选择目录']]){
   b.title=title;b.setAttribute('aria-label',title+' · '+name);
  }
  input.oninput=()=>{box.checked=true;update()};
  box.onchange=update;
  row.append(label,input,pick,up,down);
  const entry={id,box,input};
  entries.push(entry);row.entry=entry;rules.append(row);
 }
 for(const r of saved?.tags||[])if(state.tags[r.id]===r.name)add(r.id,r.path,true);
 for(const [id] of Object.entries(state.tags).sort((a,b)=>a[1].localeCompare(b[1],'zh-CN')))
  add(Number(id),'',!saved&&(!filter.tag||Number(filter.tag)===Number(id)));
 function update(){count.textContent='已选 '+entries.filter(e=>e.box.checked).length+' / '+entries.length+' 个标签'}
 function check(value){for(const e of entries)e.box.checked=value;update()}
 update();
 const bar=el('div',null,'line');
 bar.append(count,button('全选标签',()=>check(true)),button('清空标签',()=>check(false)));
 panel.append(bar,rules,el('h3','3. 选择操作'),el('p','复制到所有命中的不同目录。移动只取最靠上的命中标签，校验后还需确认移除源文件。'));
 const actions=el('div',null,'route-actions'),status=el('small');
 async function preview(action){
  const tags=[...rules.children].map(r=>r.entry).filter(e=>e.box.checked)
   .map(e=>({id:e.id,name:state.tags[e.id],path:e.input.value.trim()}));
  const routing={tags,includeAI:$('routeAI').checked,untagged:$('routeEmpty').checked};
  const range=scope.value==='all'?{filter:{...filter},total:state.total}:{ids:[...selected]};
  const current={scope:scope.value,routing};
  status.textContent='正在核对图片和目标路径…';
  for(const b of actions.children)b.disabled=true;
  try{await previewAction(action,{...range,revision:state.revision,routing},()=>tagOrganizer(current))}
  finally{status.textContent='';for(const b of actions.children)b.disabled=false}
 }
 actions.append(button('预览按标签复制',()=>preview('copy'),'primary'),button('预览按标签移动',()=>preview('move')));
 panel.append(status,actions);
 $('modal').scrollTop=0;
}

function paged(parent,items,render){
 const content=el('div'),bar=el('div',null,'line'),position=el('small');
 let page=0;
 const prev=button('上一页',()=>draw(page-1)),next=button('下一页',()=>draw(page+1));
 function draw(n){
  page=n;content.replaceChildren();
  prev.disabled=!n;next.disabled=(n+1)*30>=items.length;
  position.textContent=(n+1)+' / '+Math.ceil(items.length/30);
  for(const item of items.slice(n*30,n*30+30))render(content,item);
 }
 if(items.length>30){bar.append(prev,position,next);parent.append(bar)}
 parent.append(content);draw(0);
}
function summaryCounts(x){return x.files+' 个文件 · '+x.reviews+' 条审核记录 · '+x.operations+' 条操作记录'}
async function previewAction(action,extra={},back){
 if(extra.ids){
  if(!validSelection(extra.ids))return;
  extra.revision=state.revision;
 }
 const {token,plan}=await api('organize/preview',{action,...extra});
 const kind=plan.action,title=(plan.routing?'按标签':'')+operations[kind],d=modal('操作预览 · '+title);
 $('modal').scrollTop=0;
 d.append(el('p',warnings[kind]));
 if(plan.current)d.append(el('p','现有数据：'+summaryCounts(plan.current)));
 if(plan.backup)d.append(el('pre',plan.backup.created+'\n恢复到：'+summaryCounts(plan.backup.counts)));
 if(plan.routing){
  const images=new Set(plan.items.map(i=>i.version)).size;
  d.append(el('strong','范围 '+plan.total+' 张 · 处理 '+images+' 张 · 生成 '+plan.items.length+' 个文件 · '+(plan.size/1048576).toFixed(2)+' MiB'));
  for(const [reason,n] of Object.entries(plan.skipped))d.append(el('p','跳过 '+n+' 张 · '+reason));
  const grouped=new Map();
  for(const i of plan.items){
   const path=i.dst.slice(0,i.dst.lastIndexOf('\\'));
   grouped.set(path,(grouped.get(path)||0)+1);
  }
  for(const [path,n] of grouped)d.append(el('p',n+' 张 → '+path));
 }else if(plan.target)d.append(el('p','整理目标：'+plan.target+' · '+plan.items.length+' 张 · '+(kind==='trash'?'待删除':'创建五个分类目录')+' · '+(plan.size/1048576).toFixed(2)+' MiB'));
 if(plan.batch)d.append(el('strong','本批共 '+plan.items.length+' 项 · '+plan.batch));
 if(plan.items)paged(d,plan.items,(box,i)=>{
  const remove=(i.step||kind)==='undo_copy';
  const label=i.route?'标签 · '+i.route.name+'\n':'';
  box.append(el('pre',label+(remove?'移除副本：':'来源：')+i.src+'\n'+(remove?'保留原图：':'目标：')+i.dst+'\n大小：'+i.src_sig[1]+' 字节'));
 });
 const accept=button('确认执行',async()=>{
  if(!confirm(title+(plan.items?'（'+plan.items.length+' 项）':'')+'？\n'+warnings[kind]))return;
  accept.disabled=true;accept.textContent='执行中，请勿关闭';
  $('close').disabled=true;
  try{
   const result=await api('organize/confirm',{token});
   selected.clear();if(kind==='trash')await refresh();else await clearFilters();
   await organizePanel(['backup','restore'].includes(kind));
   $('body').prepend(el('pre',[result.message,...(result.errors||[])].join('\n')));
  }finally{$('close').disabled=false;accept.textContent='请重新预览'}
 },'primary');
 d.append(button('返回',back||(()=>organizePanel(['backup','restore'].includes(kind)))),accept);
}
async function organizePanel(backups=false){
 const data=await api('organize/history'),d=modal(backups?'备份恢复':'文件整理');
 if(backups){
  d.append(el('p',warnings.backup),button('手动备份',()=>previewAction('backup'),'primary'),el('h3','可恢复的快照'));
  if(!data.backups.length)d.append(el('p','暂无快照'));
  for(const snap of data.backups){
   const item=section(d,snap.created.replace('T',' ')+' · '+(operations[snap.reason.split(' · ')[1]]||snap.reason));
   item.append(el('p',summaryCounts(snap.counts)),el('small',snap.name),button('预览恢复',()=>previewAction('restore',{name:snap.name})));
  }
  return;
 }
 if(state?.config.target&&state.total&&filter.status!=='hidden'){
  d.append(button('按标签整理',()=>tagOrganizer(),'primary'),el('small',' 可处理全部筛选结果，支持批量撤销'));
 }
 d.append(el('h3','按主分类整理'),el('p','请先确认主分类，再勾选本页图片。'));
 if(selected.size){
   d.append(el('p','已勾选 '+selected.size+' 张'),button('预览复制',()=>previewAction('copy',{ids:[...selected]}),'primary'),
   button('预览移动',()=>previewAction('move',{ids:[...selected]})));
 }else d.append(el('p','请关闭窗口，勾选图片左上角的方框后再打开文件整理。'));
 d.append(el('h3','操作记录与撤销'));
 if(!data.records.length)d.append(el('p','暂无操作记录'));
 const labels={done:'已完成',ready:'已复制，待完成移动',registered:'待重新核对',undone:'已撤销',planned:'尚未开始',writing:'中断，需人工检查',error:'异常，需人工检查'};
 const batches=new Map();
 for(const op of data.records){
  if(!batches.has(op.batch))batches.set(op.batch,[]);
  batches.get(op.batch).push(op);
 }
 let firstActionable=true;
 paged(d,[...batches.values()],(box,rows)=>{
  const {batch,kind,started}=rows[0];
  const multi=rows.length>1||batch.startsWith('tags-');
  const group=multi?section(box,(batch.startsWith('tags-')?'按标签':'')+operations[kind]+' · '+rows.length+' 项 · '+started+' UTC'):box;
  const pending=rows.filter(o=>o.kind==='move'&&o.state==='ready').length;
  const reversible=rows.filter(o=>['move','copy'].includes(o.kind)&&['done','ready'].includes(o.state)).length;
  if(multi){
   if(pending)group.append(button('批量完成移动（'+pending+'）',()=>previewAction('finish',{batch}),'primary'));
   if(reversible)group.append(button('撤销本批（'+reversible+'）',()=>previewAction('undo',{batch})));
   if(rows.some(o=>['registered','error','writing'].includes(o.state)))group.append(el('p','本批有异常或中断，请逐项核对。'));
   group.open=rows[0]===data.records[0]||pending>0||firstActionable&&reversible>0;
   if(reversible)firstActionable=false;
  }
  const render=(container,op)=>{
  const item=section(container,operations[op.kind]+' · '+labels[op.state]+' · '+op.src.split('\\').pop());
  item.append(el('pre',op.started+' UTC\n'+op.src+'\n→ '+op.dst+'\n批次 '+op.batch+'\nSHA-256 '+op.digest));
  if(op.error||op.state==='writing')item.append(el('p',(op.error||'上次操作未结束')+'。请核对两处文件及临时路径 '+op.stage));
  if(op.state==='registered')item.append(button('重新核对',()=>previewAction('recheck',{id:op.id})));
  if(op.state==='ready'&&['move','trash'].includes(op.kind))item.append(button('完成移动',()=>previewAction('finish',{id:op.id}),'primary'));
  if(op.state==='ready'&&op.kind==='undo_move')item.append(button('继续撤销移动',()=>previewAction('finish',{id:op.id}),'primary'));
  if(['ready','done'].includes(op.state)&&['move','copy','trash'].includes(op.kind))item.append(button(op.state==='ready'?'撤回副本':'撤销',()=>previewAction('undo',{id:op.id})));
  if((!multi&&op.state==='ready')||op.state==='registered')item.open=true;
  };
  if(multi)paged(group,rows,render);else render(box,rows[0]);
 });
 $('modal').scrollTop=0;
}
$('trash').onclick=()=>previewAction('trash',{ids:[...selected]});
$('organize').onclick=()=>organizePanel();
$('backups').onclick=()=>organizePanel(true);
