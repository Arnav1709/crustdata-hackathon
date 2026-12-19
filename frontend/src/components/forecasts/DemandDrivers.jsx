import { CloudRain, Newspaper, PartyPopper, Sparkles, TrendingUp } from 'lucide-react'
import { useT } from '../../i18n'
import Badge from '../ui/Badge'
import Card from '../ui/Card'

const KIND_ICON = { weather: CloudRain, news: Newspaper, festival: PartyPopper }

// Reasons per signal over the next 7 days, from the forecast rows.
function drivers(forecast) {
  const seen = new Map()
  for (const f of forecast.slice(0, 7)) {
    for (const r of f.reasons || []) {
      const d = seen.get(r.signal_id) || { ...r, days: 0 }
      d.days += 1
      seen.set(r.signal_id, d)
    }
  }
  return [...seen.values()].sort((a, b) => b.multiplier - a.multiplier)
}

export default function DemandDrivers({ forecast, signalKinds = {}, className }) {
  const { t } = useT()
  const list = drivers(forecast)
  return (
    <Card title={t('forecasts.drivers.title')} icon={TrendingUp} className={className}>
      {!list.length ? (
        <p className="flex items-start gap-2 text-sm text-muted">
          <Sparkles aria-hidden className="mt-0.5 h-4 w-4 shrink-0" />
          {t('forecasts.drivers.none')}
        </p>
      ) : (
        <ul className="flex flex-col gap-2">
          {list.map((d) => {
            const Icon = KIND_ICON[signalKinds[d.signal_id]] || Newspaper
            return (
              <li key={d.signal_id} className="flex items-center gap-3 rounded-control border-2 bg-violet-soft px-3 py-2">
                <span className="grid h-8 w-8 shrink-0 place-items-center rounded-control border-2 bg-violet text-on-fill">
                  <Icon aria-hidden className="h-4 w-4" strokeWidth={2.4} />
                </span>
                <div className="min-w-0 flex-1">
                  <p className="truncate text-sm font-semibold">{d.text}</p>
                  <p className="text-xs text-muted">{t('forecasts.drivers.days', { n: d.days })}</p>
                </div>
                <Badge tone="violet" className="tabular-nums">{t('forecasts.drivers.boost', { x: d.multiplier })}</Badge>
              </li>
            )
          })}
        </ul>
      )}
    </Card>
  )
}
