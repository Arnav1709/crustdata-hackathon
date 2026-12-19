import { CalendarClock, IndianRupee, Package, TriangleAlert } from 'lucide-react'
import { useT } from '../../i18n'
import { formatINR, formatQty } from '../../lib/format'
import StatCard from '../ui/StatCard'

function isLow(p) {
  if (p.days_to_stockout != null) return p.days_to_stockout <= (p.lead_time_days ?? 3) + 1
  if (p.reorder_point != null) return p.stock_qty <= p.reorder_point
  return p.stock_qty <= 0
}

export default function KpiStrip({ products, loading }) {
  const { t, lang } = useT()
  const none = !Array.isArray(products)
  const list = products || []
  const value = list.reduce((sum, p) => sum + (p.stock_qty || 0) * (p.unit_cost || 0), 0)
  const low = list.filter(isLow).length
  const expiring = list.filter((p) => (p.expiring_30d_qty || 0) > 0)
  const expiringUnits = expiring.reduce((s, p) => s + p.expiring_30d_qty, 0)
  return (
    <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
      <StatCard loading={loading} icon={Package} tone="sky" label={t('demo.kpi.products')} value={none ? '—' : formatQty(list.length, null, lang)} />
      <StatCard loading={loading} icon={IndianRupee} tone="jade" label={t('demo.kpi.stockValue')} value={none ? '—' : formatINR(value, lang, { compact: value >= 100000 })} />
      <StatCard loading={loading} icon={TriangleAlert} tone={low ? 'chili' : 'jade'} label={t('demo.kpi.lowStock')} value={none ? '—' : formatQty(low, null, lang)} hint={t('demo.kpi.lowStockHint')} />
      <StatCard
        loading={loading}
        icon={CalendarClock}
        tone={expiring.length ? 'marigold' : 'jade'}
        label={t('demo.kpi.expiring')}
        value={none ? '—' : formatQty(expiring.length, null, lang)}
        hint={t('demo.kpi.expiringHint', { n: formatQty(expiringUnits, null, lang) })}
      />
    </div>
  )
}
