import { Tags } from 'lucide-react'
import { useT } from '../../i18n'
import { formatINR } from '../../lib/format'
import Badge from '../ui/Badge'
import Card from '../ui/Card'
import Table from '../ui/Table'
import { cx } from '../ui/cx'

// Demo catalog prices per item; hidden when the shop has no catalog vendors.
export default function PriceList({ query, className }) {
  const { t, lang } = useT()
  const vendors = query.data?.vendors || []
  const items = query.data?.items || []
  if (!vendors.length) return null

  const columns = [
    {
      key: 'name',
      header: t('vendors.prices.item'),
      render: (row) => (
        <span className="flex flex-col">
          <span className="font-semibold leading-tight">{row.name}</span>
          <span className="text-xs text-muted">/ {row.unit}</span>
        </span>
      ),
    },
    {
      key: 'left',
      header: t('vendors.prices.left'),
      align: 'right',
      className: 'tabular-nums',
      render: (row) => (row.days_left == null ? '—' : <Badge tone={row.days_left <= 4 ? 'chili' : row.days_left <= 7 ? 'marigold' : 'neutral'}>{Math.round(row.days_left)}</Badge>),
    },
    ...vendors.map((v) => ({
      key: `v${v.id}`,
      header: (
        <span className="flex flex-col items-end normal-case tracking-normal">
          <span className="text-fg">{v.name}</span>
          <span className="font-medium">{v.lead_hours < 24 ? t('vendors.prices.lead', { h: v.lead_hours }) : t('vendors.prices.leadDays', { n: Math.ceil(v.lead_hours / 24) })}</span>
        </span>
      ),
      align: 'right',
      className: 'tabular-nums',
      render: (row) => {
        const price = row.prices[v.id]
        const cheapest = price != null && price === Math.min(...Object.values(row.prices))
        return price == null ? '—' : <span className={cx(cheapest && 'rounded-md bg-jade-soft px-1.5 py-0.5 font-bold text-jade-strong')} title={cheapest ? t('vendors.prices.cheapest') : undefined}>{formatINR(price, lang)}</span>
      },
    })),
  ]

  return (
    <Card title={t('vendors.prices.title')} icon={Tags} className={className} bodyClassName="max-h-[26rem] overflow-y-auto p-4">
      <Table columns={columns} rows={items} rowKey="product_id" caption={t('vendors.prices.title')} />
    </Card>
  )
}
