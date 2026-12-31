'use client'

import * as React from 'react'
import { useTranslation } from 'react-i18next'
import { apiFetch, apiUrl } from '@/lib/api'

import chapterStudyFactory from './factories/chapter_study'
import extraCss from './factories/component_extra_css'

const { ChapterStudy } = chapterStudyFactory(React, { nr: apiFetch, y0: apiUrl }) as {
  ChapterStudy: React.ComponentType<{
    zh: boolean
    materialId: string
    locator: number
    navigate: (locator: number, quote?: string) => void
  }>
}

export interface ChapterStudyPanelProps {
  zh: boolean
  materialId: string
  locator: number
  onClose: () => void
  navigate: (locator: number, quote?: string) => void
}

export function ChapterStudyPanel({
  zh,
  materialId,
  locator,
  onClose,
  navigate,
}: ChapterStudyPanelProps) {
  const { t } = useTranslation()
  return (
    <div className="local-dt-scope p-3 sm:p-5">
      <style>{extraCss}</style>
      <div className="mb-3 flex items-center justify-between">
        <h2 className="text-base font-semibold">{t('Chapter study')}</h2>
        <button
          type="button"
          onClick={onClose}
          className="rounded-lg border border-border px-3 py-1 text-xs hover:bg-muted"
        >
          {t('Close')}
        </button>
      </div>
      <ChapterStudy zh={zh} materialId={materialId} locator={locator} navigate={navigate} />
    </div>
  )
}
