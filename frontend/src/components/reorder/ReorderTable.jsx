import { Truck } from 'lucide-react'
import { useT } from '../../i18n'
import { formatINR, formatQty } from '../../lib/format'
import StockBar from '../ui/StockBar'
import Table from '../ui/Table'
import DaysLeft from './DaysLeft'
import FindVendorsButton from './FindVendorsButton'
import StatusBadge from './StatusBadge'

export default function ReorderTable({ rows, empty }) {
  const { t, lang } = useT()
  const columns = [
    {
      key: 'name',
      header: t('reorder.col.product'),
      render: (r) => (
        <div className="flex max-w-[10rem] flex-col gap-0.5 sm:max-w-[15rem]">
          <span className="truncate font-semibold">{r.name}</span>
          <span className="flex min-w-0 items-center gap-1 text-xs text-muted">
            <Truck aria-hidden className="h-3 w-3 shrink-0" />
            <span className="truncate">{r.supplier ? t('reorder.supplier', { name: r.supplier.name }) : t('reorder.noSupplier')}</span>
          </span>
        </div>
      ),
    },
    { key: 'status', header: t('reorder.col.status'), render: (r) => <StatusBadge status={r.status} /> },
    {
      key: 'stock',
      header: t('reorder.col.stock'),
      className: 'min-w-[11rem]',
      render: (r) => {
        const usable = r.usable_qty ?? r.stock_qty
        const top = Math.max(usable, r.order_up_to || 0, (r.reorder_point || 0) * 1.5, 1)
        return (
          <div className="flex flex-col gap-1">
            <b className="whitespace-nowrap tabular-nums">{formatQty(usable, r.unit, lang)}</b>
            <StockBar value={usable} max={top} reorderPoint={r.reorder_point} label={t('reorder.barLabel', { name: r.name })} />
            {r.expiring_qty > 0 && <span className="whitespace-nowrap text-[11px] font-semibold text-chili-strong">{t('reorder.expiring', { n: formatQty(r.expiring_qty, null, lang) })}</span>}
          </div>
        )
      },
    },
    { key: 'days', header: t('reorder.col.days'), align: 'center', render: (r) => <DaysLeft days={r.days_to_stockout} leadTime={r.lead_time_days} /> },
    {
      key: 'lead',
      header: t('reorder.col.lead'),
      align: 'right',
      className: 'tabular-nums whitespace-nowrap',
      render: (r) => (
        <div className="flex flex-col items-end">
          <span>{t('reorder.leadDays', { n: r.lead_time_days })}</span>
          <span className="text-xs text-muted">{t('reorder.reviewDays', { n: r.review_period_days })}</span>
        </div>
      ),
    },
    {
      key: 'rop',
      header: t('reorder.col.rop'),
      align: 'right',
      className: 'tabular-nums whitespace-nowrap',
      render: (r) => (
        <div className="flex flex-col items-end">
          <span>{formatQty(r.reorder_point, null, lang)}</span>
          {r.safety_stock > 0 && <span className="text-xs text-muted">{t('reorder.safetyIncl', { n: formatQty(r.safety_stock, null, lang) })}</span>}
        </div>
      ),
    },
    {
      key: 'order',
      header: t('reorder.col.order'),
      align: 'right',
      render: (r) =>
        r.order_qty > 0 ? (
          <div className="flex flex-col items-end whitespace-nowrap">
            <b className="font-display text-base tabular-nums">{formatQty(r.order_qty, r.unit, lang)}</b>
            {r.order_value != null && <span className="text-xs text-muted tabular-nums">{formatINR(r.order_value, lang)}</span>}
          </div>
        ) : (
          <span className="text-muted">—</span>
        ),
    },
    {
      key: 'action',
      header: <span className="sr-only">{t('reorder.findVendors')}</span>,
      align: 'right',
      render: (r) => r.status !== 'ok' && <FindVendorsButton productId={r.product_id} variant={r.status === 'order_now' ? 'primary' : 'secondary'} />,
    },
  ]
  return <Table columns={columns} rows={rows} rowKey="product_id" empty={empty} caption={t('reorder.title')} />
}
