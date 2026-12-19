import { Boxes, Search } from 'lucide-react'
import { useEffect, useState } from 'react'
import { useEvents } from '../../hooks/useEventStream'
import { useT } from '../../i18n'
import { formatDate, formatINR, formatQty } from '../../lib/format'
import Badge from '../ui/Badge'
import Card from '../ui/Card'
import EmptyState from '../ui/EmptyState'
import Skeleton from '../ui/Skeleton'
import StockBar from '../ui/StockBar'
import Table from '../ui/Table'
import Tabs from '../ui/Tabs'
import { cx } from '../ui/cx'

const FLASH_MS = 2600
const DAY_MS = 86400000

function isLow(p) {
  if (p.days_to_stockout != null) return p.days_to_stockout <= (p.lead_time_days ?? 3) + 1
  if (p.reorder_point != null) return p.stock_qty <= p.reorder_point
  return p.stock_qty <= 0
}

const isExpiring = (p) => (p.expiring_30d_qty || 0) > 0
const scaleOf = (p) => Math.max(p.stock_qty, (p.reorder_point || 0) * 2.5, (p.reorder_point || 0) + (p.order_qty || 0), 1)

function DaysChip({ p }) {
  const { t } = useT()
  if (p.stock_qty <= 0) return <Badge tone="chili">{t('inventory.products.out')}</Badge>
  if (p.days_to_stockout == null) return <span className="text-muted">—</span>
  const days = Math.round(p.days_to_stockout)
  const tone = isLow(p) ? 'chili' : days <= 14 ? 'marigold' : 'jade'
  return <Badge tone={tone} className="tabular-nums">{t('inventory.products.daysLeft', { n: days })}</Badge>
}

function ExpiryChip({ p, now }) {
  const { t, lang } = useT()
  if (!p.nearest_expiry) return <span className="text-muted">—</span>
  const days = (new Date(p.nearest_expiry).getTime() - now) / DAY_MS
  const tone = days <= 30 ? 'chili' : days <= 90 ? 'marigold' : 'neutral'
  return (
    <div className="flex flex-col items-start gap-0.5">
      <Badge tone={tone} className="tabular-nums">{formatDate(p.nearest_expiry, lang, { month: 'short', year: 'numeric' })}</Badge>
      {isExpiring(p) && <span className="text-[11px] font-semibold text-chili-strong">{t('inventory.products.expiringUnits', { n: formatQty(p.expiring_30d_qty, null, lang) })}</span>}
    </div>
  )
}

export default function ProductsTable({ query, className }) {
  const { t, lang } = useT()
  const [filter, setFilter] = useState('all')
  const [category, setCategory] = useState('')
  const [search, setSearch] = useState('')
  const [flash, setFlash] = useState({})
  const [now] = useState(() => Date.now())
  const list = Array.isArray(query.data) ? query.data : []

  useEvents(['stock.changed'], (e) => {
    const p = e.payload || {}
    query.setData((rows) => (Array.isArray(rows) ? rows.map((x) => (x.id === p.product_id ? { ...x, stock_qty: p.qty_after } : x)) : rows))
    setFlash((f) => ({ ...f, [p.product_id]: Date.now() }))
  })

  useEffect(() => {
    if (!Object.keys(flash).length) return
    const id = setTimeout(() => setFlash((f) => Object.fromEntries(Object.entries(f).filter(([, at]) => Date.now() - at < FLASH_MS))), FLASH_MS)
    return () => clearTimeout(id)
  }, [flash])

  const categories = [...new Set(list.map((p) => p.category))].sort()
  const q = search.trim().toLowerCase()
  const rows = list.filter(
    (p) =>
      (!q || p.name.toLowerCase().includes(q)) &&
      (!category || p.category === category) &&
      (filter === 'all' || (filter === 'low' ? isLow(p) : isExpiring(p))),
  )

  const columns = [
    {
      key: 'name',
      header: t('inventory.products.col.product'),
      render: (p) => (
        <div className="flex min-w-0 flex-col items-start gap-0.5">
          <span className="font-semibold">{p.name}</span>
          <span className="text-xs text-muted">{t(`inventory.cat.${p.category}`)}</span>
        </div>
      ),
    },
    {
      key: 'stock',
      header: t('inventory.products.col.stock'),
      className: 'w-[13rem]',
      render: (p) => (
        <div className="flex flex-col gap-1">
          <span key={flash[p.id]} className={cx('self-start rounded px-0.5 text-sm font-bold tabular-nums', flash[p.id] && 'animate-flash')}>
            {formatQty(p.stock_qty, p.unit, lang)}
          </span>
          <StockBar value={p.stock_qty} max={scaleOf(p)} reorderPoint={p.reorder_point} label={t('inventory.products.barLabel', { name: p.name })} />
        </div>
      ),
    },
    { key: 'days', header: t('inventory.products.col.days'), render: (p) => <DaysChip p={p} /> },
    { key: 'expiry', header: t('inventory.products.col.expiry'), render: (p) => <ExpiryChip p={p} now={now} /> },
    { key: 'cost', header: t('inventory.products.col.cost'), align: 'right', className: 'tabular-nums', render: (p) => formatINR(p.unit_cost, lang) },
    { key: 'price', header: t('inventory.products.col.price'), align: 'right', className: 'tabular-nums', render: (p) => formatINR(p.sell_price, lang) },
    {
      key: 'value',
      header: t('inventory.products.col.value'),
      align: 'right',
      className: 'font-semibold tabular-nums',
      render: (p) => (p.unit_cost == null ? '—' : formatINR(p.stock_qty * p.unit_cost, lang)),
    },
  ]

  const tabs = [
    { id: 'all', label: t('inventory.products.all') },
    { id: 'low', label: `${t('inventory.products.low')} · ${list.filter(isLow).length}` },
    { id: 'expiring', label: `${t('inventory.products.expiring')} · ${list.filter(isExpiring).length}` },
  ]
  const control = 'h-9 rounded-control border-2 bg-bg text-13 focus:outline-none focus-visible:ring-2 focus-visible:ring-jade'

  return (
    <Card
      title={t('inventory.products.title')}
      icon={Boxes}
      className={className}
      bodyClassName="flex flex-col gap-3 p-4"
      actions={list.length > 0 && <span className="text-xs font-semibold text-muted tabular-nums">{t('inventory.products.count', { n: rows.length, total: list.length })}</span>}
    >
      <div className="flex flex-wrap items-center gap-2" role="group" aria-label={t('inventory.products.filters')}>
        <label className="relative min-w-[12rem] flex-1">
          <span className="sr-only">{t('inventory.products.search')}</span>
          <Search aria-hidden className="pointer-events-none absolute left-2.5 top-1/2 h-4 w-4 -translate-y-1/2 text-muted" />
          <input value={search} onChange={(e) => setSearch(e.target.value)} placeholder={t('inventory.products.search')} className={cx(control, 'w-full pl-8 pr-2')} />
        </label>
        <Tabs tabs={tabs} value={filter} onChange={setFilter} label={t('inventory.products.filters')} />
        <label>
          <span className="sr-only">{t('inventory.products.category')}</span>
          <select value={category} onChange={(e) => setCategory(e.target.value)} className={cx(control, 'px-2')}>
            <option value="">{t('inventory.products.allCategories')}</option>
            {categories.map((c) => (
              <option key={c} value={c}>
                {t(`inventory.cat.${c}`)}
              </option>
            ))}
          </select>
        </label>
      </div>
      {query.loading ? (
        <div className="flex flex-col gap-3">
          {[0, 1, 2, 3, 4, 5].map((i) => (
            <Skeleton key={i} className="h-10 w-full" />
          ))}
        </div>
      ) : (
        <Table
          columns={columns}
          rows={rows}
          caption={t('inventory.products.title')}
          className="shadow-none"
          empty={
            <EmptyState
              icon={Boxes}
              compact
              title={query.error && query.error.status !== 404 ? t('common.backendDown') : list.length ? t('inventory.products.noMatch') : t('inventory.products.emptyTitle')}
              body={!query.error && !list.length ? t('inventory.products.emptyBody') : null}
            />
          }
        />
      )}
    </Card>
  )
}
