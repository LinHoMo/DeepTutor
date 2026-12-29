// Local DSH links use the shared source. The build entry point only checks it.
import assert from 'node:assert/strict'
import { existsSync } from 'node:fs'
import { join } from 'node:path'
import { enginePackageDir, readSkillMeta } from '../src/index.js'

const entry = join(enginePackageDir(), '__main__.py')
assert.ok(existsSync(entry), entry)
const skill = readSkillMeta()
assert.ok(skill?.description && skill.body, '缺少共享技能正文或说明')
console.log('[ok] 共享精读内核', entry)
console.log('[ok] 共享技能', skill.path)
