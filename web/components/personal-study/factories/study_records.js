/* eslint-disable react-hooks/immutability, react-hooks/preserve-manual-memoization, react-hooks/refs -- Prebuilt classic React factory modules executed once at module scope; React Compiler does not transform them. */
const factory = (function (React, api, css, subjects) {
  const h = React.createElement;
  const {useState, useEffect, useRef} = React;
  const endpoint = "/api/dashboard/study-categories";
  const changed = "deeptutor:study-categories-changed";
  const {initial,empty,categoryOf} = subjects;
  const types = {books:"书籍", reading:"沉浸式阅读", watching:"视频", mastery:"精通之路", practice:"练习", session:"对话"};
  const colors = ["#528ce9", "#e79a2b", "#22ad94", "#a885ef", "#de7493", "#54adcc"];
  const normalize = s => s.normalize("NFKC").trim().toLowerCase();
  const button = (text,onClick,props={}) => h("button", {type:"button",onClick,...props},text);
  function select(label,value,options,onChange,props={}) {
    return h("select", {"aria-label":label,value,onChange:e=>onChange(e.target.value),...props},
      options.map(({id,name})=>h("option",{key:id,value:id},name)));
  }

  // A single imported question becomes a group when its second question arrives.
  // Mirror the native group key in both cases so the user's assignment follows it.
  function describe(rows, sources, side, config) {
    const books = new Map(sources.books.map(b=>["book:"+(b.content_workspace_id||"")+":"+b.id,b]));
    const collections = new Map(sources.reading.map(c=>["reading:"+(c.content_workspace_id||"")+":"+c.workspace_id,c]));
    const origins = new Map();
    for (const item of sources.practice || []) {
      const prefix = "practice:"+(item.content_workspace_id||"")+":";
      const session = item.session_id?.trim();
      const source = item.origin_ref?.trim();
      if (session) origins.set(prefix+item.id,prefix+"session:"+session);
      else if (source) origins.set(prefix+item.id,prefix+"origin:"+(item.origin_type||"")+":"+source+":"+(item.material_id?.trim()||""));
    }
    return rows.map(entry=>{
      const record = side ? entry.record : entry;
      const key = origins.get(entry.key) || (record ? entry.key : "loose:"+entry.key);
      const book = books.get(key);
      const collection = collections.get(key);
      return {key, entry, title:record?.title || entry.session?.title || "新对话", kind:record?.kind || entry.resourceKind || "session",
        reading:book?.reading, files:collection?.tabs.length, category:categoryOf(config,key,book,collection)};
    });
  }

  function CategoryMenu({choices,active,type,choose,open,disabled,counts}) {
    const [search,setSearch] = useState("");
    const panel = useRef(null);
    const trigger = useRef(null);
    const id = React.useId();
    const label = choices.find(c=>c.id===active)?.name || types[type] || "全部";
    function position() {
      const box = trigger.current.getBoundingClientRect();
      const el = panel.current;
      const mobile = matchMedia("(max-width: 767px)").matches;
      const viewport = window.visualViewport;
      if (mobile) {
        const height = viewport?.height || innerHeight;
        const offset = Math.max(0,innerHeight-height-(viewport?.offsetTop||0));
        Object.assign(el.style,{left:"8px",width:"calc(100vw - 16px)",top:"auto",bottom:(offset+8)+"px",maxHeight:Math.min(height-24,640)+"px"});
        return;
      }
      const width = Math.min(Math.max(344,box.width),window.innerWidth-20);
      const above = box.top>window.innerHeight-box.bottom;
      el.style.width = width+"px";
      el.style.left = Math.max(10,Math.min(box.left,window.innerWidth-width-10))+"px";
      el.style.top = above ? "auto" : (box.bottom+6)+"px";
      el.style.bottom = above ? (window.innerHeight-box.top+6)+"px" : "auto";
      el.style.maxHeight = Math.min(570,Math.max(160,(above ? box.top : window.innerHeight-box.bottom)-16))+"px";
    }
    useEffect(()=>{
      const el = panel.current;
      function update() { if (el.matches(":popover-open")) position(); }
      window.addEventListener("resize",update);
      window.visualViewport?.addEventListener("resize",update);
      return ()=>{window.removeEventListener("resize",update);window.visualViewport?.removeEventListener("resize",update);};
    },[]);
    function act(fn) {panel.current.hidePopover();fn();}
    const matches = c=>normalize(c.name).includes(normalize(search));
    const categories = choices.filter(matches);
    const resources = ["books","practice","reading","mastery"].map(id=>({id,name:types[id]})).filter(matches);
    const option = (c,kind) => {
      const selected = kind==="type" ? type===c.id : active===c.id && type==="all";
      return h("button",{key:c.id,type:"button","aria-pressed":selected,
        onClick:()=>act(()=>choose(kind==="type" ? "all" : c.id,kind==="type" ? c.id : "all"))},
        kind==="category" && h("i",{style:{background:c.color},"aria-hidden":true}),
        h("span",null,c.name),h("span",null,counts.get(c.id) || 0));
    };
    return h(React.Fragment,null,
      h("button",{type:"button",ref:trigger,popoverTarget:id,className:"dt-filter-trigger","aria-label":"筛选学习记录，"+label,
        onClick:()=>{setSearch("");position();}},h("span",null,label),h("span",{"aria-hidden":true,className:"dt-arrow"})),
      h("div",{id,ref:panel,popover:"auto",className:"dt-filter-menu",role:"group","aria-label":"学习记录筛选",
        onToggle:e=>{if (e.newState==="open" && innerWidth>=768) panel.current.querySelector("input").focus();}},
        h("div",{className:"dt-filter-search"},
          h("input",{type:"search","aria-label":"搜索分类",placeholder:"搜索分类或类型",value:search,onChange:e=>setSearch(e.target.value)}),
          button("关闭",()=>panel.current.hidePopover())),
        h("div",{className:"dt-filter-options"},
          !search && option({id:"all",name:"全部"},"all"),
          categories.length>0 && h("h3",null,"我的分类"),
          h("div",{className:"dt-filter-subjects"},categories.map(c=>option(c,"category"))),
          resources.length>0 && h("h3",null,"按类型查看"),
          h("div",{className:"dt-filter-kinds"},resources.map(c=>option(c,"type"))),
          !categories.length && !resources.length && h("p",null,"没有匹配的分类")),
        h("div",{className:"dt-filter-footer"},
          button("新建分类",()=>act(()=>open("create")),{disabled}),
          button("管理分类",()=>act(()=>open("manage")),{disabled}),
          button("批量移动",()=>act(()=>open("move")),{disabled}))));
  }

  function Editor({initial, config, rows, close, commit}) {
    const ref = useRef(null);
    const [mode,setMode] = useState(initial.mode);
    const [name,setName] = useState("");
    const [target,setTarget] = useState(initial.target || "");
    const [selected,setSelected] = useState(new Set(initial.keys || []));
    const [destination,setDestination] = useState(initial.destination || "");
    const [query,setQuery] = useState("");
    const [error,setError] = useState("");
    const [busy,setBusy] = useState(false);
    const categories = [...config.categories,empty];
    const current = categories.find(c=>c.id===target);
    const filtered = rows.filter(row=>normalize(row.title).includes(normalize(query)));
    useEffect(()=>{
      const dialog = ref.current;
      dialog.showModal();
      return ()=>dialog.close();
    },[]);
    function edit(next,category) {
      setTarget(category?.id || "");
      setName(category?.name || "");
      setMode(next); setError("");
    }
    function toggle(keys, checked) {
      const next = new Set(selected);
      for (const key of keys) checked ? next.add(key) : next.delete(key);
      setSelected(next);
    }
    async function submit(event) {
      event.preventDefault();
      if (busy) return;
      let list = config.categories;
      const assignments = {...config.assignments};
      if (mode==="move") {
        if (!destination || !selected.size) return setError("请选择记录和目标分类");
        for (const key of selected) assignments[key] = destination;
      } else if (mode==="remove") {
        list = list.filter(c=>c.id!==target);
        for (const key of Object.keys(assignments)) if (assignments[key]===target) assignments[key] = empty.id;
      } else {
        const value = name.trim();
        if (!value) return setError("请输入分类名称");
        if (normalize(value)==="全部" || categories.some(c=>c.id!==target && normalize(c.name)===normalize(value))) {
          return setError("此分类名称已使用");
        }
        if (mode==="rename") list = list.map(c=>c.id===target ? {...c,name:value} : c);
        else {
          const id = "custom-"+Array.from(crypto.getRandomValues(new Uint32Array(3)), n=>n.toString(36)).join("-");
          list = [...list,{id,name:value}];
          for (const key of selected) assignments[key] = id;
        }
      }
      setBusy(true);
      try {
        await commit({...config,categories:list,assignments});
        close();
      } catch (e) {
        setError(e.message); setBusy(false);
      }
    }
    const title = {manage:"管理分类", create:"新建分类", rename:"重命名分类", remove:"移除分类", move:"移动学习记录"}[mode];
    const allChecked = filtered.length>0 && filtered.every(r=>selected.has(r.key));
    return h("dialog", {ref,className:"dt-catalog-editor","aria-label":title,
      onCancel:e=>{e.preventDefault(); if (!busy) close();}},
      h("div",{className:"dt-catalog-bar"},h("h2",null,title),button("关闭",close,{disabled:busy})),
      mode==="manage" ? h(React.Fragment,null,
        h("div",{className:"dt-catalog-bar"},button("新建分类",()=>edit("create"),{className:"dt-solid"}),button("批量移动",()=>edit("move"))),
        config.categories.map(c=>h("div",{key:c.id,className:"dt-catalog-line"}, h("strong",null,c.name),
          button("重命名",()=>edit("rename",c),{"aria-label":"重命名“"+c.name+"”"}),
          button("移除",()=>edit("remove",c),{"aria-label":"移除“"+c.name+"”"})))) :
      h("form",{onSubmit:submit},
        mode==="remove" ? h("p",null,"移除“"+current.name+"”后，里面的记录会回到未分类，学习进度保留。") :
        mode==="move" ? h(React.Fragment,null,
          h("div",{className:"dt-catalog-bar"},select("目标分类",destination,[{id:"",name:"选择目标分类"},...categories],setDestination),
            button("新建分类",()=>edit("create"))),
          h("input",{type:"search",value:query,"aria-label":"筛选待移动记录",placeholder:"按标题筛选记录",onChange:e=>setQuery(e.target.value)}),
          h("div",{className:"dt-catalog-bar"},h("span",null,"已选 "+selected.size+" 条"),
            button(allChecked?"取消全选":"全选当前结果",()=>toggle(filtered.map(r=>r.key),!allChecked),{disabled:!filtered.length})),
          h("div",{className:"dt-catalog-pick"},!filtered.length && h("p",null,"没有匹配的记录"),
            filtered.map(row=>h("label",{key:row.key},h("input",{type:"checkbox",checked:selected.has(row.key),onChange:e=>toggle([row.key],e.target.checked)}),row.title)))) :
        h(React.Fragment,null,h("input",{type:"text",autoFocus:true,required:true,maxLength:32,placeholder:"输入分类名称","aria-label":"分类名称",value:name,onChange:e=>setName(e.target.value)}),
          mode==="create" && selected.size>0 && h("p",null,"同时移入已选的 "+selected.size+" 条记录")),
        error && h("p",{role:"alert"},error),
        h("div",{className:"dt-catalog-bar"},button("返回",()=>edit(mode==="create" && selected.size ? "move" : "manage"),{disabled:busy}),
          h("button",{className:"dt-solid",type:"submit",disabled:busy},busy?"正在保存…":mode==="move"?"确认移动":mode==="remove"?"确认移除":"保存"))));
  }

  function RecordRow({row,move,iconFor}) {
    const {entry,reading,kind,title} = row;
    const icon = iconFor(kind)?.icon;
    const pages = reading?.total_pages ? "已读 "+reading.visited_pages+" / "+reading.total_pages+" 页" : "";
    const date = new Date(entry.updatedAt*1000);
    const status = pages || (row.files!=null ? row.files+" 份资料" : entry.count ? entry.count+" 题" : entry.progress != null ? Math.round(entry.progress*100)+"%" : "");
    return h("div",{className:"dt-shelf-item"},
      h("a", {href:entry.href}, icon && h(icon,{size:20,"aria-hidden":true}),
        h("span",{className:"dt-shelf-name"},title),
        h("span",{className:"dt-shelf-info"},types[kind],status && " · "+status),
        Number.isFinite(date.getTime()) && h("time",{title:date.toLocaleString("zh-CN"),dateTime:date.toISOString()},date.toLocaleDateString("zh-CN",{month:"numeric",day:"numeric"}))),
      move);
  }

  return function Records({side=false, rows, sources, renderRow, header, iconFor, libraries, translate}) {
    const path = api.y0(endpoint);
    const [config,setConfig] = useState(null);
    const [fault,setFault] = useState(false);
    const [filter,setFilter] = useState("all");
    const [type,setType] = useState("all");
    const [query,setQuery] = useState("");
    const [sort,setSort] = useState("updatedAt");
    const [groupBy,setGroupBy] = useState("category");
    const [collapsed,setCollapsed] = useState([]);
    const [editor,setEditor] = useState(null);
    const [attempt,retry] = useState(0);
    useEffect(()=>{
      const ctrl = new AbortController();
      function apply(value) {
        if (ctrl.signal.aborted) return;
        setFault(false);
        setConfig(old=>old && old.revision>value.revision ? old : value);
      }
      async function refresh() {
        try {
          const res = await api.nr(path,{cache:"no-store",signal:ctrl.signal});
          if (!res.ok) throw new Error();
          apply(await res.json());
        } catch { if (!ctrl.signal.aborted) setFault(true); }
      }
      const update = event=>{if (event.detail.path===path) apply(event.detail.data);};
      refresh();
      window.addEventListener(changed,update);
      window.addEventListener("focus",refresh);
      return ()=>{ctrl.abort(); window.removeEventListener(changed,update); window.removeEventListener("focus",refresh);};
    },[path,attempt]);
    async function commit(value) {
      const res = await api.nr(path,{method:"PUT",headers:{"Content-Type":"application/json"},body:JSON.stringify(value)});
      if (res.status===409) {
        retry(n=>n+1);
        throw new Error("其他窗口已更新分类。请关闭后重新编辑。");
      }
      if (!res.ok) throw new Error("保存失败，请检查分类名称后重试。");
      const data = await res.json();
      window.dispatchEvent(new CustomEvent(changed,{detail:{path,data}}));
      setFilter("all"); setType("all"); setCollapsed([]);
    }
    const saved = config?.revision ? config : initial;
    const categories = [...saved.categories,empty];
    const list = describe(rows,sources,side,saved);
    const active = categories.some(c=>c.id===filter) ? filter : "all";
    const groups = groupBy==="category" ? categories : groupBy==="type" ?
      Object.entries(types).map(([id,name])=>({id,name})) :
      [{id:"today",name:"今天"},{id:"week",name:"近七天"},{id:"earlier",name:"更早"}];
    const byGroup = new Map(groups.map(c=>[c.id,[]]));
    const counts = new Map([["all",list.length]]);
    const midnight = new Date().setHours(0,0,0,0);
    const week = new Date(midnight);
    week.setDate(week.getDate()-6);
    const words = normalize(query).split(/\s+/);
    for (const row of list) {
      const kind = row.kind==="watching" ? "reading" : row.kind;
      counts.set(kind,(counts.get(kind)||0)+1);
      counts.set(row.category,(counts.get(row.category)||0)+1);
      if (active!=="all" && active!==row.category) continue;
      if (type!=="all" && kind!==type) continue;
      const text = normalize([row.title,types[row.kind],...(row.entry.children||[]).map(item=>item.title)].join(" "));
      if (!words.every(word=>text.includes(word))) continue;
      const time = (row.entry.time ?? row.entry.updatedAt)*1000;
      const period = time>=midnight ? "today" : time>=week ? "week" : "earlier";
      const group = groupBy==="category" ? row.category : groupBy==="type" ? row.kind : period;
      byGroup.get(group).push(row);
    }
    const visible = groups.filter(c=>byGroup.get(c.id).length || groupBy==="category" && active===c.id);
    const grouping = select(side?"侧栏分组":"记录分组",groupBy,[{id:"category",name:"按分类"},{id:"type",name:"按类型"},{id:"time",name:"按时间"}],v=>{setGroupBy(v);setCollapsed([]);});
    const total = visible.reduce((sum,c)=>sum+byGroup.get(c.id).length,0);
    const allOpen = visible.every(c=>!collapsed.includes(c.id));
    const disabled = !config || fault;
    function open(mode,options={}) {setEditor({initial:{mode,...options},config:saved});}
    const choices = categories.map((c,i)=>({...c,color:c.id==="-"?"#8995a5":colors[i%colors.length]}));
    const library = libraries?.find(item=>item.kind===type);
    function renderGroup(c) {
      const items = byGroup.get(c.id);
      const expanded = !collapsed.includes(c.id);
      const index = groups.indexOf(c);
      if (!side && sort!=="updatedAt") items.sort((a,b)=>sort==="title" ? a.title.localeCompare(b.title,"zh-CN",{numeric:true}) : b.entry.createdAt-a.entry.createdAt);
      return h("section",{className:"dt-shelf-group",key:c.id,style:{"--shelf-color":c.id==="-"?"#8995a5":colors[index%colors.length]}},
        h("h3",null,button([h("span",{key:"n"},c.name),h("span",{key:"t"},items.length)],
          ()=>setCollapsed(expanded ? [...collapsed,c.id] : collapsed.filter(id=>id!==c.id)),{"aria-expanded":expanded})),
        expanded && !items.length && h("p",null,"此分类暂无匹配记录"),
        expanded && items.map(row=>{
          const move = button(side?"⋯":"移动",()=>open("move",{keys:[row.key],destination:row.category}),
            {className:"dt-shelf-move",title:"移动到分类","aria-label":"移动“"+row.title+"”到分类",disabled});
          if (!side) return h(RecordRow,{key:row.key,row,move,iconFor});
          return h("div",{key:row.key,className:"dt-shelf-side-row"},renderRow(row.entry),move);
        }));
    }
    return h(React.Fragment,null,h("style",null,css),header?.(total),
      h("div",{className:side?"dt-shelf dt-shelf-side":"dt-shelf dt-shelf-main"},
        h("div",{className:"dt-shelf-tools"},
          h(CategoryMenu,{choices,active,type,open,disabled,counts,choose:(id,kind)=>{setFilter(id);setType(kind);setCollapsed([]);}}),
          !side && grouping,
          !side && select("记录排序",sort,[{id:"updatedAt",name:"最近学习"},{id:"createdAt",name:"最近创建"},{id:"title",name:"按标题"}],setSort),
          !side && h("input",{type:"search",value:query,"aria-label":"搜索学习记录",placeholder:"搜索标题或题目",onChange:e=>{setQuery(e.target.value);setCollapsed([]);}})),
        h("div",{className:"dt-shelf-actions"},
          !side && h("strong",null,"学习记录 · "+total),
          library && h("a",{href:api.y0(library.href)},"打开"+translate(library.title)),
          side && grouping,
          !side && button("新建分类",()=>open("create"),{disabled}),
          !side && button("管理分类",()=>open("manage"),{disabled}),
          !side && button("批量移动",()=>open("move"),{disabled:disabled || !list.length}),
          button(allOpen?"全部收起":"全部展开",()=>setCollapsed(allOpen ? visible.map(c=>c.id) : []),{disabled:!visible.length})),
        fault && button("分类未能加载，点击重试",()=>retry(n=>n+1),{role:"alert"}),
        h("div",{className:side?"dt-learning-record-list":"dt-shelf-list",role:"region","aria-label":"学习记录",tabIndex:0},
          visible.map(renderGroup),!visible.length && h("p",null,"没有匹配的学习记录")),
        editor && h(Editor,{...editor,rows:list,close:()=>setEditor(null),commit})));
  };
});
export default factory;
