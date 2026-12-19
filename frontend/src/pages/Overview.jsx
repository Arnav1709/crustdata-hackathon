import { CalendarClock, IndianRupee, Package, TriangleAlert } from 'lucide-react'
import RefreshButton from '../components/forecasts/RefreshButton'
import AccuracyCard from '../components/overview/AccuracyCard'
import LowStockCard from '../components/overview/LowStockCard'
import OpenQuotes from '../components/overview/OpenQuotes'
import SignalsToday from '../components/overview/SignalsToday'
import EmptyState from '../components/ui/EmptyState'
import PageHeader from '../components/ui/PageHeader'
import StatCard from '../components/ui/StatCard'
import { useLiveQuery } from '../hooks/useLiveQuery'
import { useT } from '../i18n'
import { formatINR, formatQty } from '../lib/format'

export default function Overview() {
  const { t, lang } = useT()
  const q = useLiveQuery('/overview', { refreshOn: ['forecast.updated', 'stock.changed', 'product.created'] })
  const d = q.data
  const none = !d
  return (
    <>
      <PageHeader title={t('overview.title')} marker={t('overview.titleMarker')} subtitle={t('overview.subtitle')} actions={<RefreshButton />} />
      {q.error && (
        <div className="card mb-5">
          <EmptyState icon={Package} compact title={q.error.status === 404 ? t('settings.noShop') : t('common.backendDown')} />
        </div>
      )}
      <div className="mb-5 grid grid-cols-2 gap-3 lg:grid-cols-4">
        <StatCard loading={q.loading} icon={Package} tone="sky" label={t('overview.kpi.products')} value={none ? '—' : formatQty(d.products, null, lang)} />
        <StatCard
          loading={q.loading}
          icon={IndianRupee}
          tone="jade"
          label={t('overview.kpi.stockValue')}
          value={none ? '—' : formatINR(d.stock_value, lang, { compact: d.stock_value >= 100000 })}
          hint={t('overview.kpi.stockValueHint')}
        />
        <StatCard
          loading={q.loading}
          icon={TriangleAlert}
          tone={d?.low_stock_count ? 'chili' : 'jade'}
          label={t('overview.kpi.low')}
          value={none ? '—' : formatQty(d.low_stock_count, null, lang)}
          hint={t('overview.kpi.lowHint')}
        />
        <StatCard
          loading={q.loading}
          icon={CalendarClock}
          tone={d?.expiring_30d.count ? 'marigold' : 'jade'}
          label={t('overview.kpi.expiring')}
          value={none ? '—' : formatQty(d.expiring_30d.count, null, lang)}
          hint={none ? null : t('overview.kpi.expiringHint', { qty: formatQty(d.expiring_30d.qty, null, lang), value: formatINR(d.expiring_30d.value, lang) })}
        />
      </div>
      <div className="grid grid-cols-1 gap-5 xl:grid-cols-[minmax(0,1.35fr)_minmax(0,1fr)]">
        <LowStockCard items={d?.low_stock} loading={q.loading} />
        <AccuracyCard data={d} loading={q.loading} />
        <SignalsToday />
        <OpenQuotes />
      </div>
    </>
  )
}
