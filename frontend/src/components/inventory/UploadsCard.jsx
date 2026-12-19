import { FileSpreadsheet, FileText, Files, Image, LoaderCircle } from 'lucide-react'
import { useEffect, useState } from 'react'
import { useT } from '../../i18n'
import { formatQty, relativeTime } from '../../lib/format'
import Badge from '../ui/Badge'
import Button from '../ui/Button'
import Card from '../ui/Card'
import EmptyState from '../ui/EmptyState'
import Skeleton from '../ui/Skeleton'
import { cx } from '../ui/cx'
import { STATUS_TONE } from './uploadMeta'

const ICON_BG = { sky: 'bg-sky', marigold: 'bg-marigold', jade: 'bg-jade', chili: 'bg-chili', neutral: 'bg-surface-2' }

function fileIcon(u) {
  if (u.mime?.startsWith('image/')) return Image
  return /\.(xlsx?|csv|tsv)$/i.test(u.filename || '') ? FileSpreadsheet : FileText
}

function Details({ u }) {
  const { t, lang } = useT()
  const s = u.summary || {}
  if (u.status === 'received' || u.status === 'parsing') {
    const { done = 0, total = 0 } = s.progress || {}
    const pct = total ? Math.round((done / total) * 100) : 0
    return (
      <div className="mt-1.5 flex items-center gap-2">
        <div className="relative h-2 flex-1 overflow-hidden rounded-full border-1.5 bg-surface-2">
          <div className={cx('h-full bg-sky transition-[width] duration-500', !done && 'w-1/3 animate-pulse')} style={done ? { width: `${pct}%` } : undefined} />
        </div>
        <span className="text-[11px] font-semibold tabular-nums text-muted">
          {total > 1 ? t('inventory.files.reading', { done, total }) : t('inventory.files.readingShort')}
        </span>
      </div>
    )
  }
  if (u.status === 'failed') return <p className="mt-0.5 text-xs text-chili-strong">{t(`inventory.error.${u.error}`)}</p>
  const r = s.result
  const bits = [
    t(`inventory.kind.${u.kind}`),
    s.pages > 1 && t('inventory.files.pages', { n: s.pages }),
    s.rows != null && t('inventory.files.rows', { n: formatQty(s.rows, null, lang) }),
    u.status === 'review' && s.unclear_count > 0 && t('inventory.files.unclear', { n: s.unclear_count }),
    r?.sales != null && t('inventory.files.sales', { n: formatQty(r.sales, null, lang) }),
    r?.created != null && t('inventory.files.products', { n: r.created + r.updated }),
    r?.duplicates > 0 && t('inventory.files.duplicates', { n: r.duplicates }),
    s.auto && t('inventory.files.auto'),
  ].filter(Boolean)
  return <p className="mt-0.5 truncate text-xs text-muted">{bits.join(' · ')}</p>
}

export default function UploadsCard({ query, onReview, className }) {
  const { t, lang } = useT()
  const [now, setNow] = useState(() => Date.now())
  const list = Array.isArray(query.data) ? query.data : []

  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 30000)
    return () => clearInterval(id)
  }, [])

  return (
    <Card title={t('inventory.files.title')} icon={Files} className={className} bodyClassName="min-h-0 flex-1">
      {query.loading ? (
        <div className="flex flex-col gap-3 p-4">
          {[0, 1, 2].map((i) => (
            <Skeleton key={i} className="h-12 w-full" />
          ))}
        </div>
      ) : !list.length ? (
        <EmptyState
          icon={Files}
          compact
          title={query.error && query.error.status !== 404 ? t('common.backendDown') : t('inventory.files.emptyTitle')}
          body={query.error ? null : t('inventory.files.emptyBody')}
        />
      ) : (
        <ul className="divide-y divide-ink/10">
          {list.map((u) => {
            const Icon = fileIcon(u)
            const tone = STATUS_TONE[u.status] || 'neutral'
            const busy = u.status === 'received' || u.status === 'parsing'
            const openable = u.status === 'review' || u.status === 'confirmed'
            return (
              <li key={u.id} className={cx('flex items-start gap-3 px-4 py-3', u.status === 'review' && 'bg-marigold-soft/40')}>
                <span className={cx('mt-0.5 grid h-9 w-9 shrink-0 place-items-center rounded-control border-2', ICON_BG[tone], tone !== 'neutral' && 'text-on-fill')}>
                  <Icon aria-hidden className="h-4 w-4" strokeWidth={2.4} />
                </span>
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2">
                    {openable ? (
                      <button type="button" onClick={() => onReview(u.id)} className="min-w-0 truncate text-left text-sm font-semibold hover:underline">
                        {u.filename}
                      </button>
                    ) : (
                      <span className="min-w-0 truncate text-sm font-semibold">{u.filename}</span>
                    )}
                    <time className="ml-auto shrink-0 text-[11px] tabular-nums text-muted">{relativeTime(u.created_at, lang, now)}</time>
                  </div>
                  <Details u={u} />
                  <div className="mt-1.5 flex items-center gap-2">
                    <Badge tone={tone} icon={busy ? LoaderCircle : undefined} className={busy ? '[&>svg]:animate-spin' : undefined}>
                      {t(`inventory.status.${u.status}`)}
                    </Badge>
                    {u.status === 'review' && (
                      <Button size="sm" variant="marigold" className="ml-auto h-7" onClick={() => onReview(u.id)}>
                        {t('inventory.review')}
                      </Button>
                    )}
                  </div>
                </div>
              </li>
            )
          })}
        </ul>
      )}
    </Card>
  )
}
