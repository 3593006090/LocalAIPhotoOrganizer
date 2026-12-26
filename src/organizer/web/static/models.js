'use strict';
const modelDescriptions={
 siglip:'图片特征、中文找图和抽样推荐。所有识别方案都需要它。',
 qwen:'看图选标，也用于快速匹配后的疑难复判。支持 CPU。',
 qwen4:'精细选标，使用 4 位量化。需要 NVIDIA 显卡与量化依赖。'
};
const modelSize=bytes=>(bytes/2**30).toFixed(2)+' GiB';
function openModels(){
 const panel=modal('模型管理');
 const box=el('div',null,'model-library'),source=el('select'),list=el('div');
 const feedback=el('div','正在读取本机模型…','model-feedback');
 feedback.setAttribute('role','status');
 source.setAttribute('aria-label','模型下载源');
 options(source,{modelscope:'魔搭 ModelScope · 国内直连',mirror:'HF Mirror · 镜像',official:'Hugging Face · 官方'});
 const label=el('label','下载源');
 label.append(source);
 box.append(el('p','所有工程共用本机模型。识别时保留 SigLIP 2，再按需要选择 2B 或 4B。'),label,feedback,list);
 panel.append(box);
 let pending=false, timer;
 function active(){return box.isConnected&&$('modal').open}
 async function refresh(){
  if(!active())return;
  try{
   const state=await api('models/state');
   if(!active())return;
   const task=state.task;
   source.disabled=task.busy;
   feedback.replaceChildren();
   if(task.busy){
    list.inert=true;
    const bar=el('progress');
    if(task.total){bar.max=task.total;bar.value=task.done}
    feedback.append(el('b',task.message),bar);
    if(task.total)feedback.append(el('small',modelSize(task.done)+' / '+modelSize(task.total)));
    if(task.action==='download')feedback.append(button('停止下载',async e=>{
     e.currentTarget.disabled=true;
     await api('models/cancel');
    }));
    timer=setTimeout(refresh,800);
    return;
   }
   list.inert=false;
   list.replaceChildren();
   feedback.append(el('strong','本机模型占用 '+modelSize(state.models.reduce((sum,m)=>sum+m.used,0))));
   if(task.message)feedback.append(el('p',task.message));
   if(state.basic)feedback.append(el('p','当前为基础模式，识别还需安装 AI 运行环境。','risk'));
   for(const m of state.models){
    const row=el('section',null,'model-row'),title=el('div',null,'line');
    title.append(el('h3',m.name),el('span',m.complete?'已安装':m.present?'文件不完整':'未安装',m.complete?'installed':''));
    row.append(title,el('p',modelDescriptions[m.key]));
    if(m.key==='qwen4'&&!state.quant)row.append(el('p','缺少量化依赖，请运行 install_qwen4.bat。','risk'));
    const actions=el('div',null,'line');
    actions.append(el('small',modelSize(m.used)+' / '+modelSize(m.total)));
    const buttons=el('div');
    if(m.present)buttons.append(button('删除模型',()=>start(m,'delete'),'library-delete'));
    buttons.append(button(m.complete?'校验文件':m.present?'继续下载':'下载模型',()=>start(m,'download'),m.complete?'':'primary'));
    actions.append(buttons);
    row.append(actions);
    list.append(row);
   }
  }catch(error){
   feedback.replaceChildren(el('p',error.message,'risk'),button('重试',refresh));
  }
 }
 async function start(model,action){
  if(pending)return;
  if(action==='delete'&&!confirm('删除 '+model.name+' 的本机文件（'+modelSize(model.used)+'）？所有工程都会受影响。已有标注会保留，之后可重新下载。'))return;
  pending=true;
  clearTimeout(timer);
  list.inert=true;
  feedback.textContent='正在准备…';
  try{
   await api('models/start',{key:model.key,source:source.value,action,confirm:model.name});
   await refresh();
  }catch(error){
   list.inert=false;
   feedback.replaceChildren(el('p',error.message,'risk'),button('刷新',refresh));
  }finally{pending=false}
 }
 refresh();
}
$('models').onclick=openModels;
