'use strict';

$('power').onclick=async()=>{
 const body=modal('电源管理'),panel=el('section',null,'power-panel');
 const status=el('p','正在读取 NVIDIA 驱动…');
 status.setAttribute('role','status');
 body.append(panel,status);
 let saving=false;
 async function load(mode){
  if(saving)return;
  saving=true;
  panel.inert=true;
  if(mode)body.inert=true;
  if(mode){
   $('close').disabled=true;
   status.textContent='正在应用并核对驱动设置…';
  }else status.textContent='正在读取 NVIDIA 驱动…';
  try{
   const info=mode?await api('power/apply',{mode,confirm:true}):await api('power');
   if(!panel.isConnected)return;
   render(info);
   status.textContent=mode?'驱动设置已保存。请结束当前任务后重启 LPO，再比较相同样本的识别速度。':'';
  }catch(error){
   status.textContent=error.message;
   panel.replaceChildren(button('重新读取',()=>load()));
  }finally{
   saving=false;panel.inert=false;
   if(mode){body.inert=false;$('close').disabled=false}
  }
 }
 function render(info){
  const actions=el('div',null,'power-actions');
  const current={high:'最高性能优先',default:'默认模式 · 继承全局设置',unavailable:'暂不可用'};
  panel.replaceChildren(el('small','NVIDIA 程序设置 · '+info.exe),el('h3',current[info.mode]));
  if(info.reason)panel.append(el('p',info.reason,'risk'));
  for(const [name,state,mhz,watts,usage,free] of info.gpus){
   const card=el('div',null,'gpu-reading');
   card.append(el('b',name+' · '+state));
   for(const [label,value] of [['核心频率',mhz+' MHz'],['功耗',watts+' W'],['利用率',usage+'%'],['可用显存',free+' MiB']]){
    const item=el('div');item.append(el('small',label),el('strong',value));card.append(item);
   }
   panel.append(card);
  }
  if(!info.gpus.length)panel.append(el('small','暂时无法获取显卡读数。'));
  const scope='驱动按程序名匹配。更改可能影响其他使用 '+info.exe+' 的程序，退出后仍会保留。';
  panel.append(el('p',scope,'risk'),
   el('p','最高性能优先可能增加功耗和风扇噪音，实际加速取决于驱动和任务。恢复默认只移除 LPO 设置的电源模式。'),
   el('small','不会更改 Windows 电源计划、全局配置、功耗上限或锁定显卡频率。'));
  for(const [mode,label] of [['high','最高性能优先'],['default','恢复默认']]){
   const action=button(label,()=>{
    if(confirm('确定为 '+info.exe+' 应用「'+label+'」？\n'+scope))load(mode);
   },mode==='high'?'primary':'');
   action.disabled=info.mode==='unavailable'||info.mode===mode;
   actions.append(action);
  }
  actions.append(button('刷新读数',()=>load()));
  if(busy||starting)panel.append(el('p','更改不会中断当前任务，可能需要重启 LPO 才能生效。'));
  panel.append(actions);
 }
 await load();
};
