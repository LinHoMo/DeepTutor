'use client'

import * as React from 'react'

import MarkdownRenderer from '@/components/common/MarkdownRenderer'
import { apiFetch, apiUrl } from '@/lib/api'
import { loadPdfjs, pdfjsCMapUrl, pdfjsWasmUrl } from '@/lib/pdfjs-loader'

import bookOriginalFactory from './factories/book_original'
import extraCss from './factories/component_extra_css'

const api = { nr: apiFetch, y0: apiUrl }
const loadPdfAdapter = async () => {
  const pdfjs = await loadPdfjs()
  return {
    Iy: async () => pdfjs,
    Ok: () => pdfjsCMapUrl(),
    vg: () => pdfjsWasmUrl(),
  }
}

const OriginalBlock = bookOriginalFactory(React, api, loadPdfAdapter) as React.ComponentType<{
  block: { metadata: Record<string, unknown>; payload?: Record<string, unknown> }
  zh: boolean
  Markdown: React.ComponentType<{ content: string; variant?: string }>
}>

function MarkdownAdapter({ content }: { content: string; variant?: string }) {
  return <MarkdownRenderer content={content} variant="prose" />
}

export function BookOriginalBlock({ block, zh }: { block: Record<string, any>; zh: boolean }) {
  return (
    <div className="local-dt-scope">
      <style>{extraCss}</style>
      <OriginalBlock block={block as any} zh={zh} Markdown={MarkdownAdapter} />
    </div>
  )
}
