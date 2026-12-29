const factory = (function (React, api) {
  const h = React.createElement;
  const defaults = [
    {id:"kaoyan-math", name:"考研数学一"},
    {id:"kaoyan-english", name:"考研英语一"},
    {id:"mechanical-design", name:"机械设计"},
    {id:"math-competition", name:"大学生数学竞赛"}
  ];
  const empty = {id:"-", name:"未分类"};
  const initial = {revision:0,categories:defaults,assignments:{}};
  function categoryOf(config, key, book, collection) {
    const ids = new Set(config.categories.map(c=>c.id));
    let id = config.assignments[key];
    if (id===undefined && book) id = book.knowledge_bases?.find(kb=>ids.has(kb));
    if (id===undefined && collection) id = defaults.find(c=>collection.title.startsWith(c.name+" · "))?.id;
    if (id===undefined && key.includes(":origin:external_import:math-one-drills:")) id = "kaoyan-math";
    return ids.has(id) ? id : empty.id;
  }
  function useSubjects(items,mode,enabled) {
    const [state,update] = React.useState(null);
    const [filter,choose] = React.useState("all");
    const workspace = api.y0("/api/dashboard/study-categories");
    React.useEffect(()=>{
      if (!enabled) return;
      const ctrl = new AbortController();
      async function load() {
        async function get(url) {
          const result = await api.nr(url,{signal:ctrl.signal,cache:"no-store"});
          if (!result.ok) throw new Error();
          return result.json();
        }
        try {
          const [saved,data] = await Promise.all([get(workspace),mode==="materials" ? get(api.y0("/api/books")) : null]);
          const books = new Map();
          for (const b of data?.books || []) if (b.source==="own" && b.metadata?.material_id) books.set(b.metadata.material_id,b);
          if (!ctrl.signal.aborted) update({workspace,config:saved.revision?saved:initial,books});
        } catch { if (!ctrl.signal.aborted) update(null); }
      }
      load();
      window.addEventListener("focus",load);
      window.addEventListener("deeptutor:study-categories-changed",load);
      return ()=>{ctrl.abort();window.removeEventListener("focus",load);window.removeEventListener("deeptutor:study-categories-changed",load);};
    },[workspace,enabled]);
    if (!enabled || state?.workspace!==workspace) return {items,bar:null};
    const {config,books} = state;
    const grouped = new Map();
    for (const item of items) {
      const scope = item.content_workspace_id || "";
      const book = mode==="books" ? item : books.get(item.material_id);
      const key = book ? "book:"+scope+":"+book.id : mode==="reading" ? "reading:"+scope+":"+item.workspace_id : "material:"+scope+":"+item.material_id;
      const id = categoryOf(config,key,book,mode==="reading" ? item : null);
      if (!grouped.has(id)) grouped.set(id,[]);
      grouped.get(id).push(item);
    }
    const options = [{id:"all",name:"全部"},...[...config.categories,empty].filter(c=>grouped.has(c.id))];
    const active = grouped.has(filter) ? filter : "all";
    const bar = h("div",{role:"group","aria-label":"学科分类",className:"dt-subjects"},
      h("style",null,
        '.dt-subjects{display:flex;gap:8px;flex-wrap:wrap;margin:14px 0 20px;color:var(--foreground)}'+
        '.dt-subjects button{display:flex;align-items:center;gap:10px;padding:8px 14px;border-radius:10px;border:1px solid var(--border);font-size:15px;cursor:pointer;background:var(--card);overflow-wrap:anywhere}'+
        '.dt-subjects button:hover{border-color:var(--foreground)}.dt-subjects button[aria-pressed=true]{color:var(--background);background:var(--foreground)}'+
        '.dt-subjects + div input,.dt-subjects ~ div button,.dt-subjects ~ div span,.dt-subjects ~ ul :is(a,span,button){font-size:max(14px,1em)}'+
        '.dt-subjects ~ ul li > a > span{color:var(--foreground);white-space:normal;overflow-wrap:anywhere}'+
        '.dt-subjects ~ ul:has(li.group){grid-template-columns:repeat(auto-fill,minmax(min(100%,190px),1fr));gap:12px}'+
        '.dt-subjects ~ ul li.group>a{border:1px solid var(--border);border-radius:var(--dt-curve,14px)}'+
        '@media(max-width:540px){.dt-subjects ~ ul:has(li.group){grid-template-columns:1fr 1fr;gap:8px}}'),
      options.map(c=>h("button",{type:"button",key:c.id,"aria-pressed":c.id===active,onClick:()=>choose(c.id)},
        c.name,h("strong",null,grouped.get(c.id)?.length ?? items.length))));
    return {bar,items:grouped.get(active) || items};
  }
  return {initial,empty,categoryOf,useSubjects};
});
export default factory;
