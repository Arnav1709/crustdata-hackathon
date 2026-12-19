import { Boxes, Search } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { useEvents } from '../../hooks/useEventStream'
import { useT } from '../../i18n'
import { formatQty } from '../../lib/format'
import Card from '../ui/Card'
import EmptyState from '../ui/EmptyState'
import Skeleton from '../ui/Skeleton'
import StockBar from '../ui/StockBar'
import { cx } from '../ui/cx'
import { isLow } from './stockLevel'

const FLASH_MS = 2600
const BURST_MS = 1500 // one voice note or bill moves several products within this window
const byUrgency = (a, b) => isLow(b) - isLow(a) || (a.days_to_stockout ?? 999) - (b.days_to_stockout ?? 999) || a.name.localeCompare(b.name)
const scaleOf = (p) => Math.max(p.stock_qty, (p.reorder_point || 0) * 2.5, (p.reorder_point || 0) + (p.order_qty || 0), 1)

function DaysChip({ days }) {
  const { t } = useT()
  if (days == null) return null
  const tone = days <= 3 ? 'bg-chili-soft text-chili-strong' : days <= 7 ? 'bg-marigold-soft text-marigold-strong' : 'bg-jade-soft text-jade-strong'
  return <span className={cx('rounded-full border-1.5 px-1.5 text-[11px] font-bold tabular-nums', tone)}>{t('demo.stock.daysLeft', { n: Math.round(days) })}</span>
}

// Products from /api/products, patched in place from stock.changed so bars animate instead of reloading.
export default function StockBoard({ query, className }) {
  const { t, lang } = useT()
  const [flash, setFlash] = useState({})
  const [scale, setScale] = useState({})
  const [filter, setFilter] = useState('')
  // product_id → burst of stock.changed that last moved it; the latest burst sits at the top.
  const [touched, setTouched] = useState({})
  const burst = useRef({ at: 0, rank: 0 })
  const listRef = useRef(null)
  const { data, loading, error, setData, refetch } = query
  const list = Array.isArray(data) ? data : []

  useEvents(['stock.changed'], (e) => {
    const p = e.payload || {}
    const before = list.find((x) => x.id === p.product_id)
    if (!before) return refetch()
    setScale((sc) => ({ ...sc, [p.product_id]: sc[p.product_id] ?? scaleOf(before) }))
    setData((list) => list.map((x) => (x.id === p.product_id ? { ...x, stock_qty: p.qty_after } : x)))
    setFlash((f) => ({ ...f, [p.product_id]: { delta: p.delta, at: Date.now() } }))
    const now = Date.now()
    if (now - burst.current.at > BURST_MS) burst.current.rank += 1
    burst.current.at = now
    const rank = burst.current.rank
    setTouched((m) => ({ ...m, [p.product_id]: rank }))
    listRef.current?.scrollTo({ top: 0, behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' })
  })

  useEffect(() => {
    if (!Object.keys(flash).length) return
    const id = setTimeout(() => setFlash((f) => Object.fromEntries(Object.entries(f).filter(([, v]) => Date.now() - v.at < FLASH_MS))), FLASH_MS)
    return () => clearTimeout(id)
  }, [flash])

  const q = filter.trim().toLowerCase()
  const visible = list.filter((p) => !q || p.name.toLowerCase().includes(q)).sort((a, b) => (touched[b.id] ?? 0) - (touched[a.id] ?? 0) || byUrgency(a, b))

  return (
    <Card
      title={t('demo.stock.title')}
      icon={Boxes}
      className={className}
      bodyClassName="flex min-h-0 flex-col"
      actions={
        list.length > 6 && (
          <label className="relative">
            <span className="sr-only">{t('demo.stock.search')}</span>
            <Search aria-hidden className="pointer-events-none absolute left-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted" />
            <input
              value={filter}
              onChange={(e) => setFilter(e.target.value)}
              placeholder={t('demo.stock.search')}
              className="h-8 w-32 rounded-control border-2 bg-bg pl-7 pr-2 text-13 focus:outline-none focus-visible:ring-2 focus-visible:ring-jade sm:w-40"
            />
          </label>
        )
      }
    >
      {loading ? (
        <div className="flex flex-col gap-4 p-4">
          {[0, 1, 2, 3, 4].map((i) => (
            <Skeleton key={i} className="h-8 w-full" />
          ))}
        </div>
      ) : error || !visible.length ? (
        <EmptyState
          icon={Boxes}
          compact
          title={error && error.status !== 404 ? t('common.backendDown') : t('demo.stock.emptyTitle')}
          body={error ? null : t('demo.stock.emptyBody')}
        />
      ) : (
        <ul ref={listRef} className="relative min-h-0 flex-1 divide-y divide-ink/10 overflow-y-auto">
          {visible.map((p) => {
            const f = flash[p.id]
            const top = scale[p.id] ?? scaleOf(p)
            return (
              <li
                key={p.id}
                data-testid={`stock-row-${p.id}`}
                className={cx('grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-3 gap-y-1.5 px-4 py-2.5', f && 'animate-flash')}
              >
                <div className="flex min-w-0 items-center gap-2">
                  <span className="truncate text-sm font-semibold">{p.name}</span>
                  {f && (
                    <span
                      key={f.at}
                      className={cx(
                        'animate-pop-in rounded-full border-1.5 px-1.5 text-[11px] font-extrabold tabular-nums',
                        f.delta < 0 ? 'bg-chili text-on-fill' : 'bg-jade text-on-fill',
                      )}
                    >
                      {f.delta > 0 ? `+${formatQty(f.delta, null, lang)}` : formatQty(f.delta, null, lang)}
                    </span>
                  )}
                </div>
                <div className="flex items-center gap-2 justify-self-end">
                  <DaysChip days={p.days_to_stockout} />
                  <span className="text-sm font-bold tabular-nums">{formatQty(p.stock_qty, p.unit, lang)}</span>
                </div>
                <StockBar className="col-span-2" value={p.stock_qty} max={top} reorderPoint={p.reorder_point} label={t('demo.stock.barLabel', { name: p.name })} />
              </li>
            )
          })}
        </ul>
      )}
    </Card>
  )
}
