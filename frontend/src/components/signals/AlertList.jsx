import { Bell, Hourglass, TriangleAlert } from 'lucide-react'
import { useEffect, useState } from 'react'
import { useT } from '../../i18n'
import { relativeTime, stripHtml } from '../../lib/format'
import EmptyState from '../ui/EmptyState'
import { cx } from '../ui/cx'
import { FILL } from './signalMeta'

const KIND = {
  stockout: { icon: TriangleAlert, tone: 'chili' },
  expiry: { icon: Hourglass, tone: 'marigold' },
  morning: { icon: Bell, tone: 'sky' },
}

export default function AlertList({ alerts, freshIds }) {
  const { t, lang } = useT()
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 30000)
    return () => clearInterval(id)
  }, [])

  if (!alerts.length) return <EmptyState icon={Bell} compact body={t('signals.alertsEmpty')} />
  return (
    <ol className="flex flex-col gap-2" aria-live="polite">
      {alerts.map((a) => {
        const { icon: Icon, tone } = KIND[a.kind] || KIND.morning
        return (
          <li key={a.id} className={cx('flex gap-2.5 rounded-control border-2 bg-surface-2 p-2.5', freshIds.has(a.id) && 'animate-pop-in')}>
            <span className={cx('mt-0.5 grid h-7 w-7 shrink-0 place-items-center rounded-md border-1.5 text-on-fill', FILL[tone])}>
              <Icon aria-hidden className="h-4 w-4" strokeWidth={2.5} />
            </span>
            <div className="min-w-0 flex-1">
              <p className="flex items-center justify-between gap-2 text-xs">
                <span className="font-bold uppercase tracking-wide text-muted">{t(`signals.alertKind.${a.kind}`)}</span>
                <time className="tabular-nums text-muted">{relativeTime(a.created_at, lang, now)}</time>
              </p>
              <p className="mt-0.5 line-clamp-4 whitespace-pre-line break-words text-13 leading-snug">{stripHtml(a.text)}</p>
            </div>
          </li>
        )
      })}
    </ol>
  )
}
