'use client'

import * as React from 'react'
import Link from 'next/link'
import { useTranslation } from 'react-i18next'
import { apiFetch, apiUrl } from '@/lib/api'

type Hit = { page: number; snippet: string }
type BookResult = { id: string; title: string; count: number; hits: Hit[] }

export function OriginalBookSearch() {
  const { t } = useTranslation()
  const [query, setQuery] = React.useState('')
  const [books, setBooks] = React.useState<BookResult[] | null>(null)
  const [loading, setLoading] = React.useState(false)
  const [error, setError] = React.useState('')

  const search = React.useCallback(async () => {
    const q = query.trim()
    if (!q) {
      setError(t('Enter a keyword to search.'))
      return
    }
    setLoading(true)
    setError('')
    try {
      const params = new URLSearchParams({ q, limit: '5' })
      const res = await apiFetch(apiUrl(`/api/books/page-search?${params.toString()}`), {
        cache: 'no-store',
      })
      if (!res.ok) {
        setError(t('Search failed, please try again.'))
        return
      }
      const data = await res.json()
      setBooks(data.books ?? [])
    } catch {
      setError(t('Search failed, please try again.'))
    } finally {
      setLoading(false)
    }
  }, [query, t])

  return (
    <div className="mx-auto w-full max-w-5xl px-4 py-6">
      <h1 className="text-xl font-semibold">{t('Search original book pages')}</h1>
      <p className="mt-1 text-sm text-muted-foreground">
        {t('Search original pages by keyword and jump straight to the matching PDF page.')}
      </p>
      <form
        className="mt-4 flex flex-wrap gap-2"
        onSubmit={e => {
          e.preventDefault()
          void search()
        }}
      >
        <input
          value={query}
          onChange={e => setQuery(e.target.value)}
          placeholder={t('Search original book text, e.g. inverse matrix')}
          className="min-w-[220px] flex-1 rounded-xl border border-border bg-background px-3 py-2 text-sm outline-none focus:border-ring"
        />
        <button
          type="submit"
          disabled={loading}
          className="rounded-xl bg-primary px-5 py-2 text-sm font-medium text-primary-foreground disabled:opacity-50"
        >
          {loading ? t('Searching…') : t('Search')}
        </button>
      </form>
      {error && (
        <p role="alert" className="mt-3 text-sm text-rose-500">
          {error}
        </p>
      )}
      {books && (
        <div className="mt-5 space-y-4">
          {books.length === 0 && !loading && (
            <p className="text-sm text-muted-foreground">{t('No pages matched that keyword.')}</p>
          )}
          {books.map(book => (
            <section key={book.id} className="rounded-2xl border border-border p-4">
              <div className="flex items-center justify-between gap-3">
                <h2 className="font-medium">{book.title}</h2>
                <span className="text-xs text-muted-foreground">
                  {book.count} {t('pages matched')}
                </span>
              </div>
              <ul className="mt-3 space-y-2">
                {book.hits.map(hit => {
                  const pageId = `pg_${String(hit.page).padStart(4, '0')}`
                  const href = `/learning/books/${encodeURIComponent(book.id)}/pages/${pageId}`
                  return (
                    <li key={`${book.id}-${hit.page}`}>
                      <Link
                        href={href}
                        className="block rounded-xl bg-muted/40 p-3 text-sm hover:bg-muted"
                      >
                        <div className="mb-1 font-medium text-primary">
                          {t('PDF page')} {hit.page}
                        </div>
                        <div className="line-clamp-3 text-muted-foreground">{hit.snippet}</div>
                      </Link>
                    </li>
                  )
                })}
              </ul>
            </section>
          ))}
        </div>
      )}
    </div>
  )
}
