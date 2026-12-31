const factory = (function (React, {nr: apiFetch, y0: apiUrl}) {
const h = React.createElement;
// These are fixed values in the chapter-study and evidence contracts. Keep the source rows intact.
const sectionNames = {
  "全景": "Overview", "思想": "Reasoning", "落地": "Application", "边界": "Limits",
  "推导": "Derivation", "补充": "Additional context"
};
const signalNames = {
  "可能考": "May be on the exam", "往年考过": "On a previous exam", "明确不考": "Excluded from the exam",
  "明确考": "On the exam", "仅强调": "Emphasized in class"
};
function displayLabel(zh, names, value) {
  return !zh && Object.hasOwn(names, value) ? names[value] : value;
}
function position(zh, unit, start, end = start) {
  const range = start === end ? start : start + "–" + end;
  if (zh) {
    const suffix = { page: "页", chapter: "章", slide: "张" }[unit] || "段";
    return "第 " + range + " " + suffix;
  }
  const noun = { page: "Page", chapter: "Chapter", slide: "Slide" }[unit] || "Passage";
  return noun + (start === end ? " " : "s ") + range;
}
function chapterTitle(zh, unit, chapter) {
  const { title, start, end } = chapter;
  if (zh) return title;
  if (title === "书前页" && start === 1) return "Front matter";
  const generated = position(true, unit, start, end);
  // A final one-page group may still have an inclusive range, e.g. 第 21–21 页.
  const singleRange = start === end && title === generated.replace(String(start), start + "–" + end);
  if (title === generated || singleRange) {
    return position(false, unit, start, end);
  }
  return title;
}
function coverage(zh, unit, study) {
  const covered = new Set([...study.sampled, ...study.gaps]);
  const skipped = [];
  for (let n = study.start; n <= study.end; n++) {
    if (!covered.has(n)) skipped.push(n);
  }
  const groups = [
    [zh ? "取材" : "Sampled", study.sampled],
    [zh ? "其中仅取片段" : "Excerpts only", study.partial],
    [zh ? "缺少可读正文" : "No readable text", study.gaps],
    [zh ? "未取样" : "Not sampled", skipped]
  ];
  return groups.filter(([, pages]) => pages.length).map(([label, pages]) => {
    const ranges = [];
    for (let i = 0; i < pages.length; i++) {
      const start = pages[i];
      while (pages[i + 1] === pages[i] + 1) i++;
      ranges.push(position(zh, unit, start, pages[i]));
    }
    return label + (zh ? "　" : " · ") + ranges.join(zh ? "、" : ", ");
  });
}
function downloadChapter(zh, materialId, scope, study) {
  const literal = (text) => text.replace(/[\\`*_{}[\]<>#|~!]/g, "\\$&");
  const quote = (text) => literal(text).replace(/^/gm, "> ");
  const heading = chapterTitle(zh, scope.unit, scope);
  const lines = [
    "# " + literal(heading.replace(/\s+/g, " ")),
    (zh ? "资料 " : "Material ") + literal(materialId) + " · " + position(zh, scope.unit, scope.start, scope.end),
    ...coverage(zh, scope.unit, study)
  ];
  for (const row of study.sections) {
    lines.push(
      "## " + displayLabel(zh, sectionNames, row.label),
      (zh ? "资料原文 · " : "Source text · ") + position(zh, scope.unit, row.locator),
      quote(row.quote),
      "**" + displayLabel(zh, sectionNames, row.kind) + (zh ? "**　" : "** ") + literal(row.explanation)
    );
  }
  for (const [title, rows, signals] of [
    [zh ? "本章符号" : "Chapter symbols", scope.definitions, false],
    [zh ? "本章考点" : "Exam topics", scope.signals, true]
  ]) {
    if (!rows.length) continue;
    lines.push("## " + title);
    for (const row of rows) {
      const source = row.source === "annotation" ? (zh ? "个人批注" : "Personal note") : (zh ? "资料原文" : "Source text");
      const label = signals ? displayLabel(zh, signalNames, row.label) : row.label;
      lines.push(literal(label) + " · " + source + " · " + position(zh, scope.unit, row.locator));
      if (row.note) lines.push(quote(row.note));
      if (row.quote) {
        if (row.source === "annotation") lines.push(zh ? "对应资料原文" : "Related source text");
        lines.push(quote(row.quote));
      }
    }
  }
  if (scope.truncated) lines.push(zh ? "符号与考点仅列出部分匹配结果。" : "Only some matching symbols and exam topics are listed.");
  const url = URL.createObjectURL(new Blob([lines.join("\n\n") + "\n"], { type: "text/markdown;charset=utf-8" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = heading.replace(/[\\/:*?"<>|\x00-\x1f]/g, "_").slice(0, 80)
    + (zh ? "-章节精读.md" : "-chapter-study.md");
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1e3);
}
const chapterErrors = {
  "请求失败，请重试。": "Request failed. Try again.",
  "无法读取本章，请稍后重试。": "Could not load this chapter. Try again later.",
  "章节范围无效，请重新加载。": "Invalid chapter range. Reload the chapter.",
  "精读结果与本章不符，请重新打开章节。": "The study does not match this chapter. Reopen the chapter.",
  "符号查询结果无效，请重试。": "Invalid symbol search results. Try again.",
  "此账号未获授权使用精读。": "This account does not have access to chapter study.",
  "当前位置超出资料范围。": "This position is outside the material.",
  "当前页或章节超出资料范围。": "This page or chapter is outside the material.",
  "请输入单个符号，例如 λ、\\lambda 或 q_1。": "Enter a single symbol, e.g. λ, \\lambda or q_1.",
  "本章抽查位置均无可读正文，请选择其他章节或补充 OCR 文字。": "No readable text in the sample. Choose another chapter or add OCR text.",
  "引文与所选章节的来源或页码不符，请重新生成精读。": "The quote does not match the source or page. Regenerate the study.",
  "阅读原文已变化，请重新生成精读。": "The source has changed. Regenerate the study.",
  "模型未返回完整的四项精读，请重新生成。": "The model returned an incomplete study. Generate it again.",
  "精读字段或来源类型不正确，请重新生成。": "Invalid study fields or source type. Generate the study again.",
  "模型返回了重复的精读问题，请重新生成。": "The model repeated a question. Generate the study again.",
  "精读模型调用失败，请检查模型设置后重试。": "Could not generate the study. Check the model settings and try again."
};
function failure(zh, error) {
  const detail = error instanceof Error && error.message ? error.message : "请求失败，请重试。";
  if (zh) {
    if (detail === "Failed to fetch") return "请求失败，请重试。";
    if (detail === "This reading material is not assigned to this learning account.") return "此学习账号未分配这份资料。";
    if (detail === "The reader could not complete that request.") return "无法读取本章，请稍后重试。";
    return detail;
  }
  if (Object.hasOwn(chapterErrors, detail)) return chapterErrors[detail];
  return /[一-龥]/.test(detail) ? chapterErrors["请求失败，请重试。"] : detail;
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
.dt-study .ds-tabs {display:flex; flex-wrap:wrap; column-gap:20px; padding-top:10px; border-bottom:1px solid var(--border)}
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
.dt-study .ds-prompt {display:grid; grid-template-columns:max-content minmax(0,1fr); gap:8px}
@media (max-width:560px) {
  .dt-study-open .ds-long {display:none}
  .dt-study[open] {width:calc(100vw - 16px); max-width:none; max-height:94dvh; border-radius:14px}
  .dt-study .ds-heading {padding:12px 14px 0}
  .dt-study .ds-scroll {padding:14px}
  .dt-study .ds-panel {padding:12px}
  .dt-study input,.dt-study select {font-size:16px}
  .dt-study .ds-row {gap:7px}
  .dt-study .ds-prompt {grid-template-columns:minmax(0,1fr); gap:2px}
}
`;
function BookStudy({ page, onNavigate, zh }) {
  const meta = page.blocks.find((block) => block.metadata?.material_id)?.metadata;
  const materialId = meta?.material_id;
  const locator = meta?.locator;
  const pageId = (n) => "pg_" + String(n).padStart(4, "0");
  if (typeof materialId !== "string" || !materialId || typeof locator !== "number" || !Number.isInteger(locator) || locator < 1 || pageId(locator) !== page.id || !onNavigate) return null;
  return /* @__PURE__ */ React.createElement(
    ChapterStudy,
    {
      key: materialId,
      zh,
      materialId,
      locator,
      navigate: (n) => onNavigate(pageId(n))
    }
  );
}
function ChapterStudy(props) {
  const { zh } = props;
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
      "aria-label": zh ? "章节精读" : "Chapter Study",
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
    /* @__PURE__ */ React.createElement("span", null, /* @__PURE__ */ React.createElement("span", { className: "ds-long" }, zh ? "章节" : "Chapter "), zh ? "精读" : "Study")
  ), open && /* @__PURE__ */ React.createElement(StudyDialog, { key: props.materialId, ...props, request, dismiss }));
}
function StudyDialog({ materialId, locator, navigate, request, dismiss, zh }) {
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
        if (!cancelled) setError(reason || new Error());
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
    h("div", { className: "ds-heading" },
      h("div", { className: "ds-row ds-wide" },
        h("h2", { id: title }, zh ? "章节精读" : "Chapter Study"),
        h("button", { className: "ds-plain ds-close", type: "button", onClick: close,
          "aria-label": zh ? "关闭精读" : "Close chapter study" }, "×")),
      scope && h("div", { className: "ds-row ds-select" },
        h("select", {
          "aria-label": zh ? "选择章节" : "Select a chapter",
          value: pending || error ? page : scope.start,
          onChange: (event) => setPage(Number(event.target.value))
        }, scope.chapters.map((chapter) => {
          const range = position(zh, scope.unit, chapter.start, chapter.end);
          const heading = chapterTitle(zh, scope.unit, chapter);
          return h("option", { key: chapter.start, value: chapter.start }, heading === range ? range : heading + " · " + range);
        })),
        h("button", { type: "button", disabled: pending || !!error, onClick: () => visit(scope.start) },
          zh ? "到原文" : "Go to source")),
      h("div", { role: "tablist", "aria-label": zh ? "精读工具" : "Study tools", className: "ds-tabs" },
        (zh ? ["四问精读", "符号与考点"] : ["Four questions", "Symbols and exam topics"]).map((label, index) => h("button", {
          key: index,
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
        }, label)))),
    h("div", { role: "tabpanel", ref: scroll, className: "ds-scroll", id: title + "panel", "aria-labelledby": title + tab },
      pending ? h("p", { role: "status" }, zh ? "正在读取章节…" : "Loading chapter…") :
      error ? h("div", { className: "ds-stack" },
        h("p", { className: "ds-alert", role: "alert" }, failure(zh, error)),
        h("button", { type: "button", onClick: () => setAttempt(attempt + 1) }, zh ? "重新加载" : "Reload")) :
      scope && h(ChapterContent, { key: page, materialId, scope, visit, page, request, tab, zh }))
  );
}
function ChapterContent({ materialId, scope, visit, page, request, tab, zh }) {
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
      setGenerationError(reason || new Error());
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
      if (id === searchId.current) setSearchError(reason || new Error());
    } finally {
      if (id === searchId.current) setSearching(false);
    }
  }
  function reference(row) {
    return h("button", { className: "ds-ref", type: "button", onClick: () => visit(row.locator, row.quote || void 0) },
      position(zh, scope.unit, row.locator), zh ? " · 查看原文" : " · View source");
  }
  function evidence(row, index, isSignal = false) {
    const personal = row.source === "annotation";
    const source = personal ? (zh ? "个人批注" : "Personal note") : (zh ? "资料原文" : "Source text");
    const label = isSignal ? displayLabel(zh, signalNames, row.label) : row.label;
    return h("article", { className: "ds-panel", key: index },
      h("div", { className: "ds-row ds-wide" }, h("strong", null, label, " · ", source), reference(row)),
      personal && h("p", { className: "ds-copy" }, row.note),
      row.quote && h("blockquote", { className: "ds-quote" },
        personal && h("div", { className: "ds-label" }, zh ? "对应原文" : "Related source text"),
        h("p", null, row.quote)));
  }
  if (tab === 1) {
    const empty = query
      ? (zh ? "已检索范围内未找到匹配的定义。" : "No matching definitions in the search range.")
      : (zh ? "本章暂无可识别的定义，可跨页查找单个符号。" : "No definitions found in this chapter. Search all pages for a symbol.");
    return h("div", { className: "ds-stack" },
      h("div", { className: "ds-row", role: "search" }, h("input", {
        "aria-label": zh ? "查找符号定义" : "Find a symbol definition",
        placeholder: zh ? "输入符号，如 λ、q_1" : "Enter a symbol, e.g. λ or q_1",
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
      }),
      h("button", { type: "button", className: "ds-action", onClick: () => void search(symbol) },
        zh ? "跨页查找" : "Search all pages"),
      query && h("button", { type: "button", onClick: () => {
        setSymbol("");
        void search("");
      } }, zh ? "清除" : "Clear")),
      h("h3", null, query ? (zh ? "符号定义 · " : "Definition · ") + query : (zh ? "本章符号定义" : "Symbols in this chapter")),
      searching ? h("p", { role: "status" }, zh ? "正在查找定义…" : "Searching for definitions…") :
      searchError ? h("p", { role: "alert", className: "ds-alert" }, failure(zh, searchError)) :
      findings.definitions.length ? findings.definitions.map((row, index) => evidence(row, index)) : h("p", null, empty),
      h("h3", null, zh ? "本章考点线索" : "Exam clues in this chapter"),
      scope.signals.length ? scope.signals.map((row, index) => evidence(row, index, true)) :
        h("p", null, zh ? "本章原文和个人批注中未找到考点线索。" : "No exam clues found in the text or your notes."),
      (scope.truncated || findings.truncated) && h("p", { className: "ds-info" },
        zh ? "已达到检索上限，当前仅展示部分范围或匹配结果。" : "Search limit reached. Only part of the range or results is shown."));
  }
  let action = study ? (zh ? "重新生成" : "Regenerate") : (zh ? "生成本章精读" : "Generate chapter study");
  if (generating) action = zh ? "正在生成精读…" : "Generating study…";
  const prompts = [
    ["全景", zh ? "本章要解决什么问题？" : "What problem does this chapter address?"],
    ["思想", zh ? "关键概念和推理为什么成立？" : "Why do the key concepts and reasoning hold?"],
    ["落地", zh ? "遇到具体问题，第一步怎么做？" : "How would you start solving a concrete problem?"],
    ["边界", zh ? "哪些条件改变后，结论会失效？" : "When would the conclusions no longer apply?"]
  ];
  return h("div", { className: "ds-stack" },
    h("div", { className: "ds-row ds-wide" },
      h("button", { className: "ds-action", type: "button", disabled: generating, "aria-live": "polite",
        onClick: () => void generate() }, action),
      study && h("button", { type: "button", onClick: () => downloadChapter(zh, materialId, scope, study) },
        zh ? "导出 Markdown" : "Export Markdown")),
    generationError && h("p", { className: "ds-alert", role: "alert" }, failure(zh, generationError)),
    !study && h("div", { className: "ds-panel" }, prompts.map(([label, prompt]) =>
      h("div", { className: "ds-prompt", key: label }, h("strong", null, displayLabel(zh, sectionNames, label)), prompt))),
    study && h("div", { className: "ds-info" }, coverage(zh, scope.unit, study).map(line => h("p", { key: line }, line))),
    study?.sections.map(row => h("article", { key: row.label, className: "ds-panel" },
      h("h3", null, displayLabel(zh, sectionNames, row.label)),
      h("blockquote", { className: "ds-quote" },
        h("div", { className: "ds-row ds-wide" }, h("span", { className: "ds-label" }, zh ? "资料原文" : "Source text"), reference(row)),
        h("p", null, row.quote)),
      h("p", { className: "ds-copy" }, h("strong", null, displayLabel(zh, sectionNames, row.kind), zh ? "　" : " "), row.explanation))));
}
return {ChapterStudy,BookStudy};
});
export default factory;
