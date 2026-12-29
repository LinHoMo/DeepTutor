const factory = (function (React) {
  const h = React.createElement;
  const {useEffect, useRef, useState} = React;
  const base = "/api/dashboard/english-courses/";
  function clock(seconds) {
    if (!Number.isFinite(seconds)) return "";
    const whole = Math.floor(seconds);
    const hours = Math.floor(whole / 3600);
    const pair = n => String(n).padStart(2,"0");
    return (hours ? hours+":" : "") + pair(Math.floor(whole/60)%60)+":"+pair(whole%60);
  }

  function Player({lesson, request, api, progress, next, icon, saves}) {
    const video = useRef(null);
    const saved = useRef(progress.data?.positions[lesson.id] || 0);
    const [segments,setSegments] = useState([]);
    const [playerError,setPlayerError] = useState("");
    const [message,setMessage] = useState("");
    const [saveError,setSaveError] = useState(false);
    const [busy,setBusy] = useState(false);
    const [loading,setLoading] = useState(true);
    const [filter,setFilter] = useState("");
    const path = base+lesson.id;
    const active = useRef(null);
    useEffect(() => {
      const ctrl = new AbortController();
      active.current = ctrl;
      const element = video.current;
      request(path+"/transcript",{signal:ctrl.signal}).then(data => {
        if (!ctrl.signal.aborted) setSegments(data.segments);
      }).catch(()=>{ if (!ctrl.signal.aborted) setMessage("读取已转写的片段失败，请重试。"); })
        .finally(()=>{ if (!ctrl.signal.aborted) setLoading(false); });
      const flush = () => save(element);
      window.addEventListener("pagehide",flush);
      return () => {
        window.removeEventListener("pagehide",flush);
        flush();
        ctrl.abort();
      };
    },[path]);

    function save(element) {
      if (!element || !element.dataset.played || element.readyState===0) return;
      const seconds = Math.min(element.currentTime, lesson.duration || Infinity);
      if (!Number.isFinite(seconds) || seconds===saved.current) return;
      saved.current = seconds;
      // Serialize saves across lesson changes so delayed requests cannot take over resume.
      saves.current = saves.current.then(async () => {
        try {
          await request(path+"/progress",{method:"PUT",keepalive:true,
            headers:{"Content-Type":"application/json"}, body:JSON.stringify({seconds})});
          progress.setData(old=>({last:lesson.id,positions:{...old?.positions,[lesson.id]:seconds}}));
          setSaveError(false);
        } catch {
          if (saved.current===seconds) saved.current = -1;
          setSaveError(true);
        }
      });
    }

    async function transcribe() {
      if (busy || loading) return;
      const seconds = Math.max(0,Math.floor(Math.min(video.current.currentTime,(lesson.duration || Infinity)-0.01)));
      setBusy(true); setMessage(""); setFilter("");
      try {
        const response = await request(path+"/transcript", {method:"POST",signal:active.current.signal,
          headers:{"Content-Type":"application/json"},body:JSON.stringify({seconds})});
        const byTime = new Map(segments.map(s=>[s.start,s]));
        for (const part of response.segments) byTime.set(part.start,part);
        setSegments([...byTime.values()].sort((a,b)=>a.start-b.start));
        setMessage(response.segments.length ? "已转写 "+clock(Math.floor(seconds/60)*60)+" 所在的一分钟" : "该片段未识别到语音");
      } catch (err) {
        if (err.name!=="AbortError") setMessage("转写失败，请确认本机语音服务可用后重试。");
      } finally {setBusy(false);}
    }
    const visible = segments.filter(s=>s.text.toLowerCase().includes(filter.trim().toLowerCase()));
    return h("div",{className:"prep-viewer"},
      h("h2",null,lesson.title),
      h("video",{ref:video,controls:true,playsInline:true,preload:"metadata",src:api.y0(path+"/video"),
        "aria-label":lesson.title, onLoadedMetadata:event=>{
          const player=event.currentTarget;
          if (!player.dataset.played && saved.current>0 && saved.current<player.duration-1) player.currentTime=saved.current;
        },onPlay:event=>{event.currentTarget.dataset.played="1";},
        onTimeUpdate:event=>{const el=event.currentTarget;if (Math.abs(el.currentTime-saved.current)>=12) save(el);},
        onPause:event=>save(event.currentTarget),onEnded:event=>save(event.currentTarget),
        onError:()=>setPlayerError("当前浏览器无法播放这节视频，可以打开原视频查看。")}),
      playerError && h("p",{role:"alert"},playerError),saveError && h("p",{role:"alert"},"播放进度暂未保存"),
      h("div", {className:"prep-row"},
        h("button",{className:"prep-main",type:"button",onClick:transcribe,disabled:busy||loading},busy?"正在本机转写…":"转写当前分钟"),
        h("a", {className:"prep-link",href:api.y0(path+"/video"),target:"_blank",rel:"noopener"},"原视频"),
        next && h("button",{type:"button",className:"prep-link",onClick:next},"下一课",icon("right",16))),
      message && h("p",{role:"status"},message),
      segments.length>0 && h("div",{className:"prep-transcript"},
        h("input",{type:"search",placeholder:"查找已转写的内容","aria-label":"查找已转写的内容",value:filter,onChange:e=>setFilter(e.target.value)}),
        !visible.length && h("p",null,"没有匹配的片段"),
        visible.map(segment=>h("button",{type:"button",key:segment.start,onClick:()=>{
          video.current.currentTime=segment.start;
          video.current.play().catch(()=>setMessage("已定位到片段，请点击播放。"));
        }},h("strong",null,clock(segment.start)),segment.text))));
  }

  return function EnglishPanel(props) {
    const {lessons,progress,icon} = props;
    const [selected,setSelected] = useState("");
    const [stage,setStage] = useState("");
    const [group,setGroup] = useState("");
    const [query,setQuery] = useState("");
    const activeRow = useRef(null);
    const current = lessons.find(lesson=>lesson.id===(selected || progress.data?.last)) || lessons[0];
    const ready = Boolean(progress.data || progress.error);
    const catalog = useRef(null);
    useEffect(()=>{
      const row=activeRow.current;
      if (catalog.current) catalog.current.scrollTop = row?.offsetTop || 0;
    },[current?.id,ready,query,stage,group]);
    if (!current) return h("p", {className:"prep-empty"},"请在通用工作区查看本机英语课程。");
    if (!ready) return h("p",{role:"status"},"正在读取播放进度…");
    const groupList = [...new Set(lessons.filter(l=>!stage||l.stage===stage).map(l=>l.group))];
    const words = query.toLowerCase().trim().split(/\s+/);
    const visible = lessons.filter(l=>(!stage || l.stage===stage) && (!group || l.group===group)
      && words.every(word=>[l.stage,l.group,l.title].join(" ").toLowerCase().includes(word)));
    const index = visible.indexOf(current);
    const next = index>=0 ? visible[index+1] : null;
    function choose(lesson) {setSelected(lesson.id);}
    function dropdown(value, choices, label, onChange) {
      return h("select",{value,"aria-label":label,onChange:e=>onChange(e.target.value)},
        h("option",{value:""},label), choices.map(text=>h("option",{key:text,value:text},text)));
    }
    return h(React.Fragment,null,
      h("div", {className:"prep-tools"},
        dropdown(stage,[...new Set(lessons.map(l=>l.stage))],"全部阶段",value=>{setStage(value);setGroup("");}),
        dropdown(group,groupList,"全部课程组",setGroup),
        h("input",{type:"search","aria-label":"搜索课程",placeholder:"搜索课程或知识点",value:query,onChange:e=>setQuery(e.target.value)})),
      progress.error && h("p",{role:"alert"},"读取续播进度失败"),
      h("div",{className:"prep-split prep-course"},
        h("div",{className:"prep-catalog"},h("h3",null,"课程目录 · "+visible.length+" 节"),
          h("div",{ref:catalog,className:"prep-list",role:"group","aria-label":"课程目录"},
            !visible.length && h("p", {className:"prep-empty"},"没有匹配的课程"),
            visible.map(lesson=>h("button",{key:lesson.id,type:"button",onClick:()=>choose(lesson),
              ref:lesson===current?activeRow:null,"aria-pressed":lesson===current},h("span",null,lesson.title),
              h("span",null, lesson.group+" · "+clock(lesson.duration),
                progress.data?.positions[lesson.id]>0 && " · 看到 "+clock(progress.data.positions[lesson.id])))))),
        h(Player,{...props,lesson:current,key:current.id,next:next?()=>choose(next):null})));
  };
});
export default factory;
