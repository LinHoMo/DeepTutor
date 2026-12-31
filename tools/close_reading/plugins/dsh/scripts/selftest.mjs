// Exercise the registered tools against one disposable project. No API key required.
import assert from 'node:assert/strict'
import { existsSync, mkdtempSync, readFileSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import { apply, engineRoot, resolvePython, runEngine } from '../src/index.js'

const tools = new Map()
const dispose = []
let provider
let section
apply({
  effect(register) { dispose.push(register()) },
  tools: {
    register(tool) {
      assert.ok(!tools.has(tool.name), tool.name)
      tools.set(tool.name, tool)
      return () => tools.delete(tool.name)
    },
  },
  get(name) {
    assert.equal(name, 'skills')
    return { registerProvider(factory) { provider = factory() } }
  },
  systemPrompt: { section(value) { section = value } },
})
assert.equal(tools.size, 10)
assert.equal(section.name, 'funnelread')
const [skill] = await provider.list()
assert.equal(skill.path, join(engineRoot(), 'skills', 'funnelread', 'SKILL.md'))
assert.ok(skill.description && (await provider.get(skill)).content)
assert.equal(skill.resourceBase.path, dirname(skill.path))
assert.ok(existsSync(join(skill.resourceBase.path, 'references', 'output-schema.json')))
console.log('[ok] 10 个工具、技能与系统提示', skill.path)

async function invoke(name, args, expected) {
  const output = await tools.get('funnelread_' + name).execute(args)
  assert.match(output, expected)
  console.log('[ok]', name)
  return output
}

const help = await runEngine(['--help'])
assert.ok(help.ok, help.stderr)
console.log('[ok] Python', resolvePython().cmd)
const list = await invoke('tool_list', {}, /extract-pdf/u)
assert.equal(list.match(/^  [a-z0-9-]+ /gmu)?.length, 54)
await invoke('tool', { name: 'checks', args: ['--help'] }, /--results-dir/u)
if (!process.argv.includes('--no-e2e')) {
  const temp = mkdtempSync(join(tmpdir(), 'funnelread-'))
  const dir = join(temp, '样本 project')
  const book = join(engineRoot(), 'tests', 'fixtures', 'plain-text', 'book.md')
  const source = { dir, source_id: 'S900' }
  try {
    await invoke('init', { dir, title: '精读自检' }, /精读自检/u)
    await invoke('ingest', { ...source, book }, /"chapters": 3/u)
    await invoke('run', source, /release=v1/u)
    await invoke('gate', { ...source, profile: 'standard' }, /\[ok\] ref_exists/u)
    await invoke('status', { dir, detailed: true }, /S900/u)
    await invoke('lint', source, /\[ok\]/u)
    const answer = await invoke('ask', { ...source, question: '主动寻找反证有什么作用？' }, /S900#C003/u)
    assert.ok(JSON.parse(answer).used_arguments.length)
    await invoke('project', { ...source, only: ['report', 'html'] }, /\[ok\] html/u)
    for (const file of ['report.md', 'report.html']) {
      const path = join(dir, 'projections', source.source_id, file)
      assert.match(readFileSync(path, 'utf8'), /主动寻找反证/u)
    }
  } finally {
    rmSync(temp, { recursive: true, force: true })
  }
}
for (const cleanup of dispose.reverse()) cleanup?.()
assert.equal(tools.size, 0)
console.log('全部通过')
