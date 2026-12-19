import { Target } from 'lucide-react'
import { useT } from '../../i18n'
import { relativeTime } from '../../lib/format'
import Card from '../ui/Card'
import Skeleton from '../ui/Skeleton'
import { cx } from '../ui/cx'
import ModelChip from '../forecasts/ModelChip'

const MIX_BG = { holt_winters: 'bg-violet', seasonal_naive: 'bg-sky', weekday_level: 'bg-jade', ensemble: 'bg-chili', moving_avg: 'bg-ink/25', category_profile: 'bg-marigold' }

function Meter({ label, pct, className }) {
  return (
    <div className="flex items-center gap-3 text-13">
      <span className="w-40 shrink-0 truncate font-semibold">{label}</span>
      <span className="relative h-3 flex-1 overflow-hidden rounded-full border-2 bg-surface-2">
        <span className={cx('block h-full rounded-full border-r-2 transition-[width] duration-700', className)} style={{ width: `${Math.min(100, pct || 0)}%` }} />
      </span>
      <b className="w-12 text-right tabular-nums">{pct == null ? '—' : `${pct.toFixed(1)}%`}</b>
    </div>
  )
}

export default function AccuracyCard({ data, loading, className }) {
  const { t, lang } = useT()
  const pct = data?.accuracy_pct
  const base = data?.baseline_accuracy_pct
  const mix = Object.entries(data?.model_mix || {}).sort((a, b) => b[1] - a[1])
  const total = mix.reduce((s, [, n]) => s + n, 0)
  const diff = pct != null && base != null ? pct - base : null
  return (
    <Card title={t('overview.accuracy.title')} icon={Target} className={className} bodyClassName="flex flex-col gap-4 p-4">
      {loading ? (
        <Skeleton className="h-40 w-full" />
      ) : pct == null ? (
        <p className="text-sm text-muted">{t('overview.accuracy.none')}</p>
      ) : (
        <>
          <div className="flex flex-wrap items-end gap-x-3 gap-y-1">
            <p className="font-display text-5xl font-extrabold leading-none tabular-nums">
              {pct.toFixed(1)}
              <span className="text-2xl">%</span>
            </p>
            <p className="pb-1 text-sm font-semibold">{t('overview.accuracy.value')}</p>
            {diff != null && (
              <span className={cx('mb-1 rounded-full border-1.5 px-2 py-0.5 text-xs font-bold tabular-nums', diff >= 0 ? 'bg-jade-soft text-jade-strong' : 'bg-chili-soft text-chili-strong')}>
                {diff >= 0 ? t('overview.accuracy.better', { n: diff.toFixed(1) }) : t('overview.accuracy.worse', { n: (-diff).toFixed(1) })}
              </span>
            )}
          </div>
          <div className="flex flex-col gap-2">
            <Meter label="StockSense" pct={pct} className="bg-jade" />
            <Meter label={t('forecasts.model.moving_avg')} pct={base} className="bg-ink/30" />
          </div>
          <p className="text-xs text-muted">{t('overview.accuracy.explain')}</p>
          {total > 0 && (
            <div>
              <p className="mb-1.5 text-xs font-bold uppercase tracking-wide text-muted">{t('overview.accuracy.mix')}</p>
              <div className="mb-2 flex h-3 overflow-hidden rounded-full border-2">
                {mix.map(([m, n]) => (
                  <span key={m} className={cx('h-full border-r-2 last:border-r-0', MIX_BG[m] || 'bg-surface-2')} style={{ width: `${(n / total) * 100}%` }} />
                ))}
              </div>
              <ul className="flex flex-wrap gap-1.5">
                {mix.map(([m, n]) => (
                  <li key={m} className="flex items-center gap-1">
                    <ModelChip model={m} />
                    <span className="text-xs font-bold tabular-nums">{n}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
          {data.last_forecast_at && <p className="text-xs text-muted">{t('overview.accuracy.updated', { when: relativeTime(data.last_forecast_at, lang) })}</p>}
        </>
      )}
    </Card>
  )
}
