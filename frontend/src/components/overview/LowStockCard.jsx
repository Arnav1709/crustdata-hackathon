import { ArrowRight, PackageX } from 'lucide-react'
import { Link } from 'react-router-dom'
import { useT } from '../../i18n'
import { formatQty } from '../../lib/format'
import Card from '../ui/Card'
import EmptyState from '../ui/EmptyState'
import Skeleton from '../ui/Skeleton'
import DaysLeft from '../reorder/DaysLeft'
import FindVendorsButton from '../reorder/FindVendorsButton'
import StatusBadge from '../reorder/StatusBadge'

export default function LowStockCard({ items, loading, className }) {
  const { t, lang } = useT()
  return (
    <Card
      title={t('overview.low.title')}
      icon={PackageX}
      className={className}
      bodyClassName="flex min-h-0 flex-col"
      actions={
        <Link to="/reorder" className="flex items-center gap-1 text-13 font-semibold text-sky-strong underline-offset-2 hover:underline">
          {t('overview.low.all')}
          <ArrowRight aria-hidden className="h-3.5 w-3.5" />
        </Link>
      }
    >
      {loading ? (
        <div className="flex flex-col gap-3 p-4">
          {[0, 1, 2].map((i) => (
            <Skeleton key={i} className="h-10 w-full" />
          ))}
        </div>
      ) : !items?.length ? (
        <EmptyState icon={PackageX} compact title={t('overview.low.empty')} />
      ) : (
        <ul className="divide-y divide-ink/10">
          {items.map((p) => (
            <li key={p.product_id} className="flex flex-wrap items-center gap-x-3 gap-y-1.5 px-4 py-3">
              <div className="min-w-0 flex-1 basis-full sm:basis-0">
                <p className="truncate text-sm font-semibold">{p.name}</p>
                <p className="flex flex-wrap items-center gap-1.5 text-xs text-muted">
                  <span className="tabular-nums">{t('overview.low.left', { qty: formatQty(p.stock_qty, p.unit, lang) })}</span>
                  {p.order_qty > 0 && <span className="font-semibold text-fg tabular-nums">· {t('overview.low.order', { qty: formatQty(p.order_qty, p.unit, lang) })}</span>}
                </p>
              </div>
              <StatusBadge status={p.status} />
              <DaysLeft days={p.days_to_stockout} />
              <FindVendorsButton productId={p.product_id} variant={p.status === 'order_now' ? 'primary' : 'secondary'} />
            </li>
          ))}
        </ul>
      )}
    </Card>
  )
}
