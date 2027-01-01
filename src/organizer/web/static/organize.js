'use strict';
const operations={delete_marked:"永久删除已标记原图",purge:"永久删除已暂存图片",trash:'移至待删除',copy:'复制',move:'移动第一步 · 创建副本',finish:'完成移动 · 移除源文件',undo_move:'撤销移动',undo_copy:'撤销复制',backup:'备份索引',restore:'恢复备份',recheck:'核对中断记录'};
const warnings={
 delete_marked:'将直接从原位置永久删除以下文件，并从图库索引移除。不经过暂存区或回收站，无法恢复。',
 purge:'以下文件将永久删除，不经过回收站，无法撤销。数据库备份不包含图片。',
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

function archiveOptions(d){
 const scope=el('select'),mode=el('select');
 scope.setAttribute('aria-label','整理范围');mode.setAttribute('aria-label','整理方式');
 if(selected.size)scope.add(new Option('已勾选的 '+selected.size+' 张','selected'));
 scope.add(new Option('全部筛选结果 · '+state.total+' 张（跨页）','all'));
 options(mode,{move:'移动 · 默认两次确认',copy:'复制 · 保留来源'});
 const scopeLabel=el('label','整理范围'),modeLabel=el('label','整理方式');
 scope.id=scopeLabel.htmlFor='archiveScope';mode.id=modeLabel.htmlFor='archiveMode';
 d.append(el('h3','预览已确认结果和识别失败项'),el('p','范围内识别失败的图片会一起整理到「识别失败」文件夹。'),el('p','根目录 · '+state.config.target,'archive-path'),scopeLabel,scope,modeLabel,mode,
  button('预览整理',()=>{
   const range=scope.value==='all'?{filter:{...filter},total:state.total}:{ids:[...selected]};
   return previewAction(mode.value,{...range,revision:state.revision});
  },'primary'));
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
function previewAction(action,extra={},back){
 if(extra.ids){
  if(!validSelection(extra.ids))return;
  extra.revision=state.revision;
 }
 return perform('准备操作预览',()=>showPreview(action,extra,back));
}
async function showPreview(action,extra,back){
 const {token,plan}=await api('organize/preview',{action,...extra});
 const kind=plan.action,title=plan.mode==='once'?'一次确认移动':operations[kind],d=modal('操作预览 · '+title);
 $('modal').scrollTop=0;
 const permanent=kind==='purge'||kind==='delete_marked';
 if(permanent)d.append(el('h3','将永久删除 '+plan.items.length+' 张 · '+(plan.items.reduce((n,i)=>n+i.src_sig[1],0)/1048576).toFixed(2)+' MiB'));
 const warning=plan.mode==='once'?'本批 '+plan.items.length+' 张，逐项校验成功后立即移除对应来源文件。':warnings[kind];
 d.append(el('p',warning,plan.mode==='once'?'risk':''));
 if(kind==='move'){
  const once=tagOption('moveOnce','仅本批一次确认 · 校验后立即移除来源',plan.mode==='once');
  once.firstChild.onchange=()=>{accept.disabled=true;previewAction(action,{...extra,once:once.firstChild.checked},back)};
  d.append(once);
 }
 if(plan.current)d.append(el('p','现有数据：'+summaryCounts(plan.current)));
 if(plan.backup)d.append(el('pre',plan.backup.created+'\n恢复到：'+summaryCounts(plan.backup.counts)));
 if(plan.mode&&kind!=='trash'){
  d.append(el('p','结果根目录 · '+plan.target));
  const images=new Set(plan.items.map(i=>i.version)).size;
  const failed=plan.items.filter(i=>i.route?.id===null).length;
  if(failed)d.append(el('strong','其中 '+failed+' 张将归入「识别失败」，请在整理后手动筛选。'));
  d.append(el('strong','范围 '+plan.total+' 张 · 处理 '+images+' 张 · 生成 '+plan.items.length+' 个文件 · '+(plan.size/1048576).toFixed(2)+' MiB'));
  for(const [reason,files] of Object.entries(plan.skipped))section(d,'跳过 '+files.length+' 张 · '+reason).append(el('pre',files.join('\n')));
  const grouped=new Map();
  for(const i of plan.items){
   const path=i.dst.slice(0,i.dst.lastIndexOf('\\'));
   grouped.set(path,(grouped.get(path)||0)+1);
  }
  for(const [path,n] of grouped)d.append(el('p',n+' 张 → '+path));
 }else if(plan.target)d.append(el('p','整理目标：'+plan.target+' · '+plan.items.length+' 张 · '+ '待删除'+' · '+(plan.size/1048576).toFixed(2)+' MiB'));
 if(plan.batch)d.append(el('strong','本批共 '+plan.items.length+' 项 · '+plan.batch));
 if(plan.items)paged(d,plan.items,(box,i)=>{
  if(permanent){box.append(el('pre',i.src));return}
  const remove=(i.step||kind)==='undo_copy';
  const label=i.route?(i.route.id===null?'归档目录 · ':'标签 · ')+i.route.name+'\n':'';
  box.append(el('pre',label+(i.renamed?'重名已编号\n':'')+(remove?'移除副本：':'来源：')+i.src+'\n'+(remove?'保留原图：':'目标：')+i.dst+'\n大小：'+i.src_sig[1]+' 字节'));
 });
 const accept=button('确认执行',async()=>{
  if(permanent){
   if(prompt(warning+'共 '+plan.items.length+' 张。输入「永久删除」确认')!=='永久删除')return;
  }else if(!confirm(title+(plan.items?'（'+plan.items.length+' 项）':'')+'？\n'+warning))return;
  accept.disabled=true;accept.textContent='执行中，请勿关闭';
  await perform('执行'+title,async stage=>{
   const result=await api('organize/confirm',{token,confirm:permanent?'永久删除':undefined});
   if(kind==='restore'&&projectPage?.current){
    sessionStorage.setItem('lpo-restore-result',result.message);
    location.reload();
    return false;
   }
   stage('刷新记录',result.errors?.length?'操作有异常，请核对记录':'操作已完成');
   selected.clear();if(kind==='trash')await refresh();else await clearFilters();
   if(extra.fromRejects){
    await showRejected(kind==='trash'||kind==='undo_move'||(kind==='purge'&&!!result.errors.length));
   }else await showOrganization(['backup','restore'].includes(kind));
   $('body').prepend(el('pre',[result.message,...(result.errors||[])].join('\n')));
   return result;
  },'操作已完成，请核对下方结果');
  accept.textContent='请重新预览';
 },permanent?'library-delete':'primary');
 d.append(button('返回',back||(()=>organizePanel(['backup','restore'].includes(kind)))),accept);
}
function organizePanel(backups=false){
 return perform(backups?'加载备份记录':'加载整理记录',()=>showOrganization(backups));
}
async function showOrganization(backups){
 const data=await api('organize/history'),d=modal(backups?'备份恢复':'文件整理');
 if(backups){
  backupList(d,data.backups);
  if(data.legacyBackups?.length){
   const legacy=section(d,'核对旧版备份');
   legacy.append(el('p','只有能确认来自当前默认图库的旧备份才可登记。请按原有备份记录核对时间和名称。'));
   paged(legacy,data.legacyBackups,(box,row)=>box.append(el('p',row.created+' · '+row.reason+' · '+row.name),
    button('确认归属',()=>{
     if(!confirm('已核对这份旧备份确实来自当前默认图库？'))return;
     return perform('登记备份',async()=>{
      await api('organize/register-legacy',{name:row.name,confirmed:true});
      await showOrganization(true);
     },'已登记旧备份');
    })));
  }
  return;
 }
 if(state?.config.target&&state.total&&filter.status!=='hidden'){
  archiveOptions(d);
 }else d.append(el('p','请建立索引并确认图片的唯一归档目标。'));
 d.append(el('h3','操作记录与撤销'));
 if(!data.records.length)d.append(el('p','暂无操作记录'));
 const labels={purged:"已永久删除",done:'已完成',ready:'已复制，待完成移动',registered:'待重新核对',undone:'已撤销',planned:'尚未开始',writing:'中断，需人工检查',error:'异常，需人工检查'};
 const batches=new Map();
 for(const op of data.records){
  if(!batches.has(op.batch))batches.set(op.batch,[]);
  batches.get(op.batch).push(op);
 }
 let firstActionable=true;
 paged(d,[...batches.values()],(box,rows)=>{
  const {batch,kind,started}=rows[0];
  const multi=rows.length>1||batch.startsWith('tags-')||batch.startsWith('archive-');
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
  const item=section(container,(op.mode==='once'?'一次确认移动':operations[op.kind])+' · '+labels[op.state]+' · '+op.src.split('\\').pop());
  item.append(el('pre',op.started+' UTC\n'+op.src+(op.kind==='delete_marked'?'':'\n→ '+op.dst)+'\n批次 '+op.batch+'\nSHA-256 '+op.digest));
  if(op.kind==='delete_marked'&&(op.error||op.state==='writing')){
   item.append(el('p',(op.error||'删除中断')+'。请核对来源并更新索引。'));
  }else if(op.error||op.state==='writing')item.append(el('p',(op.error||'上次操作未结束')+'。请核对两处文件及临时路径 '+op.stage));
  if(op.state==='error'&&['move','copy'].includes(op.kind))item.append(button('重新预览此项',()=>previewAction(op.kind,{retry:op.id,revision:state.revision})));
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
function backupTitle(snap){
 return snap.created.replace('T',' ')+' · '+(operations[snap.reason.split(' · ')[1]]||snap.reason);
}
function backupList(d,rows){
 d.append(el('p',warnings.backup),button('手动备份',()=>previewAction('backup'),'primary'),el('h3','可恢复的快照'));
 if(!rows.length){d.append(el('p','暂无快照'));return}
 const bar=el('div',null,'line backup-tools'),count=el('small'),picked=new Set();
 const remove=button('删除所选',()=>previewRemoval(remove,[...picked]),'backup-remove');
 const all=button('删除全部',()=>previewRemoval(all,rows.map(s=>s.name)),'backup-remove');
 function update(){
  count.textContent='已选 '+picked.size+' / '+rows.length+' 份';
  remove.disabled=!picked.size;
 }
 bar.append(count,remove,all);d.append(bar);update();
 paged(d,rows,(box,snap)=>{
  const row=el('div',null,'backup-row'),check=el('input');
  check.type='checkbox';check.checked=picked.has(snap.name);
  check.setAttribute('aria-label','选择备份 '+backupTitle(snap)+' '+snap.name);
  check.onchange=()=>{if(check.checked)picked.add(snap.name);else picked.delete(snap.name);update()};
  row.append(check);box.append(row);
  const item=section(row,backupTitle(snap));
  item.append(el('p',summaryCounts(snap.counts)),el('small',snap.name),button('预览恢复',()=>previewAction('restore',{name:snap.name})));
 });
 async function previewRemoval(trigger,names){
  const every=names.length===rows.length;
  const {token,plan}=await backupRequest(trigger,'正在核对…',()=>api('organize/preview',{action:'delete_backups',names,all:every}));
  const previous=[...d.childNodes],scroll=$('modal').scrollTop;
  modal(every?'确认删除全部备份':'确认删除所选备份');
  const bytes=plan.backups.reduce((n,b)=>n+b.db_sig[1]+b.json_sig[1],0);
  d.append(el('strong','将永久删除 '+names.length+' 份备份 · '+(bytes/1048576).toFixed(2)+' MiB'),
   el('p',(every?'删除后将没有可恢复的快照。':'')+'此操作无法撤销。当前索引、审核记录和原图不受影响。','risk'));
  const cancel=button('取消',()=>{
   modal('备份恢复').append(...previous);$('modal').scrollTop=scroll;
  });
  const accept=button('确认永久删除',async()=>{
   await backupRequest(accept,'正在校验并删除…',async()=>{
    try{
     const result=await api('organize/confirm',{token,confirm:kind==='purge'?'永久删除':undefined});
     const fresh=await api('organize/history');
     modal('备份恢复');
     d.append(el('pre',[result.message,...result.errors].join('\n'),result.errors.length?'risk':''));
     backupList(d,fresh.backups);
    }catch(error){
     modal('删除备份').append(el('p',error.message+'。请刷新备份列表核对结果。','risk'),
      button('刷新备份列表',()=>organizePanel(true)));
    }
   });
  },'backup-remove');
  d.append(cancel,accept);cancel.focus();
  paged(d,plan.backups,(box,snap)=>box.append(el('pre',backupTitle(snap)+'\n'+snap.name)));
 }
 async function backupRequest(trigger,label,work){
  const original=trigger.textContent;
  trigger.textContent=label;d.inert=true;$('close').disabled=true;
  const stop=e=>e.preventDefault();
  $('modal').addEventListener('cancel',stop);
  try{return await work()}
  finally{
   trigger.textContent=original;d.inert=false;$('close').disabled=false;
   $('modal').removeEventListener('cancel',stop);
  }
 }
}
$('backups').onclick=()=>organizePanel(true);

$('rejectSection').onclick=$('rejectList').onclick=()=>openRejected(false);
let rejectRequest=0;
async function refreshRejectCount(){
 const ticket=++rejectRequest;
 try{
  const page=state?.items?.map(row=>row.version)||[];
  const {count,marked}=await api('rejections',{action:'count',page});
  if(ticket!==rejectRequest)return;
  $('rejectCount').textContent=count;
  const ids=new Set(marked);
  for(const card of $('grid').querySelectorAll('.card')){
   card.classList.toggle('reject-mark',ids.has(+card.dataset.id));
  }
 }catch{
  if(ticket===rejectRequest)$('rejectCount').textContent='';
 }
}
function openRejected(staged){
 return perform('读取待删除图片',()=>showRejected(staged));
}
async function showRejected(staged){
 const {rows}=await api('rejections',{action:staged?'staged':'list'});
 refreshRejectCount();
 const panel=modal('待删除'),tabs=el('div',null,'library-tabs');
 for(const [label,value] of [['已标记',false],['已暂存',true]]){
  const tab=button(label,()=>openRejected(value));
  tab.setAttribute('aria-pressed',String(value===staged));tabs.append(tab);
 }
 panel.append(tabs,el('p',staged?'以下是本工程已移到待删除目录的图片。可单张恢复，永久删除不可撤销。':
  '沉浸选图按 Delete 或在工作台勾选后标记。原图仍在原位置，可暂存后恢复，也可核对后永久删除。'));
 if(!rows.length){panel.append(el('p',staged?'没有已暂存图片':'暂无标记'));return}
 const grid=el('div',null,'reject-grid'),bar=el('div',null,'sample-actions'),amount=el('b');
 let page=0;
 const picked=new Set(),back=()=>openRejected(staged);
 const execute=button(staged?'预览永久删除':'移至待删除',()=>{
  const chosen=[...picked];
  const extra=staged?{operations:chosen.map(r=>r.id)}:{ids:chosen.map(r=>r.version)};
  return perform('检查文件',()=>showPreview(staged?'purge':'trash',{...extra,fromRejects:true},back));
 },staged?'library-delete':'primary');
 const direct=button('永久删除原图',()=>perform('核验已标记原图',()=>showPreview('delete_marked',{
  ids:[...picked].map(r=>r.version),revision:state.revision,fromRejects:true
 },back)),'library-delete');
 const remove=button('取消标记',()=>perform('取消标记',async()=>{
  await api('rejections',{action:'remove',items:[...picked].map(({version,sha256})=>({version,sha256}))});
  await showRejected(false);
 }));
 function sync(){
  amount.textContent='共 '+rows.length+' 张 · 已选 '+picked.size+' / 100';
  remove.disabled=!picked.size;
  direct.disabled=execute.disabled=!picked.size||[...picked].some(r=>r.valid===false);
 }
 const prev=button('上一页',()=>{page--;draw()}),next=button('下一页',()=>{page++;draw()});
 const current=()=>rows.slice(page*24,page*24+24);
 bar.append(amount,button('全选本页',()=>{for(const row of current())if(picked.size<100&&row.valid!==false)picked.add(row);draw()}),
 button('取消选择',()=>{picked.clear();draw()}),prev,next);
 if(!staged)bar.append(remove);
 bar.append(execute);
 if(!staged)bar.append(direct);
 function draw(){
  grid.replaceChildren();prev.disabled=!page;next.disabled=(page+1)*24>=rows.length;sync();
  for(const row of current()){
   const card=el('article'),label=el('label'),check=el('input'),img=el('img');
   check.type='checkbox';check.checked=picked.has(row);img.alt='加载预览';
   check.onchange=()=>{
    if(check.checked&&picked.size>=100){check.checked=false;toast('每批最多 100 张','error');return}
    if(check.checked)picked.add(row);else picked.delete(row);sync();
   };
   label.title=row.path;
   label.append(check,img,el('strong',row.path.split(/[\\/]/).pop()),el('span',row.path));card.append(label);grid.append(card);
   if(row.valid===false){img.alt='记录已变化，仅可取消标记';continue}
   if(staged)card.append(button('恢复原位',()=>previewAction('undo',{id:row.id,fromRejects:true},back)));
   api('thumb',{version:row.version,sha256:row.sha256,staged}).then(blob=>{
    if(!card.isConnected)return;
    const url=URL.createObjectURL(blob);
    img.onload=img.onerror=()=>URL.revokeObjectURL(url);img.src=url;
   }).catch(()=>{img.alt='预览不可用'});
  }
 }
 panel.append(bar,grid);draw();
}
