'use client'

import * as React from 'react'
import Link from 'next/link'
import { useTranslation } from 'react-i18next'
import {
  GraduationCap,
  Headphones,
  BookOpen,
  CalendarDays,
  NotebookText,
  RotateCcw,
  ChevronRight,
  ListChecks,
  ClipboardList,
} from 'lucide-react'

import { apiFetch, apiUrl } from '@/lib/api'
import { useLearningIndex } from '@/hooks/useLearningIndex'
import { allLearningActivity } from '@/lib/learning-dashboard'

import studyHomeFactory from './factories/study_home'
import studyMathFactory from './factories/study_math'
import studyEnglishFactory from './factories/study_english'
import studyRecordsFactory from './factories/study_records'
import studySubjectsFactory from './factories/study_subjects'
import studyHomeCss from './factories/study_home_css'
import studyRecordsCss from './factories/study_records_css'

const api = { nr: apiFetch, y0: apiUrl }
const icons = {
  study: GraduationCap,
  listen: Headphones,
  book: BookOpen,
  calendar: CalendarDays,
  notes: NotebookText,
  review: RotateCcw,
  right: ChevronRight,
  tasks: ListChecks,
}

const MathPanel = studyMathFactory(React)
const EnglishPanel = studyEnglishFactory(React)
const StudyDashboard = studyHomeFactory(
  React,
  api,
  icons,
  MathPanel,
  EnglishPanel,
  studyHomeCss
) as React.ComponentType<{ children?: React.ReactNode }>

const subjectsHelper = studySubjectsFactory(React, api)
const RecordsView = studyRecordsFactory(
  React,
  api,
  studyRecordsCss,
  subjectsHelper
) as React.ComponentType<{
  rows: unknown[]
  sources: unknown
  iconFor: (kind: string) => { icon: React.ComponentType<{ size?: number; className?: string }> }
  translate: (s: string) => string
}>

const KIND_ICONS: Record<string, React.ComponentType<{ size?: number; className?: string }>> = {
  books: BookOpen,
  mastery: GraduationCap,
  reading: NotebookText,
  watching: Headphones,
  practice: RotateCcw,
  session: NotebookText,
}

function iconFor(kind: string) {
  return { icon: KIND_ICONS[kind] ?? ClipboardList }
}

function PersonalStudyRecords() {
  const { t } = useTranslation()
  const { sources } = useLearningIndex(true)
  const rows = React.useMemo(() => allLearningActivity(sources), [sources])
  return (
    <RecordsView
      rows={rows as unknown[]}
      sources={sources}
      iconFor={iconFor}
      translate={(s: string) => t(s)}
    />
  )
}

export function PersonalStudyPage() {
  const { t } = useTranslation()
  return (
    <div className="mx-auto w-full max-w-6xl px-3 py-3 sm:px-6 sm:py-5">
      <div className="mb-2 flex flex-wrap items-center justify-end gap-2 text-xs text-muted-foreground">
        <Link
          href="/learning/page-search"
          className="rounded-lg border border-border px-2.5 py-1 hover:bg-muted"
        >
          {t('Search original book pages')}
        </Link>
        <Link
          href="/learning/native"
          className="rounded-lg border border-border px-2.5 py-1 hover:bg-muted"
        >
          {t('DeepTutor learning space')}
          <span aria-hidden> ↗</span>
        </Link>
      </div>
      <StudyDashboard>
        <PersonalStudyRecords />
      </StudyDashboard>
    </div>
  )
}
