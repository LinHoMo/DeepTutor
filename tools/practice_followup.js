// Offline Web 1.7.7 build of web/components/learning/practice/Followup.tsx (esbuild, React classic).
(function (React) {
const stages = {
  correction: "原题订正",
  independent: "独立新题",
  retest: "隔日复测",
  passed: "已通过隔日复测"
};
const styles = `
.dt-followup { border:1px solid var(--border); border-radius:14px; color:var(--foreground);
  font-size:16px; line-height:1.6; background:var(--background); overflow-wrap:anywhere; }
.dt-followup button { min-height:42px; padding:9px 14px; border-radius:10px;
  font-size:15px; font-weight:600; cursor:pointer; }
.dt-followup button:disabled { cursor:default; }
.dt-followup .dt-toggle { display:flex; align-items:center; justify-content:space-between;
  gap:10px; width:100%; text-align:left; color:var(--foreground); background:var(--muted); }
.dt-followup .dt-toggle svg { flex:none; color:var(--primary); }
.dt-followup :is(button,textarea,input):focus-visible { outline:2px solid var(--primary); outline-offset:2px; }
.dt-followup .dt-body { display:grid; gap:14px; padding:clamp(12px,3vw,20px); }
.dt-followup .dt-body > *, .dt-followup fieldset { min-width:0; }
.dt-followup pre, .dt-followup .katex-display { max-width:100%; overflow-x:auto; }
.dt-followup .dt-row { display:flex; flex-wrap:wrap; align-items:center; gap:10px; }
.dt-followup .dt-option { display:flex; align-items:flex-start; gap:10px; cursor:pointer;
  padding:10px; border:1px solid var(--border); border-radius:10px; margin-top:8px; }
.dt-followup .dt-option:has(input:checked) { border-color:var(--primary); background:var(--muted); }
.dt-followup input { flex:none; width:17px; height:17px; accent-color:var(--primary); }
.dt-followup .dt-option input { margin-top:4px; }
.dt-followup textarea { display:block; width:100%; resize:vertical; border-radius:10px;
  padding:10px; margin-top:6px; font-size:16px; background:var(--background); color:inherit; border:1px solid var(--border); }
.dt-followup .dt-action { color:var(--primary-foreground); background:var(--primary); }
.dt-followup .dt-action:disabled { color:var(--foreground); background:var(--muted); }
.dt-followup .dt-feedback { border-left:3px solid var(--primary); padding-left:12px; }
.dt-followup .dt-feedback > * + * { margin-top:6px; }
.dt-followup .dt-refresh { border:1px solid var(--border); }
`;
function message(progress) {
  switch (progress.reason) {
    case "waiting": {
      const due = new Date(Number(progress.due_at) * 1e3).toLocaleString("zh-CN", {
        month: "long",
        day: "numeric",
        hour: "2-digit",
        minute: "2-digit",
        second: "2-digit"
      });
      return `已独立答对新题。间隔 24 小时后可复测，最早时间为 ${due}。`;
    }
    case "no_fresh_question":
      return "缺少同考点新题。请在题库中补充带有相同考点或分类标签的未做客观题。";
    case "no_topic":
      return "缺少考点信息。可给原题和同考点新题设置相同的分类标签，再刷新。";
    case "ungradable":
      return "这道题需要人工核对。请用原题评分记录复习情况。";
    case "passed":
      return "已完成原题订正、独立新题和间隔至少 24 小时的复测。";
  }
}
function requestId() {
  const bytes = globalThis.crypto.getRandomValues(new Uint8Array(16));
  return Array.from(bytes, (value) => value.toString(16).padStart(2, "0")).join("");
}
function Followup({ entryId, request, Markdown, onChange, onConflict, onBusy }) {
  const panelId = React.useId();
  const [open, setOpen] = React.useState(false);
  const [progress, setProgress] = React.useState(null);
  const [feedback, setFeedback] = React.useState(null);
  const [answer, setAnswer] = React.useState("");
  const [usedHint, setUsedHint] = React.useState(false);
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState("");
  const [retry, setRetry] = React.useState(null);
  const pending = React.useRef(false);
  const active = React.useRef(true);
  React.useEffect(() => {
    active.current = true;
    return () => {
      active.current = false;
    };
  }, []);
  async function run(body) {
    if (pending.current) return;
    pending.current = true;
    setBusy(true);
    setError("");
    if (body) onBusy(true);
    try {
      const result = await request(body);
      if (!active.current) return;
      const saved = "progress" in result;
      setProgress(saved ? result.progress : result);
      setFeedback(saved ? result : null);
      setAnswer("");
      setUsedHint(false);
      setRetry(null);
      if (body && saved) onChange(Number(body.question_id), result);
    } catch (cause) {
      if (!active.current) return;
      const status = cause?.status;
      if (status === 409 || status === 404) {
        setRetry(null);
        setProgress(null);
        setFeedback(null);
        setError(status === 409 ? "题目或进度已更新，请重新加载。" : "未找到这道题，请检查当前题库。");
        if (status === 409) onConflict();
      } else if (body && status === 422) {
        setRetry(null);
        setError("无法自动判分。请检查答案格式后重新提交。");
      } else if (body) {
        setRetry(body);
        setError("尚未收到提交结果，请重试这次提交。");
      } else {
        setError("加载复测进度失败，请重试。");
      }
    } finally {
      pending.current = false;
      if (body && active.current) onBusy(false);
      if (active.current) setBusy(false);
    }
  }
  const question = progress?.question;
  const multi = question?.question_type === "multi_choice" || question?.question_type === "multiple_select";
  const choices = Object.entries(question?.options ?? {});
  const binary = question?.question_type === "true_false" || question?.question_type === "concept";
  if (binary && !choices.length) choices.push(["对", ""], ["错", ""]);
  const isRoot = question?.id === entryId;
  const locked = busy || retry !== null;
  function submit() {
    if (retry) return void run(retry);
    if (!question || !answer.trim()) return;
    void run({
      request_id: requestId(),
      question_id: question.id,
      version: question.version,
      answer: answer.trim(),
      used_hint: usedHint
    });
  }
  function select(key) {
    if (!multi) return setAnswer(key);
    const selected = new Set(answer.split(",").filter(Boolean));
    if (selected.has(key)) selected.delete(key);
    else selected.add(key);
    setAnswer(Array.from(selected).sort().join(","));
  }
  return /* @__PURE__ */ React.createElement("section", { className: "dt-followup", "aria-label": "同考点再练" }, /* @__PURE__ */ React.createElement("style", null, styles), /* @__PURE__ */ React.createElement(
    "button",
    {
      type: "button",
      className: "dt-toggle",
      "aria-expanded": open,
      "aria-controls": panelId,
      onClick: () => {
        setOpen(!open);
        if (!open && (!progress || progress.reason === "waiting")) void run();
      }
    },
    /* @__PURE__ */ React.createElement("span", null, "同考点再练", progress ? ` · ${stages[progress.stage]}` : ""),
    /* @__PURE__ */ React.createElement("svg", { width: "18", height: "18", viewBox: "0 0 18 18", "aria-hidden": "true" }, /* @__PURE__ */ React.createElement(
      "path",
      {
        d: open ? "M4 11L9 6L14 11" : "M4 7L9 12L14 7",
        stroke: "currentColor",
        strokeWidth: "2",
        strokeLinecap: "round",
        strokeLinejoin: "round",
        fill: "none"
      }
    ))
  ), /* @__PURE__ */ React.createElement("div", { id: panelId, hidden: !open, "aria-busy": busy }, /* @__PURE__ */ React.createElement("div", { className: "dt-body" }, progress?.topic && /* @__PURE__ */ React.createElement("p", null, /* @__PURE__ */ React.createElement("strong", null, "考点"), "　", progress.topic), feedback && /* @__PURE__ */ React.createElement("div", { className: "dt-feedback", role: "status" }, /* @__PURE__ */ React.createElement("strong", null, !feedback.correct ? "回答有误" : feedback.counted ? "回答正确，已记录" : "借助提示答对，请换一道题独立验证。"), /* @__PURE__ */ React.createElement("div", null, "参考答案"), /* @__PURE__ */ React.createElement(Markdown, { learningTextSize: 16, content: feedback.correct_answer }), feedback.explanation && /* @__PURE__ */ React.createElement(Markdown, { learningTextSize: 16, content: feedback.explanation })), progress && !question && /* @__PURE__ */ React.createElement("div", { role: "status" }, /* @__PURE__ */ React.createElement("p", null, message(progress))), question && feedback && /* @__PURE__ */ React.createElement("div", { className: "dt-row" }, /* @__PURE__ */ React.createElement("button", { type: "button", className: "dt-action", onClick: () => setFeedback(null) }, isRoot ? "重新订正原题" : progress?.stage === "retest" ? "继续隔日复测" : "独立做一道新题")), question && !feedback && /* @__PURE__ */ React.createElement(React.Fragment, null, /* @__PURE__ */ React.createElement("div", null, question.material_title && /* @__PURE__ */ React.createElement("p", null, question.material_title), /* @__PURE__ */ React.createElement(Markdown, { content: question.question, learningTextSize: 16 })), choices.length > 0 ? /* @__PURE__ */ React.createElement("fieldset", { disabled: locked }, /* @__PURE__ */ React.createElement("legend", null, multi ? "选择所有正确答案" : "选择一个答案"), choices.map(([key, text]) => /* @__PURE__ */ React.createElement("label", { key, className: "dt-option" }, /* @__PURE__ */ React.createElement(
    "input",
    {
      type: multi ? "checkbox" : "radio",
      value: key,
      name: panelId,
      checked: multi ? answer.split(",").includes(key) : answer === key,
      onChange: () => select(key)
    }
  ), /* @__PURE__ */ React.createElement("strong", null, key), text && /* @__PURE__ */ React.createElement("div", { style: { minWidth: 0 } }, /* @__PURE__ */ React.createElement(Markdown, { content: text, learningTextSize: 16 }))))) : /* @__PURE__ */ React.createElement("label", null, "你的答案", /* @__PURE__ */ React.createElement(
    "textarea",
    {
      value: answer,
      disabled: locked,
      rows: 2,
      maxLength: 2e4,
      onChange: (event) => setAnswer(event.target.value)
    }
  )), !isRoot && /* @__PURE__ */ React.createElement("label", { className: "dt-row" }, /* @__PURE__ */ React.createElement(
    "input",
    {
      type: "checkbox",
      checked: usedHint,
      disabled: locked,
      onChange: (event) => setUsedHint(event.target.checked)
    }
  ), "本次借助了提示，记作辅助练习"), /* @__PURE__ */ React.createElement("div", { className: "dt-row" }, /* @__PURE__ */ React.createElement("button", { type: "button", className: "dt-action", disabled: busy || !answer.trim(), onClick: submit }, busy ? "正在提交…" : retry ? "重试提交" : isRoot ? "提交订正" : "提交答案"))), error && /* @__PURE__ */ React.createElement("p", { role: "alert" }, error), !question && progress?.stage !== "passed" && /* @__PURE__ */ React.createElement("div", { className: "dt-row" }, /* @__PURE__ */ React.createElement("button", { type: "button", className: "dt-refresh", disabled: busy, onClick: () => void run() }, busy ? "正在加载…" : error ? "重新加载" : "刷新进度")))));
}
return {Followup};
})
