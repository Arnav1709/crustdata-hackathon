import { CalendarClock, History, LineChart, Target } from 'lucide-react'
import { lazy, Suspense, useState } from 'react'
import AccuracyBadge from '../components/forecasts/AccuracyBadge'
import DemandDrivers from '../components/forecasts/DemandDrivers'
import ModelChip from '../components/forecasts/ModelChip'
import ProductList from '../components/forecasts/ProductList'
import RefreshButton from '../components/forecasts/RefreshButton'
import Card from '../components/ui/Card'
import EmptyState from '../components/ui/EmptyState'
import PageHeader from '../components/ui/PageHeader'
import Skeleton from '../components/ui/Skeleton'
import StatCard from '../components/ui/StatCard'
import { useLiveQuery } from '../hooks/useLiveQuery'
import { useT } from '../i18n'
import { formatQty } from '../lib/format'

// recharts is heavy: keep it out of the main bundle.
const ForecastChart = lazy(() => import('../components/forecasts/ForecastChart'))
const REFRESH_ON = ['forecast.updated', 'stock.changed']
const volume = (r) => r.next7?.likely || 0
// Open on the busiest product a signal is moving, else the busiest product.
const defaultPick = (rows) => {
  const moved = rows.filter((r) => r.reasons.length)
  const pool = moved.length ? moved : rows
  return pool.reduce((best, r) => (volume(r) > volume(best) ? r : best), pool[0])?.product_id
}

function Detail({ productId, summary }) {
  const { t, lang } = useT()
  const detail = useLiveQuery(`/forecasts/${productId}`, { refreshOn: REFRESH_ON })
  const signals = useLiveQuery('/signals', { params: { days: 7 }, refreshOn: ['signal.created'] })
  const kinds = Object.fromEntries((Array.isArray(signals.data) ? signals.data : []).map((s) => [s.id, s.kind]))
  const d = detail.data
  const unit = summary?.unit
  const next7 = summary?.next7

  return (
    <div className="flex min-w-0 flex-col gap-5">
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
        <StatCard
          icon={Target}
          tone="violet"
          label={t('forecasts.next7')}
          loading={!summary}
          value={next7 ? formatQty(next7.likely, unit, lang) : '—'}
          hint={next7 ? t('forecasts.range', { low: formatQty(next7.low, null, lang), high: formatQty(next7.high, null, lang) }) : null}
        />
        <StatCard
          icon={CalendarClock}
          tone={summary?.days_to_stockout != null && summary.days_to_stockout <= 7 ? 'chili' : 'jade'}
          label={t('forecasts.daysLeft')}
          loading={!summary}
          value={summary?.days_to_stockout != null ? t('forecasts.days', { n: formatQty(summary.days_to_stockout, null, lang) }) : '—'}
        />
        <StatCard
          icon={History}
          tone="sky"
          label={t('forecasts.history')}
          loading={!summary}
          value={summary?.history_days != null ? t('forecasts.historyDays', { n: summary.history_days }) : '—'}
          hint={summary?.wape != null ? `WAPE ${(summary.wape * 100).toFixed(1)}%` : null}
        />
      </div>
      <Card
        title={d ? d.product.name : t('forecasts.chart.title')}
        icon={LineChart}
        actions={
          d && (
            <>
              <AccuracyBadge pct={d.accuracy_pct} />
              <ModelChip model={d.model} />
            </>
          )
        }
      >
        {detail.loading ? (
          <Skeleton className="h-[320px] w-full" />
        ) : !d || !d.forecast.length ? (
          <EmptyState icon={LineChart} compact title={detail.error && detail.error.status !== 404 ? t('common.backendDown') : t('forecasts.emptyTitle')} body={t('forecasts.emptyBody')} />
        ) : (
          <>
            <Suspense fallback={<Skeleton className="h-[320px] w-full" />}>
              <ForecastChart detail={d} />
            </Suspense>
            {d.baseline_wape != null && (
              <p className="mt-2 text-xs text-muted">{t('forecasts.baseline', { n: Math.max(0, 100 - d.baseline_wape * 100).toFixed(1) })}</p>
            )}
          </>
        )}
      </Card>
      {d && <DemandDrivers forecast={d.forecast} signalKinds={kinds} />}
    </div>
  )
}

export default function Forecasts() {
  const { t } = useT()
  const summary = useLiveQuery('/forecasts/summary', { refreshOn: REFRESH_ON })
  const rows = Array.isArray(summary.data) ? summary.data : []
  const [picked, setPicked] = useState(null)
  const selected = rows.some((r) => r.product_id === picked) ? picked : defaultPick(rows)

  return (
    <>
      <PageHeader title={t('forecasts.title')} marker={t('forecasts.titleMarker')} subtitle={t('forecasts.subtitle')} actions={<RefreshButton />} />
      {summary.loading ? (
        <div className="grid gap-5 lg:grid-cols-[300px_minmax(0,1fr)]">
          <Skeleton className="h-[560px] w-full" />
          <Skeleton className="h-[560px] w-full" />
        </div>
      ) : !rows.length ? (
        <div className="card">
          <EmptyState icon={LineChart} title={summary.error && summary.error.status !== 404 ? t('common.backendDown') : t('forecasts.emptyTitle')} body={t('forecasts.emptyBody')} />
        </div>
      ) : (
        <div className="grid gap-5 lg:grid-cols-[300px_minmax(0,1fr)]">
          <ProductList rows={rows} selected={selected} onSelect={setPicked} className="h-[420px] lg:sticky lg:top-[4.75rem] lg:h-[calc(100vh-10.5rem)]" />
          {selected != null && <Detail key={selected} productId={selected} summary={rows.find((r) => r.product_id === selected)} />}
        </div>
      )}
    </>
  )
}
