'use strict';
let referenceName='';
function updateSearchInfo(){
 const notes=[];
 if(filter.pixels)notes.push(pixelText());
 $('resolution').classList.toggle('primary',!!filter.pixels);
 if(filter.semantic)notes.push('中文找图 · '+filter.semantic);
 if(filter.similar)notes.push('相似图片 · '+referenceName);
 if(filter.semantic||filter.similar)notes.push('按相似度排序，仅包含已分析的图片。分数不代表概率。');
 if(filter.fromDate||filter.toDate)notes.push((filter.fromDate||'不限')+' 至 '+(filter.toDate||'不限'));
 if((filter.semantic||filter.similar)&&!state.total)notes.push('请检查筛选条件或先运行“AI 打标签”。');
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
 d.append(el('p','优先使用拍摄日期，缺失时使用文件创建或修改日期。每张图都会标明日期来源。'),
 el('label','开始日期（含）'),start,el('label','结束日期（含）'),end,
 button('应用日期',()=>{
  if(start.value&&end.value&&start.value>end.value)return alert('开始日期不能晚于结束日期');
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
