import { CreditCard, MessageCircle, PackageCheck, Truck } from 'lucide-react'
import { useState } from 'react'
import { useT } from '../../i18n'
import { api } from '../../lib/api'
import { formatDate, formatINR, formatQty, parseTs, relativeTime } from '../../lib/format'
import Badge from '../ui/Badge'
import Button from '../ui/Button'
import Card from '../ui/Card'
import EmptyState from '../ui/EmptyState'
import Skeleton from '../ui/Skeleton'
import Table from '../ui/Table'
import { useToast } from '../ui/Toast'
import { LinkButton } from './QuoteBoard'

const STATE_TONE = { approved: 'marigold', ordered: 'sky', paid: 'violet', delivered: 'jade' }
const ETA_FORMAT = { weekday: 'short', day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' }

export default function OrdersCard({ query, className }) {
  const { t, lang } = useT()
  const toast = useToast()
  const [busy, setBusy] = useState(null)
  const all = Array.isArray(query.data) ? query.data : []
  // Orders: placed ones, plus approved catalog orders waiting on the pay page.
  const rows = all.filter((q) => ['ordered', 'paid', 'delivered'].includes(q.status) || (q.status === 'approved' && q.pay_url))

  const received = async (q) => {
    setBusy(q.id)
    try {
      await api.post(`/quotes/${q.id}/action`, { action: 'delivered' })
      toast({ title: t('vendors.orders.receivedToast'), body: `${q.product.name} +${formatQty(q.quantity, q.product.unit, lang)}`, tone: 'jade' })
      query.refetch()
    } catch (err) {
      toast({ title: t('vendors.quotes.failed'), body: err.status ? err.message : t('common.backendDown'), tone: 'chili' })
    } finally {
      setBusy(null)
    }
  }

  const columns = [
    {
      key: 'item',
      header: t('vendors.orders.item'),
      render: (q) => (
        <div className="min-w-0">
          <p className="whitespace-nowrap font-semibold leading-tight">{q.product.name}</p>
          <p className="whitespace-nowrap text-xs tabular-nums text-muted">
            {formatQty(q.quantity, q.product.unit, lang)} × {formatINR(q.price_per_unit, lang)}
          </p>
          <p className="whitespace-nowrap text-xs text-muted">{[q.vendor.name, q.vendor.contact_name].filter(Boolean).join(' · ')}</p>
        </div>
      ),
    },
    { key: 'amount', header: t('vendors.orders.amount'), align: 'right', className: 'tabular-nums font-semibold', render: (q) => formatINR(q.total, lang) },
    {
      key: 'eta',
      header: `${t('vendors.orders.status')} · ${t('vendors.orders.eta')}`,
      render: (q) => {
        const eta = parseTs(q.eta)
        const late = eta && q.status !== 'delivered' && q.status !== 'approved' && eta.getTime() < Date.now()
        return (
          <span className="flex flex-col items-start gap-1 whitespace-nowrap">
            <Badge tone={late ? 'chili' : STATE_TONE[q.status]}>
              {t(`vendors.orders.state.${q.status}`)}
              {late && ` · ${t('vendors.orders.late')}`}
            </Badge>
            <span className="flex items-center gap-1 tabular-nums">
              <Truck aria-hidden className="h-3.5 w-3.5" strokeWidth={2.4} />
              {formatDate(eta, lang, ETA_FORMAT)}
            </span>
            {eta && q.status !== 'delivered' && <span className="text-xs text-muted">{relativeTime(eta, lang)}</span>}
          </span>
        )
      },
    },
    {
      key: 'actions',
      header: '',
      align: 'right',
      render: (q) => (
        <div className="flex flex-wrap justify-end gap-1.5">
          {q.status === 'approved' && (
            <LinkButton href={q.pay_url} icon={CreditCard} tone="bg-violet text-on-fill">
              {t('vendors.orders.pay')}
            </LinkButton>
          )}
          {q.status !== 'delivered' && (
            <LinkButton href={q.wa_link} icon={MessageCircle} tone="bg-surface text-fg">
              {t('vendors.orders.whatsapp')}
            </LinkButton>
          )}
          {(q.status === 'ordered' || q.status === 'paid') && (
            <Button size="sm" variant="primary" icon={PackageCheck} loading={busy === q.id} onClick={() => received(q)}>
              {t('vendors.orders.received')}
            </Button>
          )}
        </div>
      ),
    },
  ]

  return (
    <Card title={t('vendors.orders.title')} icon={Truck} className={className} actions={rows.length > 0 && <Badge>{rows.length}</Badge>} bodyClassName="p-4">
      {query.loading ? (
        <Skeleton className="h-32 w-full" />
      ) : !rows.length ? (
        <EmptyState icon={Truck} compact title={t('vendors.orders.empty')} body={t('vendors.orders.emptyBody')} />
      ) : (
        <Table columns={columns} rows={rows} caption={t('vendors.orders.title')} />
      )}
    </Card>
  )
}
