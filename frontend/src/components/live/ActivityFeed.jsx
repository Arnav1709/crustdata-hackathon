import { Activity } from 'lucide-react'
import { useEffect, useState } from 'react'
import { useEvents } from '../../hooks/useEventStream'
import { useLiveQuery } from '../../hooks/useLiveQuery'
import { useT } from '../../i18n'
import { relativeTime } from '../../lib/format'
import Card from '../ui/Card'
import EmptyState from '../ui/EmptyState'
import Skeleton from '../ui/Skeleton'
import { cx } from '../ui/cx'
import { buttonLabels } from '../chat/useChat'
import { describeEvent } from './eventMeta'

const ICON_BG = { jade: 'bg-jade', chili: 'bg-chili', marigold: 'bg-marigold', violet: 'bg-violet', sky: 'bg-sky', neutral: 'bg-surface-2' }
const MAX = 80

export default function ActivityFeed({ className }) {
  const { t, lang } = useT()
  const history = useLiveQuery('/events', { params: { limit: 40 } })
  const [live, setLive] = useState([])
  const [now, setNow] = useState(() => Date.now())

  useEvents(null, (e) => setLive((list) => [{ ...e, fresh: true }, ...list].slice(0, MAX)))

  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 30000)
    return () => clearInterval(id)
  }, [])

  const seen = new Set()
  const events = [...live, ...(Array.isArray(history.data) ? history.data : history.data?.events || [])]
    .filter((e) => e?.id != null && !seen.has(e.id) && seen.add(e.id))
    .sort((a, b) => b.id - a.id)
    .slice(0, MAX)
  const labels = buttonLabels(events)

  return (
    <Card title={t('demo.feed.title')} icon={Activity} className={className} bodyClassName="flex min-h-0 flex-col">
      {history.loading && !events.length ? (
        <div className="flex flex-col gap-3 p-4">
          {[0, 1, 2, 3].map((i) => (
            <Skeleton key={i} className="h-7 w-full" />
          ))}
        </div>
      ) : !events.length ? (
        <EmptyState icon={Activity} compact title={t('demo.feed.emptyTitle')} body={t('demo.feed.emptyBody')} />
      ) : (
        <ol className="min-h-0 flex-1 overflow-y-auto px-2 py-2" aria-live="polite" aria-relevant="additions">
          {events.map((e) => {
            const { icon: Icon, tone, text } = describeEvent(e, t, labels)
            return (
              <li key={e.id} className={cx('flex items-start gap-2.5 rounded-control px-2 py-1.5', e.fresh && 'animate-pop-in')}>
                <span className={cx('mt-0.5 grid h-6 w-6 shrink-0 place-items-center rounded-md border-1.5', ICON_BG[tone] || ICON_BG.neutral, tone !== 'neutral' && 'text-on-fill')}>
                  <Icon aria-hidden className="h-3.5 w-3.5" strokeWidth={2.5} />
                </span>
                <p className="min-w-0 flex-1 text-13 leading-snug">
                  <span className="line-clamp-2 break-words">{text}</span>
                  <span className="font-mono text-[10px] text-muted">{e.type}</span>
                </p>
                <time className="shrink-0 pt-0.5 text-[11px] tabular-nums text-muted">{relativeTime(e.created_at, lang, now)}</time>
              </li>
            )
          })}
        </ol>
      )}
    </Card>
  )
}
