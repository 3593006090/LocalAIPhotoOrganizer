'use strict';
let referenceName='';
function updateSearchInfo(){
 const notes=[];
 if(filter.source)notes.push('来源 · '+Object.values(filter.source).flat().map(x=>x===true?'仅拍摄时间':x).join(' / '));
 $('sources').classList.toggle('primary',!!filter.source);
 $('dates').classList.toggle('primary',!!(filter.fromDate||filter.toDate));
 $('formats').classList.toggle('primary',!!filter.formats?.length);
 if(filter.formats?.length)notes.push(filter.formats.map(formatLabel).join(' / '));
 if(filter.pixels)notes.push(pixelText());
 $('resolution').classList.toggle('primary',!!filter.pixels);
 if(filter.semantic)notes.push('中文找图 · '+filter.semantic);
 if(filter.similar)notes.push('相似图片 · '+referenceName);
 if(filter.semantic||filter.similar)notes.push('按相似度排序，仅包含已分析的图片。分数不代表概率。');
 if(filter.fromDate||filter.toDate)notes.push((filter.fromDate||'不限')+' 至 '+(filter.toDate||'不限'));
 if((filter.semantic||filter.similar)&&!state.total)notes.push('请检查筛选条件或先运行“AI 打标签”。');
 for(const key of ['dates','sources','formats','resolution']){
  $(key).setAttribute('aria-pressed',String($(key).classList.contains('primary')));
 }
 $('queryInfo').textContent=notes.join('　');$('queryInfo').hidden=!notes.length;
}
async function searchNow(){
 clearTimeout(searchTimer);
 const text=$('mode').value==='text',q=$('search').value.trim();
 if(text&&!q)return toast('请输入想找的图片内容');
 Object.assign(filter,{similar:0,q:text?'':q,semantic:text?q:''});
 if(text){
  $('queryInfo').hidden=false;
  $('queryInfo').textContent='正在本地匹配图片，首次加载模型需要一点时间…';
 }
 // A thumbnail may have been opened while the filename debounce was pending.
 try{await reset({preserveFocus:!text})}catch(err){$('queryInfo').textContent=err.message;throw err}
}
$('resetFilters').onclick=clearFilters;
$('find').onsubmit=event=>{event.preventDefault();searchNow()};
$('mode').onchange=()=>{
 clearTimeout(searchTimer);
 $('search').placeholder=$('mode').value==='text'?'描述画面，例如：一只白色的狗':'搜索文件名';
 $('search').value='';$('search').focus();
 Object.assign(filter,{q:'',semantic:'',similar:0});reset();
};
$('search').oninput=()=>{
 clearTimeout(searchTimer);
 if($('mode').value==='name')searchTimer=setTimeout(searchNow,300);
 else if(!$('search').value){filter.semantic='';reset()}
};
function similarTo(row){
 if(!row.searchable)return toast('这张图还没有特征向量，请先运行“AI 打标签”。');
 pane('gallery');
 clearTimeout(searchTimer);$('search').value='';referenceName=row.name;
 Object.assign(filter,{q:'',semantic:'',similar:row.version});return reset();
}
$('dates').onclick=()=>{
 const d=modal('按日期筛选'),start=el('input'),end=el('input');
 start.type=end.type='date';start.value=filter.fromDate||'';end.value=filter.toDate||'';
 const strict=el('input'),label=el('label','仅拍摄时间','date-strict');
 const from=el('label','开始日期（含）'),to=el('label','结束日期（含）');
 start.id=from.htmlFor='dateStart';end.id=to.htmlFor='dateEnd';
 strict.type='checkbox';strict.checked=!!filter.source?.strict;label.prepend(strict);
 d.append(el('p','默认优先使用拍摄日期，缺失时使用文件创建或修改日期。每张图都会标明日期来源。'),label,
 from,start,to,end,
 button('应用日期',()=>{
  if(start.value&&end.value&&start.value>end.value)return alert('开始日期不能晚于结束日期');
  if(strict.checked)filter.source={...filter.source,strict:true};
  else if(filter.source){delete filter.source.strict;if(!Object.keys(filter.source).length)filter.source=null}
  filter.fromDate=start.value;filter.toDate=end.value;$('modal').close();reset();
 },'primary'),button('取消日期限制',()=>{filter.fromDate=filter.toDate='';$('modal').close();reset()}));
};

async function startDuplicates(){
 if(!confirm('只读检查已索引的图片，跳过已忽略或排除的图片。将核对文件内容并计算视觉特征。不会移动或删除文件。是否继续？'))return;
 await perform('启动重复图片检查',stage=>startTask('duplicates/start',{},stage));
}
async function downloadDuplicates(kind){
 if(!confirm('清单包含文件名、完整本地路径和哈希，将由浏览器保存到本机。请勿公开分享。继续导出 '+kind.toUpperCase()+'？'))return;
 return perform('导出重复图片清单',async()=>{
  const result=await api('duplicates/export',{kind});
  const url=URL.createObjectURL(new Blob([result.text],{type:'text/'+kind+';charset=utf-8'}));
  const link=el('a');link.href=url;link.download='重复图片清单-'+Date.now()+'.'+kind;link.click();
  setTimeout(()=>URL.revokeObjectURL(url),60000);
 },'清单已生成，请查看浏览器下载记录');
}
function releaseDuplicatePhotos(){
 const visible=new Set((state?.items||[]).map(x=>x.version));
 for(const [id,p] of photos)if(!visible.has(id)){
  p.then(url=>url&&URL.revokeObjectURL(url));photos.delete(id);
 }
}
$('modal').addEventListener('close',releaseDuplicatePhotos);
function duplicatesPanel(group=0,offset=0){
 return perform('加载重复图片',()=>showDuplicates(group,offset));
}
let keepRule="pixels";
async function showDuplicates(group,offset){
 const r=await api('duplicates/list',{group,offset,rule:keepRule}),d=modal('重复图片检查');
 releaseDuplicatePhotos();
 d.append(el('p','建索引后先去重，再清理待删除组，最后启动 AI 识别。完全重复按 SHA-256 判断，视觉近似需逐组核实。'),
 button(r.checked?'重新检查':'开始检查',startDuplicates,'primary'));
 if(!r.checked)return;
 d.append(button('导出 HTML',()=>downloadDuplicates('html')),button('导出 CSV',()=>downloadDuplicates('csv')),
 el('p','已检查 '+r.total+' 项 · 完全重复 '+r.exact+' 组 · 视觉近似 '+r.near+' 组 · 异常 '+r.errors+' 项'));
 if(r.errors){
  const errors=section(d,'查看异常（前十条）');
  for(const e of r.examples)errors.append(el('p',e.path+' · '+e.reason));
 }
 if(!r.kind)return;
 const controls=el('div',null,'line');
 const prev=button('上一组',()=>duplicatesPanel(r.number-1)),next=button('下一组',()=>duplicatesPanel(r.number+1));
 prev.disabled=!r.number;next.disabled=r.number+1>=r.exact+r.near;
 controls.append(prev,el('b',r.kind+' · 第 '+(r.number+1)+' / '+(r.exact+r.near)+' 组 · '+r.count+' 张'),next);
 d.append(controls);
 const rule=el('select');
 options(rule,{pixels:'分辨率最高，同分取最大文件',size:'文件最大',old:'时间最早',new:'时间最新'});
 rule.value=keepRule;
 rule.onchange=()=>{keepRule=rule.value;duplicatesPanel(r.number,offset)};
 const choose=(keep,allExact=false)=>{
  const msg=allExact?'按「'+rule.selectedOptions[0].text+'」为所有未处理的完全重复组各留一张':
   '保留「'+keep.name+'」，将本组其余 '+(r.count-1)+' 张加入待删除组';
  if(!confirm(msg+'？\n仅标记其余图片，AI 识别和归档会跳过这些图片。不会移动或删除文件。'))return;
  return perform('核对去重文件',async()=>{
   const result=await api('duplicates/choose',{token:r.token,group:r.number,keep:keep?.version,rule:keepRule,allExact});
   await refresh();
   await showDuplicates(allExact?r.exact:r.number+1,0);
   $('body').prepend(el('p','已加入待删除组 '+result.count+' 张，请在 AI 识别前核对并清理。'));
  });
 };
 d.append(el('label','推荐保留规则　'),rule,el('small','时间优先使用拍摄时间，缺失时使用文件时间。条件相同保留组内第一张。'));
 if(r.exact)d.append(button('批量择优 · 仅完全重复组',()=>choose(null,true)));
 if(r.processed)d.append(el('p','本组含已标记图片，请在待删除组核对或重新检测。'));

 const grid=el('div',null,'comparison');d.append(grid);
 for(const item of r.items){
  const card=el('article');
  if(!r.processed){
   const recommended=item.version===r.keep;
   card.append(button(recommended?'★ 推荐保留这张':'保留这张',()=>choose(item),recommended?'primary':''));
  }
  card.append(photo(item.version),el('h3',item.name),el('small',item.source+' · '+item.when),
   el('p',item.method+' · '+(item.method==='参照图'?'本组首图':'相似度 '+item.score.toFixed(3))),
   el('small',item.width+' × '+item.height+' · '+item.size.toLocaleString()+' 字节'),
   el('small','原路径：'+item.original_path));
  if(item.path!==item.original_path)card.append(el('small','当前路径：'+item.path));
  if(r.kind==='视觉近似'&&item.score===1&&item.method!=='参照图')card.append(el('small','视觉特征一致，文件内容不同。'));
  const hash=section(card,'文件哈希');hash.append(el('small',item.sha256));grid.append(card);
 }
 if(offset)d.append(button('上一页',()=>duplicatesPanel(group,offset-12)));
 if(offset+12<r.count)d.append(button('下一页',()=>duplicatesPanel(group,offset+12)));
}
$('duplicates').onclick=()=>duplicatesPanel();

const sourceDevices=['手机','独立相机','其他','未知'];
const sourceVisual=['实拍','截图','插画','聊天界面','应用界面','混合','未确定'];
function sourcePick(label,items,value,first){
 const input=el('select');input.setAttribute('aria-label',label);
 options(input,Object.fromEntries(items.map(x=>[x,x])),first);
 input.value=value||'';return input;
}
async function saveSource(revision,change){
 await api('sources/save',{revision,...change});
 $('modal').close();await refresh();toast('已保存到当前工程');
}
function sourceDetail(d,row){
 if(!row.source)return;
 d.append(el('p',row.sourceText));
 const box=section(d,'来源判断与单图纠正'),m=row.source.manual;
 const dev=sourcePick('单图设备',sourceDevices,m.device,'沿用设备判断');
 const vis=sourcePick('单图画面',sourceVisual,m.visual,'沿用画面判断');
 const evidence=row.board.evidence;
 if(evidence.adjustments)for(const [name,delta] of Object.entries(evidence.adjustments)){
  box.append(el('p',name+' · 来源修正 +'+delta+'（分数未经校准）'));
 }
 box.append(el('p','选择沿用可撤回纠正，不会改变归档目标。'),dev,vis,
  button('保存单图纠正',()=>saveSource(state.revision,{action:'manual',version:row.version,device:dev.value,visual:vis.value}),'write-action'));
 if(['未读取','读取异常'].includes(row.source.meta))box.append(button('重新读取拍摄信息',
  ()=>saveSource(state.revision,{action:'reread',version:row.version}),'write-action'));
 if(evidence.visualVotes)for(const [name,v] of Object.entries(evidence.visualVotes)){
  box.append(el('p',name+' · 原始画面 '+(v.yes?'匹配':'未匹配')+(v.score==null?'':' · '+v.score.toFixed(2))+
    ((evidence.assistedVotes?.[name]||evidence.votes[name])?.yes!==v.yes?' · 建议变化，需复核':'')));
 }
}
function previewEvent(ids,revision){
 if(!ids.length)return toast('没有可加入活动的图片');
 const d=modal('确认活动 · '+ids.length+' 张'),name=el('input'),grid=el('div'),chosen=new Set(ids);
 name.placeholder='活动标签名称';
 let offset=0;
 function draw(){
  grid.replaceChildren();
  for(const id of ids.slice(offset,offset+30)){
   const item=el('label'),check=el('input'),img=photo(id);
   check.type='checkbox';check.checked=chosen.has(id);
   check.onchange=()=>{if(check.checked)chosen.add(id);else chosen.delete(id)};
   img.style.cssText='width:112px;height:84px;object-fit:contain';
   item.style.display='inline-flex';item.append(check,img);grid.append(item);
  }
  grid.append(el('p',(offset+1)+' – '+Math.min(ids.length,offset+30)+' / '+ids.length));
  if(offset)grid.append(button('上一页',()=>{offset-=30;draw()}));
  if(offset+30<ids.length)grid.append(button('下一页',()=>{offset+=30;draw()}));
 }
 draw();
 d.append(el('p','默认勾选全部页。只添加人工标签，保留主题和目标。'),name,grid,
  button('添加活动标签',()=>{
   if(name.value.trim()&&chosen.size&&confirm('为 '+chosen.size+' 张添加「'+name.value+'」？'))
    return saveSource(revision,{action:'event',name:name.value,ids:[...chosen]});
  },'primary write-action'));
}
async function openSources(src=structuredClone(filter.source||{}),segments=null){
 const query={...filter,source:src},r=await api('sources',{filter:query,segments});
 const d=modal('来源与拍摄信息');
 d.append(el('b','全部 '+r.total+' · 当前筛选 '+r.current+' · 可识别 '+r.eligible+' · 待删除排除 '+r.marked),
  el('p','同组任选，跨组同时满足。同型号不能证明所有权。'),
  button('应用来源筛选',()=>{filter.source=Object.keys(src).length?src:null;$('modal').close();reset()},'primary'),
  button('清除来源条件',()=>{filter.source=null;$('modal').close();reset()}));
 const titles={quick:'快捷筛选',meta:'元数据',capture_strength:'拍摄依据',device:'设备',model:'厂商与型号',lens:'镜头',visual:'画面',review:'需要复核',time_source:'时间',scene:'场景',event:'活动标签'};
 for(const [k,title] of Object.entries(titles)){
  const values={...r.counts[k]};
  for(const x of src[k]||[])values[x]??=0;
  if(!Object.keys(values).length)continue;
  const box=k==='quick'?el('div',null,'source-options'):section(d,title+(src[k]?' · '+src[k].join(' / '):''));
  if(k==='quick')d.append(box);else box.classList.add('source-options');
  for(const [x,n] of Object.entries(values)){
   const set=new Set(src[k]),on=set.has(x);
   box.append(button(x+' · '+n,()=>{
    if(on)set.delete(x);else set.add(x);
    if(set.size)src[k]=[...set];else delete src[k];
    return openSources(src);
   },on?'primary':''));
  }
 }
 const strict=el('input');strict.type='checkbox';strict.checked=!!src.strict;
 strict.onchange=()=>{if(strict.checked)src.strict=true;else delete src.strict;openSources(src)};
 const label=el('label','仅拍摄时间（同时约束日期筛选）');label.prepend(strict);d.append(label);
 const event=section(d,'活动时间段与集中拍摄');
 event.open=!!segments||!!src.start||!!src.end;
 event.append(el('p','按设备当地钟表时间筛选，跨设备请核对时区。可先选型号。无时间图片请在图库勾选后补入。'));
 const times=['start','end'].map((k,i)=>{
  const input=el('input');input.type='datetime-local';input.step=1;input.value=src[k]||'';
  event.append(el('label',i?'结束（含）':'开始（含）'),input);return input;
 });
 function range(){
  ['start','end'].forEach((k,i)=>{if(times[i].value)src[k]=times[i].value;else delete src[k]});
  return {...filter,source:src};
 }
 event.append(button('预览时间段',async()=>{
  const f=range();if(!src.start||!src.end)return toast('请填写起止时间');
  const result=await api('sources',{filter:f,preview:true});previewEvent(result.ids,result.revision);
 }));
 if(selected.size)event.append(button('手动补入所选图片',()=>previewEvent([...selected],r.revision)));
 event.append(button('按此时间段筛选',()=>{
  range();if(!src.start&&!src.end)return toast('请填写拍摄时间');
  filter.source=src;$('modal').close();reset();
 }));
 const params={};
 for(const [key,text,def] of [['gap','间隔（分钟）',30],['minimum','最少张数',5],['limit','最长（分钟）',240]]){
  const input=el('input');input.type='number';input.value=segments?.[key]??def;params[key]=input;
  event.append(el('label',text),input);
 }
 event.append(button('查找集中拍摄',()=>{range();openSources(src,Object.fromEntries(Object.entries(params).map(([k,v])=>[k,v.value])))}));
 if(segments&&!r.groups.length)event.append(el('p','没有符合条件的分组'));
 for(const g of r.groups)event.append(button([g.hint?'活动候选':'集中拍摄',g.model,g.zone||'时区未知',g.start,g.end,g.ids.length+' 张'].join(' · '),()=>previewEvent(g.ids,r.revision)));
 if(r.groups.length>1)event.append(button('合并预览以上分组',()=>previewEvent(r.groups.flatMap(g=>g.ids),r.revision)));
 if(Object.keys(r.models).length){
  const box=section(d,'设备映射与常用设备'),model=el('select'),fav=el('input');
  options(model,Object.fromEntries(Object.entries(r.models).map(([k,n])=>[k,k+' · '+n+' 张'])));
  const dev=sourcePick('设备类型',sourceDevices,'','取消映射，沿用本地表');
  fav.type='checkbox';model.onchange=()=>{dev.value=r.devices[model.value]||'';fav.checked=r.favorites.includes(model.value)};
  model.onchange();const l=el('label','常用设备');l.prepend(fav);
  box.append(model,dev,l,button('保存设备设置',()=>{
   const count=r.models[model.value];
   if(confirm('仅当前工程，影响 '+count+' 张，继续？'))return saveSource(r.revision,{action:'map',model:model.value,count,device:dev.value,favorite:fav.checked});
  },'write-action'));
 }
}
$('sources').onclick=()=>openSources();
