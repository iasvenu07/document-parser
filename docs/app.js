import {parseFile} from './parser.js';

const $ = id => document.getElementById(id);
const icons = {
  help:'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M9 9a3 3 0 1 1 5 2c-2 1-2 2-2 3m0 3h.01',
  github:'M9 22v-3c-4 1-4-2-6-3m12 6v-4c0-1-.3-1.6-.8-2.1 3.2-.4 6.3-1.6 6.3-6.8a5.2 5.2 0 0 0-1.5-3.6 5 5 0 0 0-.2-3.5s-1-.3-3.8 1a14 14 0 0 0-6 0C6.3 1.7 5.2 2 5.2 2A5 5 0 0 0 5 5.5a5.2 5.2 0 0 0-1.5 3.6c0 5.2 3.1 6.4 6.3 6.8-.5.5-.8 1.2-.8 2.1v4',
  external:'M6 18 18 6M7 6h11v11', shield:'M12 2 3.5 6v5c0 5 3 8.5 8.5 11 5.5-2.5 8.5-6 8.5-11V6ZM8 12l3 3 5-6',
  upload:'M12 16V3m-5 5 5-5 5 5M4 15v5h16v-5',download:'M12 3v13m-5-5 5 5 5-5M4 15v5h16v-5',
  layers:'M2 7 12 2l10 5-10 5ZM2 12l10 5 10-5M2 17l10 5 10-5',page:'M5 2h9l5 5v15H5ZM14 2v6h5M9 12h6m-6 4h6',
  left:'m15 6-6 6 6 6',right:'m9 6 6 6-6 6',down:'m6 9 6 6 6-6',plus:'M5 12h14M12 5v14',minus:'M5 12h14',close:'M6 6l12 12M6 18 18 6',
  braces:'M9 3H7v6q0 3-4 3 4 0 4 3v6h2m6-18h2v6q0 3 4 3-4 0-4 3v6h-2',
  copy:'M9 9h12v12H9ZM15 5V3H3v12h2',check:'m4 12 5 5L20 6',
  heading:'M3 5h12M3 8V5m12 3V5M9 5v15m-3 0h6m2-8h7m-4-2v8q0 2 3 2',
  paragraph:'M3 5h18M3 10h18M3 15h18M3 20h12',
  caption:'M3 5h18v14H3ZM7 10h10M7 14h6',
  list_item:'M3 6h.2M3 12h.2M3 18h.2M8 6h13M8 12h13M8 18h13',
  table:'M3 4h18v16H3ZM3 10h18M3 15h18M10 10v10',
  figure:'M3 4h18v16H3Zm0 13 5-5 4 4 5-7 4 5M8 8h.1'
};
const labels = {heading:'Heading',paragraph:'Paragraph',list_item:'List item',caption:'Caption',table:'Table',figure:'Figure',unparsed:'Review'};
const colors = {heading:'#7743e2',paragraph:'#4663ca',list_item:'#337599',caption:'#2462c8',table:'#008371',figure:'#b85c10',unparsed:'#bb3247'};
const samples = {'illustrated.pdf':'Tables & figures','scanned.pdf':'Scanned PDF','report.docx':'Word report','columns.pdf':'Two columns','mixed.pdf':'Text & receipt','grid.png':'Table image','native.pdf':'Two pages','invoice.jpg':'Photo OCR'};
function el(tag, cls, text) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text !== undefined) node.textContent = text;
  return node;
}
function icon(name) {
  const ns = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(ns,'svg'), p = document.createElementNS(ns,'path');
  svg.setAttribute('viewBox','0 0 24 24');
  svg.setAttribute('aria-hidden','true');
  svg.classList.add('icon');
  p.setAttribute('d',icons[name] || icons.help);
  svg.append(p);
  return svg;
}
document.querySelectorAll('[data-icon]').forEach(n=>n.prepend(icon(n.dataset.icon)));
let result, pages, name, current = 1, selected, zoom = 100, showBoxes = true;
let controller, sampleData;
const source = $('paper'), list = $('list');
function save(href,file) {
  const a = el('a');
  a.href = href;
  a.download = file;
  document.body.append(a);
  a.click();
  a.remove();
}
const jsonText = () => JSON.stringify(result,null,2);
$('download').onclick = () => {
  const url = URL.createObjectURL(new Blob([jsonText()],{type:'application/json'}));
  save(url,name+'.json');
  setTimeout(()=>URL.revokeObjectURL(url),30000);
};
$('copy').onclick = async () => {
  try {
    await navigator.clipboard.writeText(jsonText());
    $('copy').replaceChildren(icon('check'),'Copied');
    setTimeout(()=>$('copy').replaceChildren(icon('copy')),1600);
  } catch {
    message('Clipboard access is unavailable. Use Download JSON to save the full result.');
  }
};
function tabs(json) {
  $('json').setAttribute('aria-pressed',json);
  $('elements').setAttribute('aria-pressed',!json);
  list.hidden=json;
  const code=$('code');
  code.hidden=!json;
  if(!json || code.hasChildNodes()) return;
  const preview=JSON.stringify(result,(key,v)=>key==='data_base64' && v.length>200 ? v.slice(0,60)+'… [full asset in download]' : v,2);
  if (preview.length>350000) {
    code.textContent=preview.slice(0,350000)+'\n… Preview shortened. Copy or download for full JSON.';
    return;
  }
  for(const part of preview.split(/("(?:[^"\\]|\\.)*"\s*:?)/g)) {
    if(part.startsWith('"')) code.append(el(part.endsWith(':')?'b':'i','',part));
    else code.append(part);
  }
}
$('json').onclick=()=>tabs(true);
$('elements').onclick=()=>tabs(false);

function tableView(data) {
  const table=el('table');
  const spans=new Map(data.spans.map(s=>[s.row+','+s.column,s]));
  const covered=new Set();
  data.rows.forEach((cells,i)=>{
    const row=table.insertRow();
    cells.forEach((s,j)=>{
      const key=i+','+j;
      if(covered.has(key))return;
      const cell=el(i?'td':'th','',s??'');
      const span=spans.get(key);
      if(span){
        cell.colSpan=span.column_span;
        cell.rowSpan=span.row_span;
        for(let y=i;y<i+span.row_span;y++)for(let x=j;x<j+span.column_span;x++)covered.add(y+','+x);
      }
      row.append(cell);
    });
  });
  return table;
}
function assetFor(e) {return result.assets.find(a=>a.id===e.asset_id);}
function bodyFor(e,container,flow=false){
  if(e.type==='table'){
    const grid=el('div',flow?'':'grid');
    grid.append(tableView(e.content));
    container.append(grid);
    return;
  }
  const asset=assetFor(e);
  if(asset?.media_type==='image/png'){
    const img=el('img');
    img.src='data:image/png;base64,'+asset.data_base64;
    img.alt=asset.alt_text || 'Extracted image';
    container.append(img);
    if(flow)return;
  }
  if(flow)container.append(e.content);
  else if(e.content || !asset) container.append(el('p',e.type,e.content || 'This region needs review.'));
}
function position(node,e,p){
  const [x,y,r,b]=e.bbox;
  Object.assign(node.style,{left:x/p.width*100+'%',top:y/p.height*100+'%',width:(r-x)/p.width*100+'%',height:(b-y)/p.height*100+'%'});
}
function pageView(){
  const p=result.pages[current-1];
  source.replaceChildren();
  source.style.aspectRatio=p.width+'/'+p.height;
  $('previewTitle').replaceChildren(icon('page'),p.geometry==='estimated_flow'?'Estimated layout':'Source');
  if(pages[current-1]){
    const img=el('img');
    img.alt=name+' page '+current;
    img.src=pages[current-1];
    source.append(img);
  }
  for(const e of result.elements.filter(e=>e.page===current)){
    if(!pages[current-1]){
      const block=el('div','flowBlock '+e.type);
      position(block,e,p);bodyFor(e,block,true);source.append(block);
    }
    const box=el('button','box');
    box.hidden=!showBoxes;
    box.style.setProperty('--tone',colors[e.type]);
    box.id='box-'+e.id;
    box.setAttribute('aria-label',e.id+' '+labels[e.type]);
    box.append(el('span','',e.id));
    position(box,e,p);
    box.onclick=()=>select(e,true);
    source.append(box);
  }
  $('prev').disabled=current<=1;
  $('next').disabled=current>=result.pages.length;
  $('pageNo').textContent='Page '+current+' of '+result.pages.length;
  $('canvas').scrollTo(0,0);
  setZoom(zoom);
}
function rows(){
  list.replaceChildren();
  for(const e of result.elements){
    const row=el('article','row');
    row.tabIndex=0;
    row.id='row-'+e.id;
    row.setAttribute('aria-expanded','false');
    row.style.setProperty('--tone',colors[e.type]);
    const bar=el('div','rowTop'), tag=el('span','tag',labels[e.type]);
    tag.prepend(icon(e.type));
    bar.append(tag,el('span','',e.id));
    const q=e.quality;
    if(q.ocr_confidence!=null)bar.append(el('span','',Math.round(q.ocr_confidence*100)+'% OCR'));
    if(q.flags.length)bar.append(el('span','flag','Review'));
    bar.append(el('small','','Page '+e.page),icon('down'));
    row.append(bar);bodyFor(e,row);
    row.onclick=()=>select(e,false);
    row.onkeydown=ev=>{
      if(ev.target===row && ['Enter',' '].includes(ev.key)){ev.preventDefault();select(e,false);}
    };
    list.append(row);
  }
}
function reveal(parent,node){
  const a=parent.getBoundingClientRect(),b=node.getBoundingClientRect();
  if(b.top<a.top || b.bottom>a.bottom)parent.scrollTop+=b.top-a.top-16;
  if(b.left<a.left || b.right>a.right)parent.scrollLeft+=b.left-a.left-16;
}
function deselect(){
  if(!selected)return;
  const old=$('row-'+selected);
  old.classList.remove('selected');
  old.setAttribute('aria-expanded','false');
  old.querySelector('.details')?.remove();
  $('box-'+selected)?.classList.remove('selected');
  selected=null;
}
function select(e,fromBox){
  const close=selected===e.id && !list.hidden;
  deselect();tabs(false);
  if(close)return;
  selected=e.id;
  if(current!==e.page){current=e.page;pageView();}
  const row=$('row-'+e.id),box=$('box-'+e.id);
  row.classList.add('selected');
  row.setAttribute('aria-expanded','true');
  box.classList.add('selected');
  const detail=el('div','details');
  const q=e.quality;
  const values=['Source · '+e.source,'Box · '+e.bbox.map(Math.round).join(', ')+' '+result.pages[current-1].unit];
  if(q.filled_fraction!=null)values.push(Math.round(q.filled_fraction*100)+'% cells filled');
  if(e.parent_section)values.push('Section '+e.parent_section);
  if(e.caption_id || e.target_id)values.push('Linked to '+(e.caption_id||e.target_id));
  for(const v of values)detail.append(el('span','',v));
  for(const f of q.flags)detail.append(el('span','flag',f.replaceAll('_',' ')));
  const asset=assetFor(e);
  if(asset?.media_type==='image/png'){
    const a=el('a','','Save figure ↓');
    a.download=name+'-'+e.id+'.png';
    a.href='data:image/png;base64,'+asset.data_base64;
    a.onclick=ev=>ev.stopPropagation();
    detail.append(a);
  }
  row.append(detail);
  if(fromBox)reveal(list,row);
  else if(showBoxes)reveal($('canvas'),box);
}
function setZoom(z){
  zoom=z;
  source.style.width=z+'%';
  $('zoom').textContent=z+'%';
  $('minus').disabled=z<=50;
  $('plus').disabled=z>=250;
}
$('zoom').onclick=()=>setZoom(100);
$('plus').onclick=()=>setZoom(zoom+25);
$('minus').onclick=()=>setZoom(zoom-25);
$('boxes').onclick=()=>{
  showBoxes=!showBoxes;
  $('boxes').setAttribute('aria-pressed',showBoxes);
  source.querySelectorAll('.box').forEach(n=>n.hidden=!showBoxes);
};
function turn(n){
  deselect();current+=n;pageView();
  const first=result.elements.find(e=>e.page===current);
  if(first && !list.hidden)reveal(list,$('row-'+first.id));
}
$('prev').onclick=()=>turn(-1);
$('next').onclick=()=>turn(1);

function present(file,data,sample){
  result=data.result;pages=data.pages;name=file;current=1;selected=null;zoom=100;
  $('name').textContent=file;
  $('mode').textContent=sample?'Sample':'Browser';
  $('fileType').replaceChildren(icon('page'),result.format.toUpperCase());
  $('fileType').classList.toggle('other',result.format!=='pdf');
  const count=(items,label)=>items.length+' '+label+(items.length===1?'':'s');
  $('summary').textContent=[count(result.pages,'page'),count(result.elements,'element'),count(result.assets,'asset')].join('  ·  ');
  $('count').textContent=result.elements.length;
  $('warning').hidden=!result.warnings.length;
  $('warning').textContent=result.warnings.map(w=>w.replaceAll('_',' ')).join(' · ');
  $('provenance').textContent=sample?'Sample output from the Python parser. Select an element to inspect its source and quality.':'Processed in your browser. Check estimated regions and OCR before using the results.';
  for(const opt of $('sampleList').children)opt.setAttribute('aria-current',sample && opt.dataset.file===name);
  $('workspace').hidden=false;
  $('code').replaceChildren();
  tabs(false);rows();pageView();list.scrollTop=0;
}
function message(s=''){
  $('notice').textContent=s;
  $('notice').hidden=!s;
}
async function run(file){
  controller?.abort();
  const job=new AbortController();
  controller=job;
  const sample=typeof file==='string';
  message();
  $('busy').hidden=false;
  $('workspace').hidden=true;
  const progress=s=>{if(!job.signal.aborted)$('loading').textContent=s;};
  progress(sample?'Loading examples…':'Reading '+file.name+'…');
  try{
    let data;
    if(sample){
      if(!sampleData){
        const response=await fetch('./samples.json',{signal:job.signal});
        if(!response.ok)throw Error('Could not load samples. Choose your own file or refresh the page.');
        sampleData=await response.json();
      }
      data=sampleData[file];
    }else data=await parseFile(file,progress,job.signal);
    if(!job.signal.aborted)present(sample?file:file.name,data,sample);
  }catch(error){
    if(!job.signal.aborted){
      const detail=error.message || 'This document could not be read.';
      message(result ? detail+' Showing the previous result for '+name+'.' : detail);
    }
  }finally{
    if(controller===job){
      $('busy').hidden=true;
      $('workspace').hidden=!result;
      controller=null;
    }
  }
}
$('cancel').onclick=()=>{
  controller?.abort();controller=null;$('busy').hidden=true;$('workspace').hidden=!result;
};
function menu(open){
  $('sampleList').hidden=!open;
  $('samples').setAttribute('aria-expanded',open);
}
for(const [s,desc] of Object.entries(samples)){
  const btn=el('button','',s);
  btn.dataset.file=s;btn.append(el('small','',desc));
  btn.onclick=()=>{menu(false);run(s);};
  $('sampleList').append(btn);
}
$('samples').onclick=()=>menu($('sampleList').hidden);
document.addEventListener('click',e=>{if(!e.target.closest('.picker'))menu(false);});
document.addEventListener('keydown',e=>{if(e.key==='Escape')menu(false);});
$('choose').onclick=()=>$('file').click();
$('file').onchange=e=>{
  const file=e.target.files[0];
  if(file)run(file);
  e.target.value='';
};
document.addEventListener('dragover',e=>{e.preventDefault();$('drop').classList.add('over');});
document.addEventListener('dragleave',e=>{if(!e.relatedTarget)$('drop').classList.remove('over');});
document.addEventListener('drop',e=>{
  e.preventDefault();$('drop').classList.remove('over');
  if(e.dataTransfer.files.length===1)run(e.dataTransfer.files[0]);
  else message('Choose one document at a time.');
});
$('help').onclick=$('private').onclick=()=>$('about').showModal();
$('close').onclick=()=>$('about').close();
run('illustrated.pdf');
