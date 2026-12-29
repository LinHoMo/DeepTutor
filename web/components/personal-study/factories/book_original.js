/* eslint-disable react-hooks/immutability, react-hooks/preserve-manual-memoization, react-hooks/refs -- Prebuilt classic React factory modules executed once at module scope; React Compiler does not transform them. */
const factory = (function (React,api,loadPdf) {
  const h=React.createElement;
  const {useEffect,useRef,useState}=React;
  function Viewer({url,start,close,zh}) {
    const dialog=useRef(null);
    const canvas=useRef(null);
    const [file,setFile]=useState(null);
    const [page,setPage]=useState(start);
    const [zoom,setZoom]=useState(1);
    const [error,setError]=useState(false);
    const [ready,setReady]=useState(false);
    useEffect(()=>{
      const node=dialog.current;
      node.showModal();
      let stopped=false,task;
      async function read() {
        const loader=await loadPdf();
        const pdf=await loader.Iy();
        if (stopped) return;
        task=pdf.getDocument({url,withCredentials:true,rangeChunkSize:524288,disableAutoFetch:true,disableStream:true,
          cMapUrl:loader.Ok(),wasmUrl:loader.vg(),cMapPacked:true});
        const data=await task.promise;
        if (!stopped) setFile(data);
      }
      read().catch(()=>{if (!stopped) setError(true);});
      return ()=>{stopped=true;node.close();task?.destroy();};
    },[url]);
    useEffect(()=>{
      if (!file) return;
      let stopped=false,task;
      const element=canvas.current;
      setReady(false); setError(false);
      async function draw() {
        const sheet=await file.getPage(page);
        if (stopped) return;
        const base=sheet.getViewport({scale:1});
        const scale=Math.min(2*zoom,2900/Math.max(base.width,base.height));
        const viewport=sheet.getViewport({scale});
        element.width=Math.ceil(viewport.width);element.height=Math.ceil(viewport.height);
        task=sheet.render({canvasContext:element.getContext("2d"),viewport});
        await task.promise;
        if (!stopped) {element.parentNode.scrollTop=0;setReady(true);}
      }
      draw().catch(()=>{if(!stopped)setError(true);});
      return ()=>{stopped=true;task?.cancel();};
    },[file,page,zoom]);
    const text=(cn,en)=>zh?cn:en;
    const control=(name,action,disabled=false)=>h("button",{type:"button",onClick:action,disabled},name);
    return h("dialog",{ref:dialog,onCancel:close,"aria-label":text("原版 PDF","Original PDF"),className:"dt-original"},
      h("div",{className:"dt-original-bar"},
        control(text("上一页","Previous"),()=>setPage(page-1),!file||page<=1),
        h("strong",null,page+" / "+(file?.numPages || "…")),
        control(text("下一页","Next"),()=>setPage(page+1),!file||page>=file.numPages),
        control("−",()=>setZoom(z=>z-.25),zoom<=.75),control("+",()=>setZoom(z=>z+.25),zoom>=3),
        h("a",{href:url+"#page="+page,download:""},text("下载 PDF","Download PDF")),control(text("关闭","Close"),close)),
      h("div",{className:"dt-original-canvas"},
        error ? h("p",{role:"alert"},text("原版加载失败，请下载 PDF 查看。","Unable to load the original. Download the PDF to read it.")) :
          !ready && h("p",{role:"status"},text("正在打开原版…","Opening PDF…")),
        h("canvas",{ref:canvas,style:{width:100*zoom+"%",maxWidth:"none",height:"auto",visibility:ready?"visible":"hidden"}})));
  }
  function Original({block,zh,Markdown}) {
    const [open,setOpen]=useState(false);
    const {material_id:mid,locator}=block.metadata;
    const path="/api/reading/materials/"+encodeURIComponent(mid)+"/raw";
    const body=block.payload.body;
    const label=zh?"打开原版 PDF 第 "+locator+" 页":"Open original PDF at page "+locator;
    const url=api.y0(path);
    const first=body.split("\n",1)[0];
    if (!first.endsWith("]("+path+"#page="+locator+")")) return h(Markdown,{content:body,variant:"prose"});
    return h(React.Fragment,null,
      h("a",{href:url+"#page="+locator,className:"dt-original-link",onClick:event=>{
        if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
        event.preventDefault();setOpen(true);
      }},label),
      h(Markdown,{content:body.slice(first.length).trimStart(),variant:"prose"}),
      open && h(Viewer,{key:mid+locator,url,start:locator,zh,close:()=>setOpen(false)}));
  }
  return Original;
});
export default factory;
