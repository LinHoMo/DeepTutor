/* eslint-disable react-hooks/immutability, react-hooks/preserve-manual-memoization, react-hooks/refs -- Prebuilt classic React factory modules executed once at module scope; React Compiler does not transform them. */
const factory = (function (React, api, icons, MathPanel, EnglishPanel, styles) {
  const h = React.createElement;
  const {useEffect, useState} = React;
  const practice = "/api/question-notebook/practice/math-one";
  const zone = new URLSearchParams({timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC"});
  const tabs = [["today", "今日学习"], ["math", "数学一"], ["english", "英语一"], ["records", "学习记录"]];

  async function request(path, options = {}) {
    const response = await api.nr(api.y0(path), {cache: "no-store", ...options});
    if (!response.ok) {
      const error = new Error("读取失败");
      error.status = response.status;
      throw error;
    }
    return response.json();
  }

  function icon(name, size = 20) {
    return h(icons[name], {size, strokeWidth: 1.8, "aria-hidden": true});
  }

  function useResource(path, enabled = true) {
    const [data, setData] = useState(null);
    const [error, setError] = useState(null);
    const [revision, update] = useState(0);
    const refresh = React.useCallback(() => update(v => v + 1), []);
    useEffect(() => {
      if (!enabled) return;
      const controller = new AbortController();
      setError(null);
      request(path, {signal: controller.signal}).then(result => {
        if (!controller.signal.aborted) setData(result);
      }).catch(err => {
        if (!controller.signal.aborted) setError(err);
      });
      return () => controller.abort();
    }, [path, revision, enabled]);
    return {data, setData, error, refresh};
  }

  function status(resource, message) {
    if (!resource.error) return h("p", {role:"status", className:"prep-empty"}, "正在加载…");
    return h("div", {className:"prep-row prep-empty", role:"alert"}, message,
      h("button", {type:"button", className:"prep-link", onClick: resource.refresh}, "重试"));
  }

  function taskLink(kind, title, href, count) {
    return h("a", {className:"prep-stat", href:api.y0(href)}, icon(kind, 19), title,
      h("strong", null, count ?? "—"), icon("right", 16));
  }

  function Today({summary, math, course, select, last}) {
    const today = new Date();
    const data = summary.data;
    const all = math.data?.topics.flatMap(t => t.items) || [];
    const done = all.filter(q => q.version > 0).length;
    const weak = math.data?.topics.filter(t => t.items.some(q => q.correct === false)) || [];
    const lessons = course.data?.lessons;
    const resume = lessons?.find(l => l.id === last);
    return h(React.Fragment, null,
      h("div", {className:"prep-heading"}, h("h2", null, today.toLocaleDateString("zh-CN", {month:"long", day:"numeric", weekday:"long"})),
        h("a", {href:api.y0("/calendar"), className:"prep-link"}, icon("calendar", 17), "学习日历")),
      !data || summary.error ? status(summary,"今日学习数据暂时不可用") : h(React.Fragment, null,
        h("div", {className:"prep-stats"},
          taskLink("tasks", "今日待办", "/kanban", data.unavailable.includes("tasks") ? null : data.tasks.length),
          taskLink("review", "待复习", "/learning/practice", data.due),
          taskLink("notes", "错题库", "/space/questions?view=mistakes", data.mistakes)),
        data.tasks.length > 0 && h("div", {className:"prep-tasks"}, data.tasks.map(t => h("a", {key:t.id, href:t.href}, icon("tasks",16),t.title))),
        data.unavailable.length > 0 && h("button", {type:"button",className:"prep-link",onClick:summary.refresh}, "部分记录未能加载，点此重试")),
      h("div", {className:"prep-pair"},
        h("button", {type:"button",className:"prep-track prep-blue",onClick:()=>select("math")},
          h("strong", null, "数学一专项"),
          h("span", null, all.length ? "已练 " + done + " / " + all.length + " 题" : "高数、线代与概率统计"),
          h("span", {className:"prep-launch"}, done ? "继续练习" : "开始练习",icon("right",18)),
          h("span", {className:"prep-art"}, icon("study",84))),
        h("button", {type:"button",className:"prep-track prep-amber",onClick:()=>select("english")},
          h("strong", null, "英语一课程"),
          h("span", null, lessons?.length ? new Set(lessons.map(l=>l.stage)).size+" 个阶段 · "+lessons.length+" 节课" : "刘晓燕考研英语"),
          h("span", {className:"prep-launch"}, resume ? "继续上课" : "查看课程",icon("right",18)),
          h("span", {className:"prep-art"}, icon("listen",78)))),
      weak.length > 0 && h("section", {className:"prep-weak"}, h("h3", null, "需要巩固的考点"),
        h("div", {className:"prep-row"},weak.map(t => h("button", {className:"prep-chip",type:"button",key:t.keyword,onClick:()=>select("math",t.keyword)},t.title)))),
      h("div", {className:"prep-heading"}, h("h2", null,"继续阅读"), h("a", {className:"prep-link",href:api.y0("/learning/books")}, "全部书籍",icon("right",16))),
      data?.books.map(book => h("a", {key:book.id,className:"prep-book",href:api.y0("/learning/books/"+encodeURIComponent(book.id)+"/pages/"+encodeURIComponent(book.page_id))},
        icon("book"),h("span",null,book.title), h("span",{className:"prep-pages"},"已读 "+book.visited+" / "+book.total+" 页"), icon("right",17))),
      data && !data.books.length && !data.unavailable.includes("books") && h("a",{href:api.y0("/learning/books"),className:"prep-link"},"去书架选一本书",icon("right",16)));
  }

  function Dashboard({children}) {
    const [tab,setTab] = useState(() => {
      const key = new URLSearchParams(typeof window === "undefined" ? "" : location.search).get("study");
      return tabs.some(([id])=>id===key) ? key : "today";
    });
    const [focus,setFocus] = useState("");
    const overview = useResource("/api/dashboard/study-overview?"+zone, tab==="today");
    const math = useResource(practice, tab==="math" || tab==="today");
    const course = useResource("/api/dashboard/english-courses", tab==="english" || tab==="today");
    const progress = useResource("/api/dashboard/english-progress", Boolean(course.data?.lessons.length));
    const saves = React.useRef(Promise.resolve());
    const select = (next, keyword = "") => {
      setFocus(keyword);
      if (next==="today" && tab!=="today") overview.setData(null);
      setTab(next);
      const url = new URL(location.href);
      url.searchParams.set("study",next);
      history.replaceState(null,"",url);
    };
    useEffect(() => {
      if (tab!=="today") return;
      function update() {overview.refresh(); math.refresh(); progress.refresh();}
      const timer = setInterval(() => {if (!document.hidden) overview.refresh();}, 60000);
      window.addEventListener("focus",update);
      return () => {clearInterval(timer);window.removeEventListener("focus",update);};
    },[tab,overview.refresh,math.refresh,progress.refresh]);
    const shared = {request, api, icon, status};
    return h("div", {className:"dt-prep"},
      h("style",null,styles),
      h("nav",{className:"prep-nav","aria-label":"学习首页"},tabs.map(([id,title])=>h("button",{type:"button",key:id,
        "aria-pressed":tab===id,onClick:()=>select(id)},title))),
      tab==="today" && h(Today,{summary:overview,math,course,select,last:progress.data?.last}),
      tab==="math" && (math.error || !math.data ? status(math,"数学一题目暂不可用") :
        h(MathPanel,{...shared,practice,resource:math,focus})),
      tab==="english" && (course.error || !course.data ? status(course,"请在本机通用工作区打开课程") :
        h(EnglishPanel,{...shared,lessons:course.data.lessons,progress,saves})),
      tab==="records" && children);
  }
  return Dashboard;
});
export default factory;
