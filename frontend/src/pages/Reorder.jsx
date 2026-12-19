import { CalendarClock, Clock, IndianRupee, Info, ShoppingCart } from 'lucide-react'
import { useState } from 'react'
import RefreshButton from '../components/forecasts/RefreshButton'
import ReorderTable from '../components/reorder/ReorderTable'
import EmptyState from '../components/ui/EmptyState'
import PageHeader from '../components/ui/PageHeader'
import Skeleton from '../components/ui/Skeleton'
import StatCard from '../components/ui/StatCard'
import Tabs from '../components/ui/Tabs'
import { useLiveQuery } from '../hooks/useLiveQuery'
import { useT } from '../i18n'
import { formatINR, formatQty } from '../lib/format'

const TABS = ['all', 'order_now', 'soon', 'ok']

export default function Reorder() {
  const { t, lang } = useT()
  const query = useLiveQuery('/reorder', { refreshOn: ['forecast.updated', 'stock.changed', 'quote.updated'] })
  const [tab, setTab] = useState('all')
  const rows = Array.isArray(query.data) ? query.data : []
  const count = (s) => rows.filter((r) => r.status === s).length
  const value = rows.reduce((sum, r) => sum + (r.order_value || 0), 0)
  const expiring = rows.reduce((sum, r) => sum + (r.expiring_qty || 0), 0)
  const visible = tab === 'all' ? rows : rows.filter((r) => r.status === tab)

  return (
    <>
      <PageHeader title={t('reorder.title')} marker={t('reorder.titleMarker')} subtitle={t('reorder.subtitle')} actions={<RefreshButton />} />
      <div className="mb-5 grid grid-cols-2 gap-3 lg:grid-cols-4">
        <StatCard loading={query.loading} icon={ShoppingCart} tone={count('order_now') ? 'chili' : 'jade'} label={t('reorder.kpi.orderNow')} value={formatQty(count('order_now'), null, lang)} />
        <StatCard loading={query.loading} icon={Clock} tone="marigold" label={t('reorder.kpi.soon')} value={formatQty(count('soon'), null, lang)} />
        <StatCard loading={query.loading} icon={IndianRupee} tone="jade" label={t('reorder.kpi.value')} value={formatINR(value, lang)} hint={t('reorder.kpi.valueHint')} />
        <StatCard loading={query.loading} icon={CalendarClock} tone={expiring ? 'marigold' : 'jade'} label={t('reorder.kpi.expiring')} value={formatQty(expiring, null, lang)} hint={t('reorder.kpi.expiringHint')} />
      </div>
      <div className="mb-3 flex flex-wrap items-center gap-3">
        <Tabs
          label={t('reorder.tabsLabel')}
          value={tab}
          onChange={setTab}
          tabs={TABS.map((id) => ({ id, label: id === 'all' ? `${t('reorder.tabs.all')} · ${rows.length}` : `${t(`reorder.tabs.${id}`)} · ${count(id)}` }))}
        />
        <p className="flex min-w-0 flex-1 items-start gap-1.5 text-xs text-muted">
          <Info aria-hidden className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          {t('reorder.explain')}
        </p>
      </div>
      {query.loading ? (
        <Skeleton className="h-96 w-full" />
      ) : !rows.length ? (
        <div className="card">
          <EmptyState icon={ShoppingCart} title={query.error && query.error.status !== 404 ? t('common.backendDown') : t('reorder.emptyTitle')} body={t('reorder.emptyBody')} />
        </div>
      ) : (
        <ReorderTable rows={visible} empty={<EmptyState icon={ShoppingCart} compact title={t('reorder.emptyFilter')} />} />
      )}
    </>
  )
}
