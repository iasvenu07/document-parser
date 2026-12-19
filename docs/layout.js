const width=([x,,r])=>r-x, height=([,y,,b])=>b-y;
const area=b=>width(b)*height(b);
const inside=([x,y,r,b],[l,t,x2,y2])=>(x+r)/2>=l && (x+r)/2<=x2 && (y+b)/2>=t && (y+b)/2<=y2;
const merged=(a,b)=>[Math.min(a[0],b[0]),Math.min(a[1],b[1]),Math.max(a[2],b[2]),Math.max(a[3],b[3])];
function crop(canvas,[x,y,r,b]){
  const out=document.createElement('canvas');
  out.width=Math.max(1,Math.round(r-x));out.height=Math.max(1,Math.round(b-y));
  out.getContext('2d').drawImage(canvas,x,y,r-x,b-y,0,0,out.width,out.height);
  return out;
}
function quality(words,flags=[]){
  const scores=words.filter(w=>w.score!=null).map(w=>w.score);
  const q={flags};
  if(scores.length){
    q.ocr_confidence=Number((scores.reduce((a,b)=>a+b,0)/scores.length).toFixed(4));
    if(scores.some(s=>s<.75))q.flags.push('low_ocr_confidence');
  }
  return q;
}
// Group horizontal rules with matching ends. Confirm a grid using continuous vertical strokes.
function tablesIn(canvas){
  const w=canvas.width,h=canvas.height;
  const data=canvas.getContext('2d').getImageData(0,0,w,h).data;
  const dark=i=>data[i*4]+data[i*4+1]+data[i*4+2]<510;
  const groups=[];
  const min=Math.max(60,w*.16);
  for(let y=0;y<h;y++){
    let start=0;
    for(let x=0;x<=w;x++){
      if(x<w && dark(y*w+x))continue;
      if(x-start>=min){
        let group=groups.find(g=>Math.abs(g.l-start)<5 && Math.abs(g.r-x)<5 && y-g.last<h*.33);
        if(!group && groups.length<256){
          group={l:start,r:x,ys:[],last:-100};
          groups.push(group);
        }
        if(group){
          if(y-group.last>4)group.ys.push(y);
          group.last=y;
        }
      }
      start=x+1;
    }
  }
  const grids=[];
  for(const {l,r,ys} of groups){
    if(ys.length<3 || ys.at(-1)-ys[0]<30)continue;
    const xs=[];
    let prev=-10;
    for(let x=l;x<r;x++){
      let hits=0;
      for(let y=ys[0];y<=ys.at(-1);y++)if(dark(y*w+x))hits++;
      if(hits>.85*(ys.at(-1)-ys[0])){
        if(x-prev>5)xs.push(x);
        prev=x;
      }
    }
    if(xs.length>=3 && xs.length*ys.length<=50000)grids.push({xs,ys,box:[xs[0],ys[0],xs.at(-1),ys.at(-1)]});
  }
  return grids;
}
function removeRules(canvas,grids){
  const clean=crop(canvas,[0,0,canvas.width,canvas.height]);
  const ctx=clean.getContext('2d');
  ctx.fillStyle='#fff';
  for(const {xs,ys,box} of grids){
    for(const y of ys)ctx.fillRect(box[0]-3,y-3,width(box)+7,8);
    for(const x of xs)ctx.fillRect(x-3,box[1]-3,8,height(box)+7);
  }
  return clean;
}
// Color bands outside known text and raster regions can be vector plots. Flag all inferred crops.
function plotsIn(canvas,excluded){
  const w=canvas.width,h=canvas.height;
  const mask=crop(canvas,[0,0,w,h]);
  const ctx=mask.getContext('2d');
  ctx.fillStyle='#fff';
  for(const [l,t,r,b] of excluded)ctx.fillRect(l-2,t-2,r-l+4,b-t+4);
  const data=ctx.getImageData(0,0,w,h).data;
  const out=[];
  let active;
  for(let y=0;y<h;y+=2){
    let left=w,right=0,count=0;
    for(let x=0;x<w;x+=2){
      const i=4*(y*w+x),r=data[i],g=data[i+1],b=data[i+2];
      if(Math.max(r,g,b)-Math.min(r,g,b)>42 && Math.min(r,g,b)<185){
        left=Math.min(left,x);right=x;count++;
      }
    }
    if(count>Math.max(6,w*.009)){
      if(!active || y-active[3]>12){active=[left,y,right,y];out.push(active);}
      active[0]=Math.min(active[0],left);active[2]=Math.max(active[2],right);active[3]=y;
    }
  }
  return out.filter(b=>width(b)>w*.12 && height(b)>h*.034 && area(b)<w*h*.45)
    .map(([x,y,r,b])=>[Math.max(0,x-3),Math.max(0,y-3),Math.min(w,r+4),Math.min(h,b+4)]);
}
function linesFor(words){
  const lines=[];
  for(const word of words.sort((a,b)=>a.box[1]-b.box[1]||a.box[0]-b.box[0])){
    const mid=b=>(b[1]+b[3])/2;
    let row=lines.slice(-8).find(r=>Math.abs(mid(r.box)-mid(word.box))<Math.max(height(r.box),height(word.box))*.45);
    if(!row){row={box:word.box,words:[]};lines.push(row);}
    row.box=merged(row.box,word.box);
    row.words.push(word);
  }
  const parts=[];
  for(const row of lines){
    let group;
    for(const w of row.words.sort((a,b)=>a.box[0]-b.box[0])){
      if(!group || w.box[0]-group.box[2]>height(row.box)*2.2){
        group={box:w.box,words:[]};parts.push(group);
      }
      group.box=merged(group.box,w.box);group.words.push(w);
    }
  }
  return parts;
}
function readingOrder(entries,w){
  const sorted=entries.sort((a,b)=>a.box[1]-b.box[1]||a.box[0]-b.box[0]);
  let left=[],right=[];
  const ordered=[];
  function flush(){
    if(left.length>=2 && right.length>=2)ordered.push(...left,...right);
    else ordered.push(...[...left,...right].sort((a,b)=>a.box[1]-b.box[1]||a.box[0]-b.box[0]));
    left=[];right=[];
  }
  for(const e of sorted){
    if(e.box[2]<w*.505)left.push(e);
    else if(e.box[0]>w*.495)right.push(e);
    else{flush();ordered.push(e);}
  }
  flush();return ordered;
}
export async function analyzePage(canvas,words,images,job){
  const {width:w,height:h}=canvas;
  const p=job.doc.pages.at(-1);
  const pageBox=b=>b.map((v,i)=>v*(i%2?p.height/h:p.width/w));
  const clip=([x,y,r,b])=>[Math.max(0,x),Math.max(0,y),Math.min(w,r),Math.min(h,b)];
  const valid=b=>width(b)>.1 && height(b)>.1;
  words=words.map(a=>({...a,box:clip(a.box)})).filter(a=>valid(a.box));
  if(words.length>30000)throw Error('Too much text on one page. Split the document first.');
  const native=words.length>0;
  const grids=tablesIn(canvas);
  const items=[];
  const figures=images.filter(b=>area(b)<w*h*(native?.72:.5) && !grids.some(g=>inside(b,g.box)));
  const scan=!native || images.some(b=>area(b)>w*h*.72) && words.length<4;
  if(scan){
    const raster=grids.length?removeRules(canvas,grids):canvas;
    const recognized=await job.recognize(raster);
    words.push(...recognized.filter(a=>!words.some(n=>inside(a.box,n.box))));
  }
  job.signal.throwIfAborted();
  for(const g of grids){
    const {xs,ys,box}=g;
    const insideGrid=words.filter(t=>inside(t.box,box));
    const rows=Array.from({length:ys.length-1},()=>Array(xs.length-1).fill(''));
    for(const t of insideGrid.sort((a,b)=>a.box[1]-b.box[1]||a.box[0]-b.box[0])){
      const [x,y,r,b]=t.box;
      const i=ys.findIndex(v=>v>(y+b)/2)-1,j=xs.findIndex(v=>v>(x+r)/2)-1;
      if(i>=0 && j>=0)rows[i][j]=(rows[i][j]+' '+t.text).trim();
    }
    words=words.filter(t=>!inside(t.box,box));
    const ocr=insideGrid.some(t=>t.score!=null);
    items.push({box,type:'table',content:{rows,spans:[],unassigned_text:[]},source:ocr?'ocr':'native',
      quality:{...quality(insideGrid,['check_cell_boundaries']),table_method:ocr?'raster_grid':'pdf_grid'}});
  }
  const plots=job.doc.format==='pdf' && native ? plotsIn(canvas,[...grids.map(g=>g.box),...figures,...words.map(t=>t.box)]) : [];
  for(const box of [...figures,...plots]){
    const vector=plots.includes(box);
    const image=crop(canvas,box);
    const flags=vector?['inferred_figure']:[],captured=[];
    if(!vector && !scan && width(box)>w*.25 && height(box)>h*.07){
      try{captured.push(...await job.recognize(image));}
      catch{job.signal.throwIfAborted();flags.push('ocr_unavailable');}
    }
    const desc=captured.map(t=>t.text).join(' ');
    if(!desc)flags.push('generic_description');
    items.push({box,type:'figure',content:desc||(vector?'Chart or illustration':'Embedded image'),image,source:vector?'vector':'raster',quality:quality(captured,flags)});
  }
  const lines=linesFor(words);
  const sizes=lines.map(l=>height(l.box)).sort((a,b)=>a-b);
  const baseline=sizes[Math.floor((sizes.length-1)*.45)]||16;
  for(const line of lines){
    const content=line.words.map(t=>t.text).join(' ').replace(/\s+([,.!?])/g,'$1');
    const ratio=height(line.box)/baseline;
    const caption=/^(fig(?:ure)?\.?|table|chart)\s*\d/i.test(content);
    const list=/^(?:[•▪◦*–-]|\d+[.)]|[a-z][.)])\s+/i.test(content);
    const heading=ratio>1.25 && content.length<150;
    const type=caption?'caption':list?'list_item':heading?'heading':'paragraph';
    const level=type==='heading'?(ratio>1.65?1:2):list?1:null;
    const source=line.words.some(t=>t.score!=null)?'ocr':'native';
    items.push({type,content,box:line.box,source,quality:quality(line.words),level});
  }
  const joined=[];
  for(const e of readingOrder(items,w)){
    const last=joined.at(-1);
    const gap=last?e.box[1]-last.box[3]:0;
    if(e.type==='paragraph' && last?.type===e.type && e.source===last.source && gap>=-baseline*.2 && gap<baseline*.47 && Math.abs(e.box[0]-last.box[0])<baseline && e.source==='native'){
      last.content+=' '+e.content;last.box=merged(last.box,e.box);
    }else joined.push(e);
  }
  if(!joined.length)joined.push({type:'unparsed',content:'No readable text or table detected',source:'ocr',box:[0,0,w,h],quality:{flags:['no_readable_content']}});
  for(const item of joined)job.add(item.type,item.content,pageBox(item.box),item.source,item);
  job.previews.push(canvas.toDataURL('image/jpeg',.89));
  canvas.width=1;canvas.height=1;
}
