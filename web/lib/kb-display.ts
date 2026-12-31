// Display labels never replace a resource ID, file name, or route parameter.
export interface KbLabelLike {
  name: string
  display_name?: string | null
  metadata?: Record<string, any> | null
}

export function kbDisplayName(kb: KbLabelLike | null | undefined, fallback = ''): string {
  if (!kb) return fallback
  const metaLabel = kb.metadata?.display_name
  if (typeof kb.display_name === 'string' && kb.display_name.trim()) return kb.display_name
  if (typeof metaLabel === 'string' && metaLabel.trim()) return metaLabel
  return kb.name || fallback
}

export function kbOriginLabel(
  label: string | null | undefined,
  zh?: boolean
): string | null | undefined {
  if (!label) return label
  const isZh =
    zh ?? (typeof document !== 'undefined' && document.documentElement.lang.startsWith('zh'))
  if (!isZh) return label
  switch (label) {
    case 'Account library':
      return '账户资源库'
    case 'Admin workspace':
      return '管理员工作区'
    case 'Created by you':
      return '我创建的'
    case 'Assigned by admin':
      return '管理员分配'
    default:
      return label
  }
}

export function kbMatches(kb: KbLabelLike, query: string): boolean {
  const normalize = (text: string) =>
    (text || '')
      .normalize('NFKC')
      .toLowerCase()
      .replace(/数(?:学)?[一1](?![0-9])/g, '数学一')
  const text = normalize([kbDisplayName(kb), kb.name, kb.metadata?.description ?? ''].join(' '))
  return normalize(query.trim())
    .split(/\s+/)
    .filter(Boolean)
    .every(term => text.includes(term))
}
