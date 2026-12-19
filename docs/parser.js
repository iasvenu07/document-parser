// Browser adapter for the Document 1.0 contract. No documents are sent to an API.
import {readWord} from './word.js';
import {analyzePage} from './layout.js';

const MB=1024**2;
const cdn='https://cdn.jsdelivr.net/npm/';
const pdfRoot=cdn+'pdfjs-dist@5.4.296/';
let tesseract;
function loadOCR(){
  if(!tesseract){
    tesseract=new Promise((resolve,reject)=>{
      const script=document.createElement('script');
      script.src=cdn+'tesseract.js@6.0.1/dist/tesseract.min.js';
      script.onload=()=>resolve(window.Tesseract);
      script.onerror=()=>{tesseract=null;reject(Error('OCR could not load. Check your internet connection.'));};
      document.head.append(script);
    });
  }
  return tesseract;
}
async function openWorker(job){
  job.progress('Loading English OCR…');
  const engine=await loadOCR();
  job.signal.throwIfAborted();
  const pending=engine.createWorker('eng',1,{
    workerPath:cdn+'tesseract.js@6.0.1/dist/worker.min.js',
    corePath:cdn+'tesseract.js-core@6.0.0',
    langPath:cdn+'@tesseract.js-data/eng@1.0.0/4.0.0_best_int',
    logger:m=>{
      if(m.status==='recognizing text')job.progress('Reading text on page '+job.page+' · '+Math.round(m.progress*100)+'%');
    }
  });
  let timer;
  const timeout=new Promise((_,reject)=>{
    timer=setTimeout(()=>reject(Error('OCR did not finish loading. Check your connection or try a smaller file.')),90000);
  });
  try{
    const w=await Promise.race([pending,timeout]);
    if(job.signal.aborted){w.terminate();job.signal.throwIfAborted();}
    return w;
  }catch(e){pending.then(w=>w.terminate(),()=>{});throw e;}
  finally{clearTimeout(timer);}
}
function canvasFor(w,h){
  const canvas=document.createElement('canvas');
  canvas.width=Math.max(1,Math.round(w));canvas.height=Math.max(1,Math.round(h));
  return canvas;
}
async function getBitmap(blob){
  const bitmap=await createImageBitmap(blob).catch(()=>{throw Error('The image is damaged or uses an unsupported format.');});
  if(bitmap.width*bitmap.height>24e6){bitmap.close();throw Error('Choose an image smaller than 24 megapixels.');}
  const k=Math.min(1,2800/Math.max(bitmap.width,bitmap.height));
  const canvas=canvasFor(bitmap.width*k,bitmap.height*k);
  const ctx=canvas.getContext('2d',{willReadFrequently:true});
  ctx.fillStyle='#fff';ctx.fillRect(0,0,canvas.width,canvas.height);
  ctx.drawImage(bitmap,0,0,canvas.width,canvas.height);
  const out={canvas,width:bitmap.width,height:bitmap.height};
  bitmap.close();
  return out;
}
function png(canvas){return canvas.toDataURL('image/png').split(',')[1];}
function identify(b){
  const start=new TextDecoder().decode(b.subarray(0,1024));
  if(start.trimStart().startsWith('%PDF-'))return 'pdf';
  if(b[0]===80 && b[1]===75)return 'docx';
  if(b[0]===137 && start.slice(1,4)==='PNG')return 'png';
  if(b[0]===255 && b[1]===216 && b[2]===255)return 'jpeg';
  if(b[0]===208 && b[1]===207)throw Error('Remove Office encryption or export the file as a DOCX.');
  throw Error('Unsupported file. Choose a PDF, DOCX, PNG or JPEG document.');
}
function makeJob(format,progress,signal){
  let section=null,list=null,assetSize=0;
  const sections=[];
  const doc={schema_version:'1.0',format,pages:[],elements:[],assets:[],warnings:[]};
  const job={doc,signal,progress,page:0,previews:[],getBitmap,
    warn(s){if(!doc.warnings.includes(s))doc.warnings.push(s);},
    async recognize(canvas){
      signal.throwIfAborted();
      job.worker??=await openWorker(job);
      const {data}=await job.worker.recognize(canvas,{}, {blocks:true});
      const words=[];
      for(const block of data.blocks??[])for(const p of block.paragraphs)for(const line of p.lines)for(const w of line.words){
        const {x0,y0,x1,y1}=w.bbox;
        if(w.text.trim() && x1>x0 && y1>y0)words.push({text:w.text.trim(),box:[x0,y0,x1,y1],score:Math.max(0,Math.min(1,w.confidence/100))});
      }
      return words;
    },
    addPage(width,height,unit,estimated=false){
      if(job.page>=100)throw Error('The browser supports up to 100 pages per file.');
      ++job.page;
      doc.pages.push({number:job.page,width,height,unit,geometry:estimated?'estimated_flow':'source'});
    },
    add(type,content,bbox,source,opts={}){
      if(doc.elements.length>=12000)throw Error('Too many elements to display. Try splitting the document.');
      const id='e'+(doc.elements.length+1);
      const level=opts.level??null;
      if(type==='heading'){
        while(sections.length && sections.at(-1).level>=level)sections.pop();
        section=sections.at(-1)?.id??null;
      }
      if(type==='list_item')list??='list-'+id;
      else list=null;
      const q={ocr_confidence:null,table_method:null,filled_fraction:null,flags:[],...opts.quality};
      if(type==='table'){
        const cells=content.rows.flat().filter(x=>x!==null);
        q.filled_fraction=cells.filter(x=>x.trim()).length/(cells.length||1);
        if(q.filled_fraction<.65)q.flags.push('sparse_table');
      }
      const e={id,type,content,page:job.page,bbox:bbox.map(x=>Math.round(x*1000)/1000),
        source,parent_section:section,level,list_id:list,asset_id:null,caption_id:null,target_id:null,
        anchor:opts.anchor??null,quality:q};
      if(type==='figure'){
        const data=png(opts.image);
        assetSize+=data.length;
        if(assetSize>36*MB)throw Error('Too much image data. Try splitting the document.');
        e.asset_id='a'+(doc.assets.length+1);
        doc.assets.push({id:e.asset_id,media_type:'image/png',data_base64:data,alt_text:content||'Document figure'});
      }
      if(type==='heading'){sections.push(e);section=id;}
      doc.elements.push(e);
    }
  };
  return job;
}
function captions({elements,assets}){
  for(let i=0;i<elements.length;i++){
    const c=elements[i];
    if(c.type!=='caption')continue;
    const table=/^table\b/i.test(c.content);
    const choices=[elements[i-1],elements[i+1]];
    if(table)choices.reverse();
    const target=choices.find(e=>e?.page===c.page && !e.caption_id && e.type===(table?'table':'figure'));
    if(!target){c.quality.flags.push('unlinked_caption');continue;}
    target.caption_id=c.id;c.target_id=target.id;
    if(target.asset_id)assets.find(a=>a.id===target.asset_id).alt_text=c.content;
  }
}
async function pdfPages(bytes,job){
  job.progress('Loading the PDF reader…');
  const lib=await import(pdfRoot+'build/pdf.min.mjs').catch(()=>{throw Error('Could not load the PDF reader. Check the connection and use a current browser.');});
  lib.GlobalWorkerOptions.workerSrc=pdfRoot+'build/pdf.worker.min.mjs';
  const task=lib.getDocument({data:bytes,isEvalSupported:false,standardFontDataUrl:pdfRoot+'standard_fonts/',cMapUrl:pdfRoot+'cmaps/',cMapPacked:true,wasmUrl:pdfRoot+'wasm/',maxImageSize:24e6});
  const stop=()=>task.destroy();
  job.signal.addEventListener('abort',stop,{once:true});
  try{
    const pdf=await task.promise;
    if(pdf.numPages>100)throw Error('Choose a PDF with 100 pages or fewer.');
    for(let n=1;n<=pdf.numPages;n++){
      job.signal.throwIfAborted();
      job.progress('Reading page '+n+' of '+pdf.numPages+'…');
      const page=await pdf.getPage(n);
      const {width,height}=page.getViewport({scale:1});
      if(!(width>=1 && height>=1 && isFinite(width+height)))throw Error('Invalid PDF page dimensions.');
      job.addPage(width,height,'pt');
      const scale=Math.min(2.5,2300/Math.max(width,height));
      const viewport=page.getViewport({scale});
      const canvas=canvasFor(viewport.width,viewport.height);
      await page.render({canvasContext:canvas.getContext('2d',{willReadFrequently:true}),viewport}).promise;
      const words=[];
      for(const item of (await page.getTextContent()).items){
        if(!item.str?.trim())continue;
        const [a,b,c,d,x,y]=lib.Util.transform(viewport.transform,item.transform);
        const h=Math.hypot(c,d)||Math.hypot(a,b);
        const w=item.width*scale;
        if(Math.abs(b)>Math.abs(a))job.warn('Rotated text may need review.');
        if(w>0 && h>0)words.push({text:item.str.trim(),box:[x,y-.82*h,x+w,y+.18*h]});
      }
      const images=[],stack=[];
      let transform=viewport.transform;
      const ops=await page.getOperatorList();
      for(let i=0;i<ops.fnArray.length;i++){
        const op=ops.fnArray[i],args=ops.argsArray[i];
        if(op===lib.OPS.save)stack.push(transform);
        else if(op===lib.OPS.restore)transform=stack.pop()||viewport.transform;
        else if(op===lib.OPS.transform)transform=lib.Util.transform(transform,args);
        else if(op===lib.OPS.paintImageXObject || op===lib.OPS.paintInlineImageXObject){
          const [a,b,c,d,x,y]=transform;
          const xs=[x,x+a,x+c,x+a+c],ys=[y,y+b,y+d,y+b+d];
          const box=[Math.max(0,Math.min(...xs)),Math.max(0,Math.min(...ys)),Math.min(canvas.width,Math.max(...xs)),Math.min(canvas.height,Math.max(...ys))];
          if(box[2]-box[0]>18 && box[3]-box[1]>18)images.push(box);
        }
      }
      await analyzePage(canvas,words,images,job);
      page.cleanup();
    }
  }catch(e){
    if(e.name==='PasswordException')throw Error('This PDF is encrypted. Remove its password before parsing.');
    if(e.name==='InvalidPDFException' || e.name==='FormatError')throw Error('The PDF could not be read. Try re-exporting the original document.');
    throw e;
  }finally{
    job.signal.removeEventListener('abort',stop);
    await task.destroy();
  }
}
export async function parseFile(file,progress,signal){
  if(!file.size)throw Error('This file is empty. Choose a different document.');
  if(file.size>25*MB)throw Error('Choose a file up to 25 MB.');
  const bytes=new Uint8Array(await file.arrayBuffer());
  signal.throwIfAborted();
  const format=identify(bytes);
  const job=makeJob(format,progress,signal);
  const onAbort=()=>job.worker?.terminate();
  signal.addEventListener('abort',onAbort,{once:true});
  try{
    if(format==='docx')await readWord(bytes,job);
    else if(format==='pdf')await pdfPages(bytes,job);
    else{
      const {canvas,width,height}=await getBitmap(file);
      job.addPage(width,height,'px');
      await analyzePage(canvas,[],[],job);
    }
    signal.throwIfAborted();
    captions(job.doc);
    if(!job.doc.elements.length)throw Error('No readable content found. Try another document.');
    return {result:job.doc,pages:job.previews};
  }finally{
    signal.removeEventListener('abort',onAbort);
    await job.worker?.terminate();
  }
}
