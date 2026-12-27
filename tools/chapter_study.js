// Offline Web 1.7.7 build of web/components/reading/workspace/ChapterStudy.tsx (esbuild, React classic).
(function (React, {nr: apiFetch, y0: apiUrl}) {
function position(unit, start, end = start) {
  const suffix = { page: "页", chapter: "章", slide: "张" }[unit] || "段";
  return "第 " + (start === end ? start : start + "–" + end) + " " + suffix;
}
function coverage(unit, study) {
  const covered = /* @__PURE__ */ new Set([...study.sampled, ...study.gaps]);
  const skipped = [];
  for (let n = study.start; n <= study.end; n++) {
    if (!covered.has(n)) skipped.push(n);
  }
  const groups = [
    ["取材", study.sampled],
    ["其中仅取片段", study.partial],
    ["缺少可读正文", study.gaps],
    ["未取样", skipped]
  ];
  return groups.filter(([, pages]) => pages.length).map(([label, pages]) => {
    const ranges = [];
    for (let i = 0; i < pages.length; i++) {
      const start = pages[i];
      while (pages[i + 1] === pages[i] + 1) i++;
      ranges.push(position(unit, start, pages[i]));
    }
    return label + "　" + ranges.join("、");
  });
}
function downloadChapter(materialId, scope, study) {
  const literal = (text) => text.replace(/[\\`*_{}[\]<>#|~!]/g, "\\$&");
  const quote = (text) => literal(text).replace(/^/gm, "> ");
  const lines = [
    "# " + literal(scope.title.replace(/\s+/g, " ")),
    "资料 " + literal(materialId) + " · " + position(scope.unit, scope.start, scope.end),
    ...coverage(scope.unit, study)
  ];
  for (const row of study.sections) {
    lines.push(
      "## " + row.label,
      "资料原文 · " + position(scope.unit, row.locator),
      quote(row.quote),
      "**" + row.kind + "**　" + literal(row.explanation)
    );
  }
  for (const [title, rows] of [["本章符号", scope.definitions], ["本章考点", scope.signals]]) {
    if (!rows.length) continue;
    lines.push("## " + title);
    for (const row of rows) {
      const source = row.source === "annotation" ? "个人批注" : "资料原文";
      lines.push(literal(row.label) + " · " + source + " · " + position(scope.unit, row.locator));
      if (row.note) lines.push(quote(row.note));
      if (row.quote) {
        if (row.source === "annotation") lines.push("对应资料原文");
        lines.push(quote(row.quote));
      }
    }
  }
  if (scope.truncated) lines.push("符号与考点仅列出部分匹配结果。");
  const url = URL.createObjectURL(new Blob([lines.join("\n\n") + "\n"], { type: "text/markdown;charset=utf-8" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = scope.title.replace(/[\\/:*?"<>|\x00-\x1f]/g, "_").slice(0, 80) + "-章节精读.md";
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1e3);
}
function failure(error) {
  return error instanceof Error && error.message ? error.message : "请求失败，请重试。";
}
const styles = `
.dt-study-open,.dt-study button,.dt-study select,.dt-study input {
  box-sizing:border-box; font:inherit; font-size:14px; line-height:1.4; letter-spacing:normal;
  border:1px solid var(--border); border-radius:9px; color:var(--foreground);
  background:var(--background); min-height:36px; padding:7px 12px;
}
.dt-study-open,.dt-study button,.dt-study select {cursor:pointer}
.dt-study-open,.dt-study button {white-space:nowrap; font-weight:550; flex:none}
.dt-study-open {display:inline-flex; align-items:center; gap:6px; min-height:32px; padding:5px 9px}
.dt-study-open:hover,.dt-study button:hover:not(:disabled) {background:var(--muted)}
.dt-study button:disabled {cursor:wait; opacity:.7}
.dt-study :focus-visible,.dt-study-open:focus-visible {outline:2px solid var(--primary); outline-offset:2px}
.dt-study:not([open]) {display:none}
.dt-study[open] {
  position:fixed; inset:0; margin:auto; padding:0; display:flex; flex-direction:column;
  width:min(680px,calc(100vw - 28px)); height:fit-content; max-height:88vh; max-height:88dvh;
  box-sizing:border-box; text-align:left; font-family:inherit;
  font-size:15px; font-weight:400; line-height:1.7; letter-spacing:normal; white-space:normal;
  background:var(--background); color:var(--foreground); border:1px solid var(--border);
  border-radius:18px; overflow:hidden; overflow-wrap:anywhere; box-shadow:0 18px 60px #0003;
}
.dt-study::backdrop {background:#14141473}
.dt-study .ds-row {display:flex; align-items:center; gap:10px}
.dt-study .ds-heading {padding:16px 22px 0; flex:none}
.dt-study .ds-wide {justify-content:space-between; flex-wrap:wrap}
.dt-study h2,.dt-study h3,.dt-study p,.dt-study blockquote {margin:0; padding:0; color:inherit}
.dt-study h2 {font-size:20px; line-height:1.45; font-weight:650}
.dt-study h3 {font-size:16px; line-height:1.5; font-weight:650}
.dt-study select,.dt-study input {flex:1; min-width:0; width:100%; text-overflow:ellipsis}
.dt-study .ds-plain {border:0; background:transparent; padding:5px 8px}
.dt-study .ds-close {font-size:24px; line-height:1; width:36px}
.dt-study .ds-select {margin-top:12px}
.dt-study .ds-tabs {display:flex; gap:24px; padding-top:10px; border-bottom:1px solid var(--border)}
.dt-study .ds-tabs button {border:0; border-bottom:3px solid transparent; border-radius:0; padding:10px 2px; font-size:15px; background:transparent}
.dt-study [role=tab][aria-selected=true] {border-bottom-color:var(--primary); color:var(--primary); font-weight:650}
.dt-study .ds-scroll {overflow:auto; overscroll-behavior:contain; padding:20px 22px 22px; min-height:0; user-select:text}
.dt-study .ds-stack {display:grid; grid-template-columns:minmax(0,1fr); gap:14px}
.dt-study .ds-action,.dt-study .ds-action:hover:not(:disabled) {color:var(--primary-foreground,var(--background)); background:var(--primary); border-color:var(--primary)}
.dt-study .ds-action:hover:not(:disabled) {filter:brightness(.92)}
.dt-study .ds-panel {padding:16px; border:1px solid var(--border); border-radius:13px; display:grid; gap:10px; grid-template-columns:minmax(0,1fr)}
.dt-study .ds-panel .ds-row {flex-wrap:wrap}
.dt-study .ds-quote {border-left:3px solid var(--primary); background:var(--muted); border-radius:0 8px 8px 0; padding:10px 14px; font-size:15px; font-style:normal}
.dt-study .ds-quote p {white-space:pre-wrap; max-height:14em; overflow:auto}
.dt-study .ds-copy {white-space:pre-line}
.dt-study .ds-ref {padding:2px 0; min-height:28px; border:none; background:transparent; text-decoration:underline; text-underline-offset:3px; color:var(--primary)}
.dt-study .ds-info {background:var(--muted); padding:12px 14px; border-radius:10px; font-size:14px}
.dt-study .ds-label {font-weight:650; font-size:14px}
.dt-study .ds-alert {border-left:3px solid var(--primary); padding-left:12px}
.dt-study .ds-prompt {display:grid; grid-template-columns:3em minmax(0,1fr); gap:8px}
@media (max-width:560px) {
  .dt-study-open .ds-long {display:none}
  .dt-study[open] {width:calc(100vw - 16px); max-width:none; max-height:94dvh; border-radius:14px}
  .dt-study .ds-heading {padding:12px 14px 0}
  .dt-study .ds-scroll {padding:14px}
  .dt-study .ds-panel {padding:12px}
  .dt-study input,.dt-study select {font-size:16px}
  .dt-study .ds-row {gap:7px}
}
`;
function BookStudy({ page, onNavigate }) {
  const meta = page.blocks.find((block) => block.metadata?.material_id)?.metadata;
  const materialId = meta?.material_id;
  const locator = meta?.locator;
  const pageId = (n) => "pg_" + String(n).padStart(4, "0");
  if (typeof materialId !== "string" || !materialId || typeof locator !== "number" || !Number.isInteger(locator) || locator < 1 || pageId(locator) !== page.id || !onNavigate) return null;
  return /* @__PURE__ */ React.createElement(
    ChapterStudy,
    {
      key: materialId,
      materialId,
      locator,
      navigate: (n) => onNavigate(pageId(n))
    }
  );
}
function ChapterStudy(props) {
  async function request({ locator, symbol, generate }) {
    const query = new URLSearchParams({ locator: String(locator) });
    if (symbol) query.set("symbol", symbol);
    const path = "/api/reading/materials/" + encodeURIComponent(props.materialId) + "/chapter-study?" + query;
    const response = await apiFetch(apiUrl(path), { method: generate ? "POST" : "GET", cache: "no-store" });
    if (!response.ok) {
      const problem = await response.json().catch(() => null);
      throw new Error(typeof problem?.detail === "string" ? problem.detail : "无法读取本章，请稍后重试。");
    }
    return response.json();
  }
  const [open, setOpen] = React.useState(false);
  const trigger = React.useRef(null);
  function dismiss() {
    setOpen(false);
    trigger.current?.focus();
  }
  return /* @__PURE__ */ React.createElement(React.Fragment, null, /* @__PURE__ */ React.createElement("style", null, styles), /* @__PURE__ */ React.createElement(
    "button",
    {
      ref: trigger,
      className: "dt-study-open",
      type: "button",
      "aria-label": "章节精读",
      "aria-haspopup": "dialog",
      "aria-expanded": open,
      onClick: (event) => {
        event.stopPropagation();
        setOpen(true);
      }
    },
    /* @__PURE__ */ React.createElement(
      "svg",
      {
        width: "17",
        height: "17",
        viewBox: "0 0 24 24",
        fill: "none",
        stroke: "currentColor",
        strokeWidth: "1.8",
        strokeLinecap: "round",
        strokeLinejoin: "round",
        "aria-hidden": "true"
      },
      /* @__PURE__ */ React.createElement("path", { d: "M12 6C9 4 5 4 2 5v14c3-1 7-1 10 1 3-2 7-2 10-1V5c-3-1-7-1-10 1Zm0 0v14" }),
      /* @__PURE__ */ React.createElement("path", { d: "M5.5 9h3M5.5 12h3m7-3h3m-3 3h3" })
    ),
    /* @__PURE__ */ React.createElement("span", null, /* @__PURE__ */ React.createElement("span", { className: "ds-long" }, "章节"), "精读")
  ), open && /* @__PURE__ */ React.createElement(StudyDialog, { key: props.materialId, ...props, request, dismiss }));
}
function StudyDialog({ materialId, locator, navigate, request, dismiss }) {
  const dialog = React.useRef(null);
  const scroll = React.useRef(null);
  const title = React.useId();
  const [tab, setTab] = React.useState(0);
  const [page, setPage] = React.useState(locator);
  const [scope, setScope] = React.useState(null);
  const [pending, setPending] = React.useState(true);
  const [error, setError] = React.useState("");
  const [attempt, setAttempt] = React.useState(0);
  const latestRequest = React.useRef(request);
  React.useEffect(() => {
    latestRequest.current = request;
  }, [request]);
  React.useEffect(() => {
    const node = dialog.current;
    node.showModal();
    return () => node.close();
  }, []);
  React.useEffect(() => {
    let cancelled = false;
    setPending(true);
    setError("");
    async function load() {
      try {
        const result = await latestRequest.current({ locator: page });
        if (!Array.isArray(result?.chapters) || !result.chapters.length || !Array.isArray(result.definitions) || !Array.isArray(result.signals) || !(result.start <= page && page <= result.end)) {
          throw new Error("章节范围无效，请重新加载。");
        }
        if (!cancelled) setScope(result);
      } catch (reason) {
        if (!cancelled) setError(failure(reason));
      } finally {
        if (!cancelled) setPending(false);
      }
    }
    void load();
    return () => {
      cancelled = true;
    };
  }, [page, attempt]);
  React.useEffect(() => {
    if (scroll.current) scroll.current.scrollTop = 0;
  }, [tab, page]);
  function close() {
    dialog.current?.close();
    dismiss();
  }
  function visit(target, quote) {
    close();
    navigate(target, quote);
  }
  return /* @__PURE__ */ React.createElement(
    "dialog",
    {
      ref: dialog,
      className: "dt-study",
      "aria-labelledby": title,
      onCancel: (event) => {
        event.preventDefault();
        close();
      },
      onClick: (event) => {
        event.stopPropagation();
        if (event.target !== dialog.current) return;
        const box = event.currentTarget.getBoundingClientRect();
        if (event.clientX < box.left || event.clientX > box.right || event.clientY < box.top || event.clientY > box.bottom) close();
      },
      onKeyDown: (event) => event.stopPropagation()
    },
    /* @__PURE__ */ React.createElement("div", { className: "ds-heading" }, /* @__PURE__ */ React.createElement("div", { className: "ds-row ds-wide" }, /* @__PURE__ */ React.createElement("h2", { id: title }, "章节精读"), /* @__PURE__ */ React.createElement("button", { className: "ds-plain ds-close", type: "button", "aria-label": "关闭精读", onClick: close }, "×")), scope && /* @__PURE__ */ React.createElement("div", { className: "ds-row ds-select" }, /* @__PURE__ */ React.createElement(
      "select",
      {
        "aria-label": "选择章节",
        value: pending || error ? page : scope.start,
        onChange: (event) => setPage(Number(event.target.value))
      },
      scope.chapters.map((chapter) => {
        const range = position(scope.unit, chapter.start, chapter.end);
        return /* @__PURE__ */ React.createElement("option", { key: chapter.start, value: chapter.start }, chapter.title === range ? range : chapter.title + " · " + range);
      })
    ), /* @__PURE__ */ React.createElement("button", { type: "button", disabled: pending || !!error, onClick: () => visit(scope.start) }, "到原文")), /* @__PURE__ */ React.createElement("div", { role: "tablist", "aria-label": "精读工具", className: "ds-tabs" }, ["四问精读", "符号与考点"].map((label, index) => /* @__PURE__ */ React.createElement(
      "button",
      {
        key: label,
        type: "button",
        role: "tab",
        id: title + index,
        "aria-selected": tab === index,
        "aria-controls": title + "panel",
        tabIndex: tab === index ? 0 : -1,
        onClick: () => setTab(index),
        onKeyDown: (event) => {
          if (!["ArrowRight", "ArrowLeft", "Home", "End"].includes(event.key)) return;
          event.preventDefault();
          const next = event.key === "Home" ? 0 : event.key === "End" ? 1 : 1 - index;
          setTab(next);
          document.getElementById(title + next)?.focus();
        }
      },
      label
    )))),
    /* @__PURE__ */ React.createElement("div", { role: "tabpanel", ref: scroll, className: "ds-scroll", id: title + "panel", "aria-labelledby": title + tab }, pending ? /* @__PURE__ */ React.createElement("p", { role: "status" }, "正在读取章节…") : error ? /* @__PURE__ */ React.createElement("div", { className: "ds-stack" }, /* @__PURE__ */ React.createElement("p", { className: "ds-alert", role: "alert" }, error), /* @__PURE__ */ React.createElement("button", { type: "button", onClick: () => setAttempt(attempt + 1) }, "重新加载")) : scope && /* @__PURE__ */ React.createElement(
      ChapterContent,
      {
        key: page,
        materialId,
        scope,
        visit,
        page,
        request,
        tab
      }
    ))
  );
}
function ChapterContent({ materialId, scope, visit, page, request, tab }) {
  const [study, setStudy] = React.useState(scope.study);
  const [generating, setGenerating] = React.useState(false);
  const [generationError, setGenerationError] = React.useState("");
  const [symbol, setSymbol] = React.useState("");
  const [query, setQuery] = React.useState("");
  const [findings, setFindings] = React.useState(scope);
  const [searchError, setSearchError] = React.useState("");
  const [searching, setSearching] = React.useState(false);
  const searchId = React.useRef(0);
  async function generate() {
    if (generating) return;
    setGenerating(true);
    setGenerationError("");
    try {
      const result = await request({ locator: page, generate: true });
      if (result?.start !== scope.start || result.end !== scope.end || result.sections?.length !== 4) {
        throw new Error("精读结果与本章不符，请重新打开章节。");
      }
      setStudy(result);
    } catch (reason) {
      setGenerationError(failure(reason));
    } finally {
      setGenerating(false);
    }
  }
  async function search(value) {
    const id = ++searchId.current;
    const term = value.trim();
    setSearchError("");
    setQuery(term);
    if (!term) {
      setFindings(scope);
      setSearching(false);
      return;
    }
    setSearching(true);
    try {
      const result = await request({ locator: page, symbol: term });
      if (!Array.isArray(result?.definitions)) throw new Error("符号查询结果无效，请重试。");
      if (id === searchId.current) setFindings(result);
    } catch (reason) {
      if (id === searchId.current) setSearchError(failure(reason));
    } finally {
      if (id === searchId.current) setSearching(false);
    }
  }
  function reference(row) {
    return /* @__PURE__ */ React.createElement("button", { className: "ds-ref", type: "button", onClick: () => visit(row.locator, row.quote || void 0) }, position(scope.unit, row.locator), " · 查看原文");
  }
  function evidence(row, index) {
    const personal = row.source === "annotation";
    return /* @__PURE__ */ React.createElement("article", { className: "ds-panel", key: index }, /* @__PURE__ */ React.createElement("div", { className: "ds-row ds-wide" }, /* @__PURE__ */ React.createElement("strong", null, row.label, " · ", personal ? "个人批注" : "资料原文"), reference(row)), personal && /* @__PURE__ */ React.createElement("p", { className: "ds-copy" }, row.note), row.quote && /* @__PURE__ */ React.createElement("blockquote", { className: "ds-quote" }, personal && /* @__PURE__ */ React.createElement("div", { className: "ds-label" }, "对应原文"), /* @__PURE__ */ React.createElement("p", null, row.quote)));
  }
  if (tab === 1) {
    return /* @__PURE__ */ React.createElement("div", { className: "ds-stack" }, /* @__PURE__ */ React.createElement("div", { className: "ds-row", role: "search" }, /* @__PURE__ */ React.createElement(
      "input",
      {
        "aria-label": "查找符号定义",
        placeholder: "输入符号，如 λ、q_1",
        value: symbol,
        maxLength: 48,
        onChange: (event) => {
          setSymbol(event.target.value);
          if (query && event.target.value.trim() !== query) void search("");
        },
        onKeyDown: (event) => {
          if (event.key === "Enter" && !event.nativeEvent.isComposing) {
            event.preventDefault();
            void search(symbol);
          }
        }
      }
    ), /* @__PURE__ */ React.createElement("button", { type: "button", className: "ds-action", onClick: () => void search(symbol) }, "跨页查找"), query && /* @__PURE__ */ React.createElement("button", { type: "button", onClick: () => {
      setSymbol("");
      void search("");
    } }, "清除")), /* @__PURE__ */ React.createElement("h3", null, query ? "符号定义 · " + query : "本章符号定义"), searching ? /* @__PURE__ */ React.createElement("p", { role: "status" }, "正在查找定义…") : searchError ? /* @__PURE__ */ React.createElement("p", { role: "alert", className: "ds-alert" }, searchError) : findings.definitions.length ? findings.definitions.map(evidence) : /* @__PURE__ */ React.createElement("p", null, query ? "已检索范围内未找到匹配的定义。" : "本章暂无可识别的定义，可跨页查找单个符号。"), /* @__PURE__ */ React.createElement("h3", null, "本章考点线索"), scope.signals.length ? scope.signals.map(evidence) : /* @__PURE__ */ React.createElement("p", null, "本章原文和个人批注中未找到考点线索。"), (scope.truncated || findings.truncated) && /* @__PURE__ */ React.createElement("p", { className: "ds-info" }, "已达到检索上限，当前仅展示部分范围或匹配结果。"));
  }
  return /* @__PURE__ */ React.createElement("div", { className: "ds-stack" }, /* @__PURE__ */ React.createElement("div", { className: "ds-row ds-wide" }, /* @__PURE__ */ React.createElement("button", { className: "ds-action", type: "button", disabled: generating, "aria-live": "polite", onClick: () => void generate() }, generating ? "正在生成精读…" : study ? "重新生成" : "生成本章精读"), study && /* @__PURE__ */ React.createElement("button", { type: "button", onClick: () => downloadChapter(materialId, scope, study) }, "导出 Markdown")), generationError && /* @__PURE__ */ React.createElement("p", { className: "ds-alert", role: "alert" }, generationError), !study && /* @__PURE__ */ React.createElement("div", { className: "ds-panel" }, /* @__PURE__ */ React.createElement("div", { className: "ds-prompt" }, /* @__PURE__ */ React.createElement("strong", null, "全景"), "本章要解决什么问题？"), /* @__PURE__ */ React.createElement("div", { className: "ds-prompt" }, /* @__PURE__ */ React.createElement("strong", null, "思想"), "关键概念和推理为什么成立？"), /* @__PURE__ */ React.createElement("div", { className: "ds-prompt" }, /* @__PURE__ */ React.createElement("strong", null, "落地"), "遇到具体问题，第一步怎么做？"), /* @__PURE__ */ React.createElement("div", { className: "ds-prompt" }, /* @__PURE__ */ React.createElement("strong", null, "边界"), "哪些条件改变后，结论会失效？")), study && /* @__PURE__ */ React.createElement("div", { className: "ds-info" }, coverage(scope.unit, study).map((line) => /* @__PURE__ */ React.createElement("p", { key: line }, line))), study?.sections.map((row) => /* @__PURE__ */ React.createElement("article", { key: row.label, className: "ds-panel" }, /* @__PURE__ */ React.createElement("h3", null, row.label), /* @__PURE__ */ React.createElement("blockquote", { className: "ds-quote" }, /* @__PURE__ */ React.createElement("div", { className: "ds-row ds-wide" }, /* @__PURE__ */ React.createElement("span", { className: "ds-label" }, "资料原文"), reference(row)), /* @__PURE__ */ React.createElement("p", null, row.quote)), /* @__PURE__ */ React.createElement("p", { className: "ds-copy" }, /* @__PURE__ */ React.createElement("strong", null, row.kind, "　"), row.explanation))));
}
return {ChapterStudy,BookStudy};
})
