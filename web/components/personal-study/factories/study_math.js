const factory = (function (React) {
  const h = React.createElement;
  const {useState, useEffect} = React;

  function Source({topic, request, api, icon}) {
    const [pages, setPages] = useState(null);
    useEffect(() => {
      const ctrl = new AbortController();
      const params = new URLSearchParams({q:topic.keyword, limit:50});
      request("/api/books", {signal:ctrl.signal}).then(async ({books}) => {
        const candidates = books.filter(b=>b.source==="own" && b.title===topic.book_title && b.knowledge_bases?.includes("kaoyan-math"));
        if (candidates.length!==1 || ctrl.signal.aborted) return;
        const id = candidates[0].id;
        params.set("book_id",id);
        const data = await request("/api/books/page-search?" + params, {signal:ctrl.signal});
        if (ctrl.signal.aborted) return;
        const hits = data.books.find(b => b.id === id)?.hits || [];
        const target = hits.find(hit => hit.page === topic.page);
        const ordered = target ? [target, ...hits.filter(hit => hit !== target)] : hits;
        setPages(ordered.map(hit=>({...hit,bookId:id})));
      }).catch(() => { if (!ctrl.signal.aborted) setPages([]); });
      return () => ctrl.abort();
    }, [topic.book_title,topic.keyword,topic.page]);
    if (!pages?.length) return h("a",{className:"prep-link",href:api.y0("/knowledge-bases"),target:"_blank",rel:"noopener"},icon("book",17),"查原书");
    return h("div",{className:"prep-row prep-source"},icon("book",17), "真题真刷 · "+topic.keyword,
      pages.slice(0,3).map(hit => h("a", {key:hit.page, className:"prep-link", target:"_blank", rel:"noopener",
        title:hit.snippet, href:api.y0("/learning/books/"+hit.bookId+"/pages/pg_"+String(hit.page).padStart(4,"0"))},
        "第 "+hit.page+" 页")));
  }

  function Drill({topic, item, index, request, practice, resource, next, api}) {
    const [choice, setChoice] = useState("");
    const [grade, setGrade] = useState(null);
    const [pending, setPending] = useState(false);
    const [error, setError] = useState("");
    const receipt = React.useRef(null);
    async function submit() {
      if (!choice || pending || grade) return;
      setPending(true); setError("");
      if (receipt.current?.answer !== choice) {
        const bytes = crypto.getRandomValues(new Uint8Array(16));
        const id = Array.from(bytes, byte => byte.toString(16).padStart(2,"0")).join("");
        receipt.current = {request_id:id, answer:choice, version:item.version};
      }
      try {
        const result = await request(practice+"/"+encodeURIComponent(item.id), {
          method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(receipt.current)
        });
        setGrade(result);
        resource.setData(data => ({topics:data.topics.map(t => t.keyword !== topic.keyword ? t : {
          ...t, items:t.items.map(q => q.id !== item.id ? q : {...q,version:result.version,correct:result.correct,due_at:result.due_at})
        })}));
      } catch (err) {
        if (err.status === 409) {
          receipt.current = null; resource.refresh();
          setError("这道题已在其他窗口更新，请核对进度后再提交。");
        } else setError("提交失败，请重试。");
      } finally {setPending(false);}
    }
    return h("section", {className:"prep-exercise"},
      h("div", {className:"prep-heading"},h("h2", null, topic.title),
        h("span",null,"原创单选 · "+(index+1)+" / "+topic.items.length)),
      h("p", {className:"prep-question"},item.question),
      h("div", {role:"group","aria-label":"选择答案",className:"prep-answers"}, item.options.map((text,i) => {
        const letter = "ABCD"[i];
        const verdict = grade && (grade.answer === letter ? "right" : choice === letter ? "wrong" : "");
        return h("button",{key:letter,type:"button",className:"prep-option "+(verdict || ""),
          disabled:pending || Boolean(grade),"aria-pressed":choice===letter,onClick:()=>setChoice(letter)},
          h("strong",null,letter),text);
      })),
      error && h("p",{role:"alert"},error),
      grade && h("div", {className:"prep-feedback", role:"status"},
        h("strong", null,grade.correct ? "回答正确" : "正确答案为 "+grade.answer+"，已收录到错题库"),
        h("p", null,grade.explanation),
        h("a",{className:"prep-link",href:api.y0("/learning/practice")},"下次复习 "+new Date(grade.due_at*1000).toLocaleString("zh-CN",{month:"long",day:"numeric",hour:"2-digit",minute:"2-digit"}))),
      h("div", {className:"prep-heading"},
        h("div",{className:"prep-row"},topic.items.map((q,i)=>h("button",{type:"button",key:q.id,className:"prep-chip",disabled:pending,
          "aria-pressed":index===i,onClick:()=>next(i)},"第 "+(i+1)+" 题", q.version ? q.correct ? " · 对" : " · 错" : ""))),
        grade ? h("button",{type:"button",className:"prep-main",onClick:()=>next(index+1)},index+1===topic.items.length?"下一考点":"下一题") :
          h("button",{type:"button",className:"prep-main",disabled:!choice || pending,onClick:submit},pending?"提交中…":"提交答案")));
  }

  return function MathPanel(props) {
    const {resource,focus} = props;
    const topics = resource.data.topics;
    const initial = topics.find(t=>t.keyword===focus) || topics.find(t=>t.items.some(q=>!q.version)) || topics[0];
    const [keyword,setKeyword] = useState(initial.keyword);
    const [index,setIndex] = useState(firstItem(initial));
    const topic = topics.find(t=>t.keyword===keyword) || topics[0];
    function firstItem(t) {
      const priority = t.items.findIndex(q=>q.correct===false);
      return priority >= 0 ? priority : Math.max(0,t.items.findIndex(q=>!q.version));
    }
    function open(t) {setKeyword(t.keyword); setIndex(firstItem(t));}
    function next(i) {
      if (i<topic.items.length) setIndex(i);
      else open(topics[(topics.indexOf(topic)+1)%topics.length]);
    }
    const subjects = [...new Set(topics.map(t=>t.subject))];
    return h("div", {className:"prep-practice"},
      h("div", {className:"prep-row",role:"group","aria-label":"数学一科目"}, subjects.map(subject=>
        h("button", {type:"button",key:subject,className:"prep-chip","aria-pressed":subject===topic.subject,
          onClick:()=>open(topics.find(t=>t.subject===subject))},subject))),
      h("div",{className:"prep-split"},
        h("div",{className:"prep-list",role:"group","aria-label":"专项考点"},
          topics.filter(t=>t.subject===topic.subject).map(t=>h("button", {type:"button",key:t.keyword,
            "aria-pressed":topic===t,onClick:()=>open(t)},h("span",null,t.title),
            h("span",null,t.items.some(q=>q.correct===false)?"需巩固":t.items.filter(q=>q.correct).length+" / "+t.items.length+" 正确")))),
        h("div", {className:"prep-paper"}, h(Drill, {...props,key:topic.items[index].id,topic,item:topic.items[index],index,next}),
          h(Source,{...props,key:topic.keyword,topic}))));
  };
});
export default factory;
