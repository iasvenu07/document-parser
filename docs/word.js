// Read only the required OOXML parts. Never follow external relationships.
const xml=new TextDecoder();
const all=(e,name)=>[...e.getElementsByTagNameNS('*',name)];
const attr=(e,name)=>e?.getAttribute('w:'+name);
const value=(e,name)=>attr(all(e,name)[0],'val');
const text=e=>all(e,'t').map(t=>t.textContent).join('');
const invalid=()=>Error('Invalid DOCX. Export the original document as an unencrypted Word file.');
function archive(bytes){
  const view=new DataView(bytes.buffer);
  const u16=i=>view.getUint16(i,true),u32=i=>view.getUint32(i,true);
  let end=bytes.length-22;
  while(end>=Math.max(0,bytes.length-65557) && u32(end)!==0x06054b50)end--;
  if(end<0 || u32(end)!==0x06054b50)throw invalid();
  const entries=new Map();
  let pos=u32(end+16),size=0;
  if(u16(end+10)>3000)throw invalid();
  for(let i=0;i<u16(end+10);i++){
    if(u32(pos)!==0x02014b50 || (u16(pos+8)&1))throw invalid();
    const len=u16(pos+28);
    const name=xml.decode(bytes.subarray(pos+46,pos+46+len));
    const uncompressed=u32(pos+24);
    size+=uncompressed;
    if(size>100*1024**2)throw Error('The expanded Word file exceeds 100 MB.');
    entries.set(name,{start:u32(pos+42),compressed:u32(pos+20),uncompressed,method:u16(pos+10)});
    pos+=46+len+u16(pos+30)+u16(pos+32);
  }
  if(!entries.has('word/document.xml') || !entries.has('[Content_Types].xml'))throw invalid();
  const cache=new Map();
  async function get(name){
    if(cache.has(name))return cache.get(name);
    const entry=entries.get(name);
    if(!entry)return null;
    const {start,compressed,uncompressed,method}=entry;
    if(u32(start)!==0x04034b50 || ![0,8].includes(method))throw invalid();
    const at=start+30+u16(start+26)+u16(start+28);
    if(at+compressed>bytes.length)throw invalid();
    let data=bytes.subarray(at,at+compressed);
    if(method===8){
      const stream=new Blob([data]).stream().pipeThrough(new DecompressionStream('deflate-raw'));
      const reader=stream.getReader();
      data=new Uint8Array(uncompressed);
      let written=0;
      while(true){
        const {done,value}=await reader.read();
        if(done)break;
        if(written+value.length>uncompressed){await reader.cancel();throw invalid();}
        data.set(value,written);written+=value.length;
      }
      if(written!==uncompressed)throw invalid();
    }
    if(data.length!==uncompressed)throw invalid();
    cache.set(name,data);
    return data;
  }
  return {get,async part(name){
    const buf=await get(name);
    if(!buf)return null;
    if(buf.length>12*1024**2)throw Error('The Word XML exceeds the browser limit.');
    const s=xml.decode(buf);
    if(/<!DOCTYPE/i.test(s))throw invalid();
    const doc=new DOMParser().parseFromString(s,'application/xml');
    if(doc.querySelector('parsererror'))throw invalid();
    return doc;
  }};
}
function wordTable(table){
  const rows=[],spans=[],vertical=new Map();
  let width=0;
  for(const tr of [...table.children].filter(e=>e.localName==='tr')){
    const line=[];
    for(const tc of [...tr.children].filter(e=>e.localName==='tc')){
      const n=Math.min(200,Math.max(1,parseInt(value(tc,'gridSpan'),10)||1));
      const col=line.length;
      if((rows.length+1)*Math.max(width,col+n)>50000)throw Error('The Word table exceeds 50,000 cells.');
      const merge=all(tc,'vMerge')[0];
      if(merge && attr(merge,'val')!=='restart' && vertical.has(col)){
        vertical.get(col).row_span++;
        line.push(...Array(n).fill(null));
      }else{
        const span={row:rows.length,column:col,row_span:1,column_span:n};
        if(n>1 || merge)spans.push(span);
        if(merge)vertical.set(col,span);else vertical.delete(col);
        line.push(all(tc,'p').map(text).join('\n').trim(),...Array(n-1).fill(null));
      }
    }
    width=Math.max(width,line.length);
    rows.push(line);
  }
  if(rows.length*width>50000)throw Error('The Word table exceeds 50,000 cells.');
  for(const row of rows)while(row.length<width)row.push(null);
  return {rows,spans,unassigned_text:[]};
}
export async function readWord(bytes,job){
  job.progress('Reading Word document…');
  let zip,doc,rels;
  try{
    zip=archive(bytes);
    doc=await zip.part('word/document.xml');
    rels=await zip.part('word/_rels/document.xml.rels');
  }catch(e){throw e instanceof RangeError || e instanceof TypeError ? invalid() : e;}
  const body=all(doc,'body')[0];
  if(!body)throw invalid();
  const files=new Map();
  if(rels)for(const r of all(rels,'Relationship')){
    const dst=r.getAttribute('Target');
    if(r.getAttribute('TargetMode')!=='External' && /^media\/[^/]+\.(png|jpe?g)$/i.test(dst))files.set(r.getAttribute('Id'),'word/'+dst);
  }
  job.warn('Word pages and boxes are estimated. The preview shows the extracted body.');
  const size=all(doc,'pgSz')[0];
  const w=Math.max(200,Math.min(2400,+attr(size,'w')/20||612));
  const h=Math.max(250,Math.min(2400,+attr(size,'h')/20||792));
  const margin=Math.min(54,w*.1);
  let y=margin,breakBefore=true,anchor;
  function add(type,str,height,extras={},width=w-margin*2){
    height=Math.min(height,h-margin*2);
    if(breakBefore || y+height>h-margin){
      job.addPage(w,h,'pt',true);
      breakBefore=false;y=margin;
    }
    const quality={flags:['estimated_geometry'],...extras.quality};
    job.add(type,str,[margin,y,margin+width,y+height],'docx',{...extras,anchor,quality});
    y+=height+10;
  }
  const indices={p:0,tbl:0};
  for(const node of body.children){
    job.signal.throwIfAborted();
    const tag=node.localName;
    if(!Object.hasOwn(indices,tag))continue;
    anchor='/w:document/w:body/w:'+tag+'['+(++indices[tag])+']';
    if(tag==='tbl'){
      const table=wordTable(node);
      if(table.rows.length)add('table',table,table.rows.length*24,{quality:{table_method:'docx_grid'}});
      continue;
    }
    const str=text(node).trim(),style=value(node,'pStyle')||'';
    if(all(node,'pageBreakBefore').length)breakBefore=true;
    if(str){
      const heading=style.match(/^(?:heading|title)\s*(\d*)/i);
      const list=/list|bullet/i.test(style)||all(node,'numPr').length;
      const type=heading?'heading':/caption/i.test(style)||/^(figure|table|fig\.)\s*\d/i.test(str)?'caption':list?'list_item':'paragraph';
      const level=heading?Number(heading[1])||1:list?(Number(value(node,'ilvl'))||0)+1:null;
      add(type,str,(heading?24:16)*Math.ceil(str.length/Math.max(12,Math.floor((w-2*margin)/(heading?9:6.5)))),{level});
    }
    for(const draw of all(node,'drawing')){
      const blip=all(draw,'blip')[0];
      const path=files.get(blip?.getAttribute('r:embed'));
      const data=path?await zip.get(path):null;
      const title=all(draw,'docPr')[0]?.getAttribute('descr')||'Embedded figure';
      if(!data){add('unparsed','Unsupported embedded object',54,{quality:{flags:['estimated_geometry','unsupported_drawing']}});continue;}
      const {canvas}=await job.getBitmap(new Blob([data]));
      const extent=all(draw,'extent')[0];
      const width=Math.min(+extent?.getAttribute('cx')/12700||canvas.width*.75,w-2*margin);
      add('figure',title,Math.max(1,width*canvas.height/canvas.width),{image:canvas},width);
    }
    if(all(node,'br').some(n=>attr(n,'type')==='page'))breakBefore=true;
  }
}
