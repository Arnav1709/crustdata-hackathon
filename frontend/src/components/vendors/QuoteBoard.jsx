import { CheckCircle2, ChevronDown, CreditCard, MessageCircle, MessageSquareReply, ReceiptText, ThumbsUp, TriangleAlert, X } from 'lucide-react'
import { useState } from 'react'
import { useT } from '../../i18n'
import { api } from '../../lib/api'
import { formatINR, formatQty, isSafeHref, relativeTime } from '../../lib/format'
import Badge from '../ui/Badge'
import Button from '../ui/Button'
import Card from '../ui/Card'
import EmptyState from '../ui/EmptyState'
import Skeleton from '../ui/Skeleton'
import Table from '../ui/Table'
import { useToast } from '../ui/Toast'
import ReplyModal from './ReplyModal'
import StatusStepper from './StatusStepper'
import UpiModal from './UpiModal'

const CLOSED = new Set(['cancelled', 'expired'])
const ANSWERED = new Set(['replied', 'approved', 'ordered', 'paid'])

// Answered quotes cheapest first, then those still awaited; closed ones last.
function order(a, b) {
  const rank = (q) => (CLOSED.has(q.status) ? 2 : ANSWERED.has(q.status) && q.total != null ? 0 : 1)
  return rank(a) - rank(b) || (a.total ?? Infinity) - (b.total ?? Infinity) || a.id - b.id
}

function groupByProduct(quotes) {
  const groups = new Map()
  for (const q of quotes) {
    const g = groups.get(q.product.id) || { product: q.product, quantity: q.quantity, latest: 0, quotes: [] }
    g.quotes.push(q)
    g.latest = Math.max(g.latest, q.id)
    groups.set(q.product.id, g)
  }
  return [...groups.values()].sort((a, b) => b.latest - a.latest).map((g) => ({ ...g, quotes: g.quotes.sort(order) }))
}

export function LinkButton({ href, icon: Icon, children, tone = 'bg-jade text-on-fill' }) {
  if (!isSafeHref(href)) return null
  return (
    <a href={href} target="_blank" rel="noopener noreferrer" className={`press inline-flex h-8 items-center gap-1.5 whitespace-nowrap rounded-control border-2 px-3 text-13 font-semibold shadow-hard-sm ${tone}`}>
      <Icon aria-hidden className="h-4 w-4" strokeWidth={2.4} />
      {children}
    </a>
  )
}

function Actions({ q, busy, act, onReply, onPay }) {
  const { t } = useT()
  const is = (s) => q.status === s
  return (
    <div className="flex flex-wrap justify-end gap-1.5">
      {(is('sent') || is('drafted')) && <LinkButton href={q.wa_link} icon={MessageCircle}>{t('vendors.quotes.ask')}</LinkButton>}
      {(is('sent') || is('drafted') || is('replied')) && (
        <Button size="sm" icon={MessageSquareReply} onClick={() => onReply(q)}>
          {t('vendors.quotes.addReply')}
        </Button>
      )}
      {is('replied') && q.price_per_unit != null && (
        <Button size="sm" variant="marigold" icon={ThumbsUp} loading={busy === `${q.id}:approve`} onClick={() => act(q, 'approve')}>
          {t('vendors.quotes.approve')}
        </Button>
      )}
      {is('approved') && (
        <>
          <Button size="sm" variant="primary" icon={CheckCircle2} loading={busy === `${q.id}:confirm`} onClick={() => act(q, 'confirm')}>
            {t('vendors.quotes.confirm')}
          </Button>
          <Button size="sm" variant="ghost" icon={X} loading={busy === `${q.id}:cancel`} onClick={() => act(q, 'cancel')}>
            {t('vendors.quotes.cancel')}
          </Button>
        </>
      )}
      {is('ordered') && (
        <>
          <LinkButton href={q.wa_link} icon={MessageCircle} tone="bg-surface text-fg">{t('vendors.quotes.sendOrder')}</LinkButton>
          <Button size="sm" variant="violet" icon={CreditCard} disabled={!q.total} onClick={() => onPay(q)}>
            {t('vendors.quotes.pay')}
          </Button>
        </>
      )}
      {is('paid') && <Badge tone="jade" icon={CheckCircle2}>{t('vendors.quotes.done')}</Badge>}
    </div>
  )
}

function ProductQuotes({ group, busy, act, onReply, onPay }) {
  const { t, lang } = useT()
  const [showClosed, setShowClosed] = useState(false)
  const closed = group.quotes.filter((q) => CLOSED.has(q.status))
  const rows = showClosed ? group.quotes : group.quotes.filter((q) => !CLOSED.has(q.status))
  const answered = group.quotes.filter((q) => ANSWERED.has(q.status) && q.total != null)
  const best = answered.length > 1 ? Math.min(...answered.map((q) => q.total)) : null
  const awaiting = group.quotes.filter((q) => q.status === 'sent' || q.status === 'drafted').length
  const unit = group.product.unit

  const columns = [
    {
      key: 'vendor',
      header: t('vendors.quotes.vendor'),
      render: (q) => (
        <div className="flex min-w-0 flex-col gap-1.5">
          <p className="flex flex-wrap items-center gap-1.5 font-semibold leading-tight">
            {q.vendor.name}
            {best != null && q.total === best && <Badge tone="jade">{t('vendors.quotes.best')}</Badge>}
          </p>
          <StatusStepper status={q.status} />
          <p className="truncate text-xs text-muted">
            {[q.vendor.contact_name, relativeTime(q.replied_at || q.created_at, lang)].filter(Boolean).join(' · ')}
          </p>
        </div>
      ),
    },
    { key: 'price', header: t('vendors.quotes.price'), align: 'right', className: 'tabular-nums', render: (q) => (q.price_per_unit != null ? formatINR(q.price_per_unit, lang) : '—') },
    {
      key: 'total',
      header: t('vendors.quotes.total'),
      align: 'right',
      className: 'tabular-nums font-semibold',
      render: (q) => (
        <span className="flex flex-col items-end gap-1">
          {q.total != null ? formatINR(q.total, lang) : '—'}
          {q.stated_total != null && (
            <Badge tone="chili" icon={TriangleAlert} title={t('vendors.quotes.statedHint')}>
              {t('vendors.quotes.stated', { amount: formatINR(q.stated_total, lang) })}
            </Badge>
          )}
        </span>
      ),
    },
    {
      key: 'delivery',
      header: t('vendors.quotes.delivery'),
      render: (q) =>
        q.delivery_days == null ? (
          '—'
        ) : (
          <span className="flex flex-col items-start gap-1 whitespace-nowrap">
            <span className="tabular-nums">{t('vendors.quotes.days', { n: q.delivery_days })}</span>
            {q.late && (
              <Badge tone="chili" icon={TriangleAlert} title={t('vendors.quotes.lateHint')}>
                {t('vendors.quotes.late')}
              </Badge>
            )}
          </span>
        ),
    },
    { key: 'actions', header: '', align: 'right', render: (q) => <Actions q={q} busy={busy} act={act} onReply={onReply} onPay={onPay} /> },
  ]

  return (
    <section className="flex flex-col gap-2">
      <header className="flex flex-wrap items-center gap-2 px-1">
        <h3 className="text-lg font-bold">{group.product.name}</h3>
        <Badge tone="sky">{formatQty(group.quantity, unit, lang)}</Badge>
        {awaiting > 0 && <Badge tone="marigold">{t('vendors.quotes.awaiting', { n: awaiting })}</Badge>}
        <span className="flex-1" />
        {closed.length > 0 && (
          <Button size="sm" variant="ghost" icon={ChevronDown} onClick={() => setShowClosed((v) => !v)}>
            {showClosed ? t('vendors.quotes.hideClosed') : t('vendors.quotes.closed', { n: closed.length })}
          </Button>
        )}
      </header>
      <Table columns={columns} rows={rows} caption={group.product.name} />
    </section>
  )
}

export default function QuoteBoard({ query, className }) {
  const { t } = useT()
  const toast = useToast()
  const [busy, setBusy] = useState(null)
  const [replyTo, setReplyTo] = useState(null)
  const [payId, setPayId] = useState(null)
  const quotes = Array.isArray(query.data) ? query.data : []
  const groups = groupByProduct(quotes)
  const paying = quotes.find((q) => q.id === payId) || null

  const act = async (q, action) => {
    setBusy(`${q.id}:${action}`)
    try {
      await api.post(`/quotes/${q.id}/action`, { action })
      query.refetch()
    } catch (err) {
      toast({ title: t('vendors.quotes.failed'), body: err.status ? err.message : t('common.backendDown'), tone: 'chili' })
    } finally {
      setBusy(null)
    }
  }

  return (
    <Card title={t('vendors.quotes.title')} icon={ReceiptText} className={className} bodyClassName="flex flex-col gap-6 p-4">
      {query.loading ? (
        <Skeleton className="h-48 w-full" />
      ) : !groups.length ? (
        <EmptyState icon={ReceiptText} title={query.error && query.error.status !== 404 ? t('common.backendDown') : t('vendors.quotes.empty')} body={t('vendors.quotes.emptyBody')} />
      ) : (
        groups.map((g) => <ProductQuotes key={g.product.id} group={g} busy={busy} act={act} onReply={setReplyTo} onPay={(q) => setPayId(q.id)} />)
      )}
      <ReplyModal key={`reply-${replyTo?.id}`} quote={replyTo} onClose={() => setReplyTo(null)} onSaved={query.refetch} />
      <UpiModal key={`pay-${payId}`} quote={paying} onClose={() => setPayId(null)} onChanged={query.refetch} />
    </Card>
  )
}
