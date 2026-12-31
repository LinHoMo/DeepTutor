/**
 * FunnelRead（漏斗精读）DSH 插件宿主端入口。
 *
 * 三件事，都走官方扩展点：
 *  1. `ctx.tools.register(...)` —— 模型直接调用精读/门禁/体检，不必自己敲 python。
 *  2. `ctx.skills.registerProvider(...)` —— 把 SKILL.md 作为技能交给模型按需加载。
 *  3. `ctx.systemPrompt.section(...)` —— 告诉模型这套工具何时用、边界在哪。
 *
 * 设计约束（继承本仓 CHARTER.md，插件不得放宽）：
 *  · 机械运算归代码：node 半不含任何锚点解析、证据评分、门禁判定，全部委托共享 Python 内核。
 *  · 口径诚实：工具描述与技能正文不得把「门禁通过」说成「语义正确」。
 *  · 找不到 Python 时**不装作能用**：插件照常加载，工具如实报错并给出补救路径。
 */
import { existsSync, readFileSync, realpathSync } from 'node:fs'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'

const HERE = dirname(realpathSync(fileURLToPath(import.meta.url)))
export const PKG_ROOT = resolve(HERE, '..')
// Resolve the DSH directory link first so CLI and plugin always share the same source.
const ENGINE_DIR = resolve(PKG_ROOT, '../..')
const PROJECT_PYTHON = resolve(
  ENGINE_DIR, '../..', '.venv', process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python',
)

export const name = 'funnelread'

/**
 * 依赖注入。
 *
 * ⚠ `systemPrompt` 必须写在 `inject` 里：Cordis 的服务属性只有在声明后才可读，
 * 未声明就访问会抛 `cannot get property "X" without inject`——整条插件会变成
 * 「did not activate」，而宿主只打印一行 warning 就继续启动。
 *
 * `skills` 刻意**不**放进 inject：用可选访问（ctx.get('skills')），没有该服务
 * 就跳过技能通道，工具通道照常工作——「少一个通道」好过「整条插件静默不激活」。
 */
export const inject = ['tools', 'systemPrompt']

const SKILL_NAME = 'funnelread'
const PROVIDER_NAME = 'funnelread-bundled'

/** 取 defineTool：dsh-tools 的具名导出，由宿主提供（插件不打包它）。 */
function loadDefineTool() {
  try {
    const require = createRequire(import.meta.url)
    const mod = require('@deepseek-ai/dsh-tools')
    return typeof mod?.defineTool === 'function' ? mod.defineTool : null
  } catch {
    return null
  }
}

// ---------------------------------------------------------------------------
// Python 内核调用
// ---------------------------------------------------------------------------

const PY_CANDIDATES = process.platform === 'win32' ? ['python', 'py', 'python3'] : ['python3', 'python']

/**
 * 找可用解释器。返回 {cmd, args}。
 * 顺序：$DSH_PYTHON → DeepTutor 虚拟环境 → PATH。
 */
export function resolvePython() {
  const explicit = process.env.DSH_PYTHON
  if (explicit && existsSync(explicit)) return { cmd: explicit, args: [] }
  if (existsSync(PROJECT_PYTHON)) return { cmd: PROJECT_PYTHON, args: [] }
  return { cmd: PY_CANDIDATES[0], args: [] }
}

/** 内核包目录：tools/close_reading/funnelread。 */
export function enginePackageDir() {
  return join(ENGINE_DIR, 'funnelread')
}

/** 内核入口：`python -m funnelread` 通过 PYTHONPATH 加载共享源码。 */
export function engineRoot() {
  return ENGINE_DIR
}

/**
 * 跑一次内核。返回 {ok, stdout, stderr, code}。
 *
 * 超时 600s：真书全量精读（`run` 跑一本书 100+ 章）实测可达数分钟，
 * 六爻那种 180s 的量级不够；调用方可用 opts.timeoutMs 覆盖。
 */
export async function runEngine(argv, { cwd = PKG_ROOT, timeoutMs = 600000, extraEnv = {} } = {}) {
  const pkgDir = enginePackageDir()
  if (!existsSync(join(pkgDir, '__main__.py'))) {
    return {
      ok: false,
      code: -1,
      stdout: '',
      stderr:
        `缺少 DeepTutor 共享精读内核：${pkgDir} 不存在。` +
        '请将 DSH 链接到 DeepTutor 的 tools/close_reading/plugins/dsh 目录。',
    }
  }
  const py = resolvePython()
  const { spawn } = await import('node:child_process')
  const env = {
    ...process.env,
    ...extraEnv,
    PYTHONPATH: [ENGINE_DIR, process.env.PYTHONPATH].filter(Boolean).join(process.platform === 'win32' ? ';' : ':'),
    PYTHONIOENCODING: 'utf-8',
    PYTHONUTF8: '1',
    PYTHONDONTWRITEBYTECODE: '1',
  }
  return await new Promise((res) => {
    let stdout = ''
    let stderr = ''
    let done = false
    const child = spawn(py.cmd, [...py.args, '-m', 'funnelread', ...argv], {
      cwd,
      env,
      windowsHide: true,
    })
    const timer = setTimeout(() => {
      if (done) return
      done = true
      try { child.kill() } catch { /* 已退出 */ }
      res({ ok: false, code: -2, stdout, stderr: stderr + `\n超时 ${timeoutMs}ms 被终止` })
    }, timeoutMs)
    child.stdout.setEncoding('utf8').on('data', (chunk) => { stdout += chunk })
    child.stderr.setEncoding('utf8').on('data', (chunk) => { stderr += chunk })
    child.on('error', (err) => {
      if (done) return
      done = true
      clearTimeout(timer)
      res({
        ok: false,
        code: -3,
        stdout,
        stderr:
          `找不到可用的 Python 解释器（试过 ${py.cmd}）：${err.message}\n` +
          '补救：装 Python 3.10+，或设 DSH_PYTHON 指向解释器绝对路径。',
      })
    })
    child.on('close', (code) => {
      if (done) return
      done = true
      clearTimeout(timer)
      res({ ok: code === 0, code: code ?? -1, stdout, stderr })
    })
  })
}

// ---------------------------------------------------------------------------
// 输出处理
// ---------------------------------------------------------------------------

/** 把引擎输出裁到有界长度，保留头尾（中段通常是重复的逐章进度）。 */
export function trimOutput(r, limit = 6000) {
  const text = (r.stdout || '').trim()
  if (!text) return (r.stderr || '').trim().slice(0, 2000) || '（引擎无输出）'
  if (text.length <= limit) return text
  const head = text.slice(0, Math.floor(limit * 0.7))
  const tail = text.slice(-Math.floor(limit * 0.25))
  return `${head}\n\n…（中段省略 ${text.length - head.length - tail.length} 字符）…\n\n${tail}`
}

/** 读 JSON 文件；读不到返回 null，不静默造空对象。 */
export function readJsonIfExists(path) {
  try {
    if (!path || !existsSync(path)) return null
    return JSON.parse(readFileSync(path, 'utf8'))
  } catch {
    return null
  }
}

/** 失败时的统一答复：保住 stdout 里的可读信息，不吞掉原因。 */
function failure(label, r) {
  const detail = [r.stderr, r.stdout].filter(Boolean).join('\n').trim()
  return `${label}失败（退出码 ${r.code}）：\n${detail.slice(0, 2000)}`
}

// ---------------------------------------------------------------------------
// 参数 → argv
// ---------------------------------------------------------------------------

/** 把参数对象转成引擎 argv（只收已给的值，不塞默认）。 */
function toArgv(args, mapping) {
  const out = []
  for (const [key, flag] of Object.entries(mapping)) {
    const v = args?.[key]
    if (v === undefined || v === null || v === '') continue
    if (v === true) { out.push(flag); continue }
    if (v === false) continue
    if (Array.isArray(v)) { out.push(flag, ...v.map(String)); continue }
    out.push(flag, String(v))
  }
  return out
}

const COMMON_PATH = {
  dir: 'dir',
}

// ---------------------------------------------------------------------------
// 工具定义
// ---------------------------------------------------------------------------

const INIT_PARAMS = {
  type: 'object',
  properties: {
    dir: { type: 'string', description: '新项目目录（自包含、可整目录搬迁）。' },
    title: { type: 'string', description: '书名或材料名。' },
    scope: { type: 'string', enum: ['full', 'thematic'], description: '阅读范围：full=全书，thematic=主题（默认 full）。' },
  },
  required: ['dir', 'title'],
}

const INGEST_PARAMS = {
  type: 'object',
  properties: {
    dir: { type: 'string', description: '项目目录（init 建好的）。' },
    book: { type: 'string', description: '材料路径：md/txt/html/epub，或 PDF（需外部二进制）。' },
    source_id: { type: 'string', description: '来源编号，形如 S001。一本书一个。' },
    title: { type: 'string', description: '材料标题（可选，默认取文件名）。' },
    backend: {
      type: 'string',
      enum: ['auto', 'text', 'ocr', 'docling', 'vision'],
      description: 'PDF 后端；纯文本类材料忽略此项。',
    },
  },
  required: ['dir', 'book', 'source_id'],
}

const RUN_PARAMS = {
  type: 'object',
  properties: {
    dir: { type: 'string', description: '项目目录。' },
    source_id: { type: 'string', description: '来源编号。' },
    reader: {
      type: 'string',
      description:
        '执行体：builtin:deterministic（零模型基线，默认）| builtin:cli_llm（需在 project.json 配端点）| builtin:manual（prompt 落盘，离线）| module:function | human。',
    },
    only_chapters: {
      type: 'array',
      items: { type: 'string' },
      description: '只重读指定章节（如 ["C025","C026"]），其余简报保留。',
    },
    profile: { type: 'string', enum: ['core', 'standard', 'audit'], description: '门禁档位，默认 standard。' },
    include_front_matter: { type: 'boolean', description: '也精读前言类章节（版权页/序/目录，默认跳过）。' },
    no_release: { type: 'boolean', description: '只产候选，不发版。' },
  },
  required: ['dir', 'source_id'],
}

const GATE_PARAMS = {
  type: 'object',
  properties: {
    dir: { type: 'string', description: '项目目录。' },
    source_id: { type: 'string', description: '来源编号。' },
    profile: {
      type: 'string',
      enum: ['core', 'standard', 'audit'],
      description: 'core=契约/引用/数字；standard=+并集/置信度/契约；audit=+摄取审计与能力包。',
    },
  },
  required: ['dir', 'source_id'],
}

const STATUS_PARAMS = {
  type: 'object',
  properties: {
    dir: { type: 'string', description: '项目目录。' },
    detailed: { type: 'boolean', description: '一页纸完成度报告（章节处置/置信度/薄弱点/下一步）。' },
    json: { type: 'boolean', description: '配合 detailed 输出 JSON。' },
  },
  required: ['dir'],
}

const PROJECT_PARAMS = {
  type: 'object',
  properties: {
    dir: { type: 'string', description: '项目目录。' },
    source_id: { type: 'string', description: '来源编号。' },
    only: {
      type: 'array',
      items: { type: 'string', enum: ['report', 'html', 'vault', 'pack', 'overview'] },
      description: '要生成哪些投影；省略则全部。',
    },
  },
  required: ['dir', 'source_id'],
}

const LINT_PARAMS = {
  type: 'object',
  properties: {
    dir: { type: 'string', description: '项目目录。' },
    source_id: { type: 'string', description: '来源编号。' },
    json: { type: 'boolean', description: '输出 JSON。' },
  },
  required: ['dir', 'source_id'],
}

const ASK_PARAMS = {
  type: 'object',
  properties: {
    dir: { type: 'string', description: '项目目录。' },
    source_id: { type: 'string', description: '来源编号。' },
    question: { type: 'string', description: '要问的问题（只凭资产回答，问题有歧义时先澄清）。' },
    reader: { type: 'string', description: '执行体，默认 builtin:deterministic。' },
  },
  required: ['dir', 'source_id', 'question'],
}

const TOOL_PARAMS = {
  type: 'object',
  properties: {
    name: {
      type: 'string',
      description:
        '底层工具名，如 checks / verify-refs / verify-evidence / check-leak / check-contract / report / vault / extract-pdf / finalize / revise。用 funnelread_tool_list 查全部 54 个。',
    },
    args: {
      type: 'array',
      items: { type: 'string' },
      description: '透传给该工具的原始参数（如 ["--results-dir","<dir>","--profile","audit"]）。',
    },
  },
  required: ['name'],
}

// ---------------------------------------------------------------------------
// 工具执行
// ---------------------------------------------------------------------------

async function execInit(args) {
  const argv = ['init', String(args.dir), '--title', String(args.title)]
  if (args.scope) argv.push('--scope', String(args.scope))
  const r = await runEngine(argv)
  return r.ok ? trimOutput(r) : failure('创建项目', r)
}

async function execIngest(args) {
  const argv = ['ingest', String(args.dir), String(args.book), '--source-id', String(args.source_id)]
  if (args.title) argv.push('--title', String(args.title))
  if (args.backend) argv.push('--backend', String(args.backend))
  const r = await runEngine(argv, { timeoutMs: 1800000 })
  return r.ok ? trimOutput(r) : failure('摄取', r)
}

async function execRun(args) {
  const argv = ['run', String(args.dir), '--source-id', String(args.source_id)]
  if (args.reader) argv.push('--reader', String(args.reader))
  if (args.profile) argv.push('--profile', String(args.profile))
  if (Array.isArray(args.only_chapters) && args.only_chapters.length) {
    argv.push('--only-chapters', ...args.only_chapters.map(String))
  }
  if (args.include_front_matter) argv.push('--include-front-matter')
  if (args.no_release) argv.push('--no-release')
  argv.push('--quiet')
  const r = await runEngine(argv, { timeoutMs: 3600000 })
  return r.ok ? trimOutput(r) : failure('精读', r)
}

async function execGate(args) {
  const argv = ['gate', String(args.dir), '--source-id', String(args.source_id)]
  if (args.profile) argv.push('--profile', String(args.profile))
  const r = await runEngine(argv)
  return r.ok ? trimOutput(r) : failure('门禁', r)
}

async function execStatus(args) {
  const argv = ['status', String(args.dir)]
  if (args.detailed) argv.push('--detailed')
  if (args.json) argv.push('--json')
  const r = await runEngine(argv)
  return r.ok ? trimOutput(r) : failure('体检', r)
}

async function execProject(args) {
  const argv = ['project', String(args.dir), '--source-id', String(args.source_id)]
  if (Array.isArray(args.only) && args.only.length) argv.push('--only', ...args.only.map(String))
  const r = await runEngine(argv, { timeoutMs: 1200000 })
  return r.ok ? trimOutput(r) : failure('投影', r)
}

async function execLint(args) {
  const argv = ['lint', String(args.dir), '--source-id', String(args.source_id)]
  if (args.json) argv.push('--json')
  const r = await runEngine(argv)
  return r.ok ? trimOutput(r) : failure('自查', r)
}

async function execAsk(args) {
  const argv = ['ask', String(args.dir), '--source-id', String(args.source_id), '--question', String(args.question)]
  if (args.reader) argv.push('--reader', String(args.reader))
  const r = await runEngine(argv)
  return r.ok ? trimOutput(r) : failure('问答', r)
}

async function execToolList() {
  const r = await runEngine(['tool', 'list'])
  return r.ok ? trimOutput(r, 8000) : failure('列出工具', r)
}

async function execTool(args) {
  const name = String(args?.name ?? '').trim()
  if (!name) return '请给出工具名（用 funnelread_tool_list 查看全部）。'
  const extra = Array.isArray(args?.args) ? args.args.map(String) : []
  const r = await runEngine(['tool', 'run', name, ...extra], { timeoutMs: 1800000 })
  return r.ok ? trimOutput(r) : failure(`工具 ${name} `, r)
}

// ---------------------------------------------------------------------------
// 系统提示
// ---------------------------------------------------------------------------

const SECTION_TEXT = `## FunnelRead（漏斗精读）

本机装有一套可审计的精读内核，通过工具调用。**锚点解析、证据评分、门禁判定与发布事务
全部由内置 Python 代码完成，你不得自己心算覆盖率、不得替门禁下结论、不得编造锚点。**

- \`funnelread_init\`：建个人项目（一本书 = 一个自包含目录）。
- \`funnelread_ingest\`：摄取 md/txt/html/epub/PDF → 带锚点的定界层。
- \`funnelread_run\`：读 + 合并 + 装配 + 门禁 + 发布（默认零模型基线）。
- \`funnelread_gate\`：三档门禁（core/standard/audit）。
- \`funnelread_status\`：完成度体检（哪读到什么程度、哪里薄弱、下一步）。
- \`funnelread_project\`：投影成人读产物（report/html/vault/pack）。
- \`funnelread_lint\` / \`funnelread_ask\` / \`funnelread_tool\` / \`funnelread_tool_list\`。

使用要点：

1. **先声明范围再读**：\`scope=full\` 要求 100% 有正文章节有处置；\`thematic\` 要目标章节
   100% 读、范围外逐章标未读并写理由。只读部分却称 full 会被门禁判失败。
2. **不支持则留白不引**：找不到能支持主张的锚点时，降级该主张或不写，绝不把"最像的段落"
   挂上去凑引用。
3. **照工具输出讲**：把门禁结论与体检报告翻译成当事人听得懂的话，不要重写判据、
   不要补工具没给的结论，不要把"门禁通过"说成"内容正确"。
4. **证据等级诚实**：\`engineering\` < \`independent_model\`（隔离模型交叉验证）< \`external\`
   （真人盲评）。未经真人盲评不得声称"已验证"。
5. **边界**：不提供医疗、法律、金融等个性化实操建议；只忠实概括原文并提示适用边界。
`

/** 读 SKILL.md 的 frontmatter description（CRLF 归一）。 */
export function readSkillMeta() {
  const candidates = [
    join(ENGINE_DIR, 'skills', SKILL_NAME, 'SKILL.md'),
    join(PKG_ROOT, 'skills', SKILL_NAME, 'SKILL.md'),
    join(PKG_ROOT, 'SKILL.md'),
  ]
  const path = candidates.find((p) => existsSync(p))
  if (!path) return null
  const raw = readFileSync(path, 'utf8').replace(/\r\n/g, '\n')
  const end = raw.indexOf('\n---\n', 4)
  if (!raw.startsWith('---\n') || end < 0) return { path, description: null, body: raw }
  const front = raw.slice(4, end)
  const m = /^\s*description\s*:\s*(.+?)\s*$/mu.exec(front)
  const description = m
    ? m[1].replace(/^['"]|['"]$/gu, '').replace(/^>-?\s*/u, '').trim()
    : null
  return { path, description, body: raw.slice(end + 5) }
}

// ---------------------------------------------------------------------------
// 插件主体
// ---------------------------------------------------------------------------

export function apply(ctx, config = {}) {
  const defineTool = loadDefineTool()

  /**
   * 组装一条 ToolDefinition。
   *
   * 有 `defineTool` 就用它（宿主会补默认值、校验 schema）；没有就交原始定义——
   * 两条路都带齐 ToolDefinition 必需字段（name/description/parameters/output/execute），
   * 不依赖宿主补字段，避免「少一个字段 → 整条工具不注册」。
   */
  const make = (schema, execute) => {
    const base = {
      ...schema,
      output: {
        schema: { type: 'string' },
        render: (_a, v) => [{ type: 'text', text: String(v) }],
      },
      execute,
    }
    if (!defineTool) return base
    try {
      return defineTool(base)
    } catch {
      return base
    }
  }

  const tools = [
    make(
      {
        name: 'funnelread_init',
        description: '建 FunnelRead 个人项目：一本书/一份材料 = 一个自包含目录，可整目录搬迁。',
        parameters: INIT_PARAMS,
      },
      execInit,
    ),
    make(
      {
        name: 'funnelread_ingest',
        description: '摄取材料到定界层：切章段并赋稳定锚点 Sxxx#Cxxx-Pxxxx（md/txt/html/epub 直接走；PDF 需外部二进制）。',
        parameters: INGEST_PARAMS,
      },
      execIngest,
    ),
    make(
      {
        name: 'funnelread_run',
        description: '跑完整精读链：逐章读 → 跨章合并 → 装配资产 → 门禁 → 发布。默认零模型基线，可换执行体。',
        parameters: RUN_PARAMS,
      },
      execRun,
    ),
    make(
      {
        name: 'funnelread_gate',
        description: '跑门禁：core（契约/引用/数字）| standard（+并集/置信度）| audit（+摄取审计与能力包）。返回逐项通过/失败。',
        parameters: GATE_PARAMS,
      },
      execGate,
    ),
    make(
      {
        name: 'funnelread_status',
        description: '完成度体检：读到什么程度、章节处置分布、置信度、薄弱点与下一步（--detailed 一页纸）。',
        parameters: STATUS_PARAMS,
      },
      execStatus,
    ),
    make(
      {
        name: 'funnelread_project',
        description: '投影成人读产物：report-v1 Markdown / 单文件 HTML / Obsidian vault / 能力包。',
        parameters: PROJECT_PARAMS,
      },
      execProject,
    ),
    make(
      {
        name: 'funnelread_lint',
        description: '提交前零成本自查：引用语法（含修法建议）、空字段、重复 ID、OCR 图片残留。',
        parameters: LINT_PARAMS,
      },
      execLint,
    ),
    make(
      {
        name: 'funnelread_ask',
        description: '读者验证：只凭资产回答问题；问题有歧义时先澄清而不是硬答。',
        parameters: ASK_PARAMS,
      },
      execAsk,
    ),
    make(
      {
        name: 'funnelread_tool_list',
        description: '列出底层全部工具（54 个：摄取/视觉/定界/校验/投影/治理）及其用途。',
        parameters: { type: 'object', properties: {}, required: [] },
      },
      execToolList,
    ),
    make(
      {
        name: 'funnelread_tool',
        description: '调用底层工具（checks/verify-refs/verify-evidence/check-leak/check-contract/report/vault/finalize/revise 等）。',
        parameters: TOOL_PARAMS,
      },
      execTool,
    ),
  ]

  ctx.effect(() => {
    const disposers = tools.map((t) => ctx.tools.register(t))
    return () => { for (const d of disposers) d() }
  })

  // 技能：官方 skill provider（共享 SKILL.md）
  const skills = typeof ctx.get === 'function' ? ctx.get('skills') : undefined
  const meta = readSkillMeta()
  if (skills && meta && meta.description && typeof skills.registerProvider === 'function') {
    ctx.effect(() => skills.registerProvider(() => ({
      name: PROVIDER_NAME,
      async list() {
        return [{
          name: SKILL_NAME,
          description: meta.description,
          invocation: { modelInvocable: true, userInvocable: true },
          source: 'bundled',
          provider: PROVIDER_NAME,
          rank: 600,
          path: meta.path,
          resourceBase: { kind: 'directory', path: dirname(meta.path) },
          locator: { path: meta.path },
        }]
      },
      async get(candidate) {
        return { ...candidate, content: meta.body }
      },
    })))
  }

  if (typeof ctx.systemPrompt?.section === 'function') {
    ctx.effect(() => ctx.systemPrompt.section({
      name: 'funnelread',
      order: ctx.systemPrompt.getSectionOrder?.('tools') ?? 500,
      text: SECTION_TEXT,
    }))
  }
}
