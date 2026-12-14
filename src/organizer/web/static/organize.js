'use strict';
const operations={trash:'移至待删除',copy:'复制',move:'移动第一步 · 创建副本',finish:'完成移动 · 移除源文件',undo_move:'撤销移动',undo_copy:'撤销复制',backup:'备份索引',restore:'恢复备份',recheck:'核对中断记录'};
const warnings={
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
function summaryCounts(x){return x.files+' 个文件 · '+x.reviews+' 条审核记录 · '+x.operations+' 条操作记录'}
async function previewAction(action,extra={}){
 if(extra.ids){
  if(!validSelection(extra.ids))return;
  extra.revision=state.revision;
 }
 const {token,plan}=await api('organize/preview',{action,...extra});
 const kind=plan.action,title=operations[kind],d=modal('操作预览 · '+title);
 d.append(el('p',warnings[kind]));
 if(plan.current)d.append(el('p','现有数据：'+summaryCounts(plan.current)));
 if(plan.backup)d.append(el('pre',plan.backup.created+'\n恢复到：'+summaryCounts(plan.backup.counts)));
 if(plan.target)d.append(el('p','整理目标：'+plan.target+' · '+plan.items.length+' 张 · '+(kind==='trash'?'待删除':'创建五个分类目录')+' · '+(plan.size/1048576).toFixed(2)+' MiB'));
 for(const i of plan.items||[]){
  const label=kind==='undo_copy'?'移除副本：':'来源：';
  d.append(el('pre',label+i.src+'\n'+(kind==='undo_copy'?'保留原图：':'目标：')+i.dst+'\n大小：'+i.src_sig[1]+' 字节'));
 }
 const accept=button('确认执行',async()=>{
  if(!confirm(title+(kind==='trash'?'（'+plan.items.length+' 张）':'')+'？\n'+warnings[kind]))return;
  accept.disabled=true;accept.textContent='执行中，请勿关闭';
  $('close').disabled=true;
  try{
   const result=await api('organize/confirm',{token});
   selected.clear();if(kind==='trash')await refresh();else await clearFilters();
   await organizePanel(['backup','restore'].includes(kind));
   $('body').prepend(el('pre',[result.message,...(result.errors||[])].join('\n')));
  }finally{$('close').disabled=false;accept.textContent='请重新预览'}
 },'primary');
 d.append(button('返回',()=>organizePanel(['backup','restore'].includes(kind))),accept);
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
 d.append(el('p','按分类复制或移动需要先确认分类。勾选图片后也可在图库直接移至待删除。'));
 if(selected.size){
   d.append(el('p','已勾选 '+selected.size+' 张'),button('预览复制',()=>previewAction('copy',{ids:[...selected]}),'primary'),
   button('预览移动',()=>previewAction('move',{ids:[...selected]})));
 }else d.append(el('p','请关闭窗口，勾选图片左上角的方框后再打开文件整理。'));
 d.append(el('h3','操作记录与撤销'));
 if(!data.records.length)d.append(el('p','暂无操作记录'));
 const labels={done:'已完成',ready:'已复制，待完成移动',registered:'待重新核对',undone:'已撤销',planned:'尚未开始',writing:'中断，需人工检查',error:'异常，需人工检查'};
 for(const op of data.records){
  const item=section(d,operations[op.kind]+' · '+labels[op.state]+' · '+op.src.split('\\').pop());
  item.append(el('pre',op.started+' UTC\n'+op.src+'\n→ '+op.dst+'\n批次 '+op.batch+'\nSHA-256 '+op.digest));
  if(op.error||op.state==='writing')item.append(el('p',(op.error||'上次操作未结束')+'。请核对两处文件及临时路径 '+op.stage));
  if(op.state==='registered')item.append(button('重新核对',()=>previewAction('recheck',{id:op.id})));
  if(op.state==='ready'&&['move','trash'].includes(op.kind))item.append(button('完成移动',()=>previewAction('finish',{id:op.id}),'primary'));
  if(op.state==='ready'&&op.kind==='undo_move')item.append(button('继续撤销移动',()=>previewAction('finish',{id:op.id}),'primary'));
  if(['ready','done'].includes(op.state)&&['move','copy','trash'].includes(op.kind))item.append(button(op.state==='ready'?'撤回副本':'撤销',()=>previewAction('undo',{id:op.id})));
  if(op.state==='ready'||op.state==='registered')item.open=true;
 }
}
$('trash').onclick=()=>previewAction('trash',{ids:[...selected]});
$('organize').onclick=()=>organizePanel();
$('backups').onclick=()=>organizePanel(true);
