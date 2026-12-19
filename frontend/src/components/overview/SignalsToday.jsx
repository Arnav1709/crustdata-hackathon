import { CloudRain, CloudSun, ExternalLink, Newspaper, PartyPopper } from 'lucide-react'
import { useLiveQuery } from '../../hooks/useLiveQuery'
import { useT } from '../../i18n'
import { isSafeHref } from '../../lib/format'
import Badge from '../ui/Badge'
import Card from '../ui/Card'
import EmptyState from '../ui/EmptyState'
import Skeleton from '../ui/Skeleton'

const KIND_ICON = { weather: CloudRain, news: Newspaper, festival: PartyPopper }

export default function SignalsToday({ className }) {
  const { t } = useT()
  const q = useLiveQuery('/signals', { params: { days: 1 }, refreshOn: ['signal.created'] })
  const list = Array.isArray(q.data) ? q.data : []
  return (
    <Card title={t('overview.signals.title')} icon={CloudSun} className={className}>
      {q.loading ? (
        <Skeleton className="h-20 w-full" />
      ) : q.error || !list.length ? (
        <EmptyState icon={CloudSun} compact title={q.error?.status === 404 ? t('overview.signals.off') : q.error ? t('common.backendDown') : t('overview.signals.empty')} />
      ) : (
        <ul className="flex flex-col gap-2">
          {list.map((s) => {
            const Icon = KIND_ICON[s.kind] || Newspaper
            const names = (s.affected_products || []).slice(0, 3).map((p) => p.name)
            return (
              <li key={s.id} className="flex items-start gap-3 rounded-control border-2 bg-violet-soft px-3 py-2">
                <span className="mt-0.5 grid h-8 w-8 shrink-0 place-items-center rounded-control border-2 bg-violet text-on-fill">
                  <Icon aria-hidden className="h-4 w-4" strokeWidth={2.4} />
                </span>
                <div className="min-w-0 flex-1">
                  <p className="flex items-center gap-1.5 text-sm font-semibold">
                    <span className="truncate">{s.title}</span>
                    {isSafeHref(s.source_url) && (
                      <a href={s.source_url} target="_blank" rel="noopener noreferrer" className="shrink-0 text-muted hover:text-fg" aria-label={s.title}>
                        <ExternalLink aria-hidden className="h-3.5 w-3.5" />
                      </a>
                    )}
                  </p>
                  {names.length > 0 && <p className="truncate text-xs text-muted">{t('overview.signals.affects', { names: names.join(', ') })}</p>}
                </div>
                <Badge tone="violet" className="tabular-nums">×{s.multiplier}</Badge>
              </li>
            )
          })}
        </ul>
      )}
    </Card>
  )
}
