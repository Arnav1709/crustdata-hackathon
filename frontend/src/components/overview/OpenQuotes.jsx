import { MessageCircle, ReceiptText } from 'lucide-react'
import { useLiveQuery } from '../../hooks/useLiveQuery'
import { useT } from '../../i18n'
import { formatQty, isSafeHref, relativeTime } from '../../lib/format'
import Card from '../ui/Card'
import EmptyState from '../ui/EmptyState'
import Skeleton from '../ui/Skeleton'

export default function OpenQuotes({ className }) {
  const { t, lang } = useT()
  const q = useLiveQuery('/quotes', { params: { status: 'sent' }, refreshOn: ['quote.updated'] })
  const list = Array.isArray(q.data) ? q.data : []
  return (
    <Card title={t('overview.quotes.title')} icon={ReceiptText} className={className} bodyClassName="flex min-h-0 flex-col">
      {q.loading ? (
        <Skeleton className="m-4 h-20" />
      ) : q.error || !list.length ? (
        <EmptyState icon={ReceiptText} compact title={q.error?.status === 404 ? t('overview.quotes.off') : q.error ? t('common.backendDown') : t('overview.quotes.empty')} />
      ) : (
        <ul className="divide-y divide-ink/10">
          {list.slice(0, 6).map((x) => (
            <li key={x.id} className="flex items-center gap-3 px-4 py-2.5">
              <div className="min-w-0 flex-1">
                <p className="truncate text-sm font-semibold">{x.product?.name}</p>
                <p className="truncate text-xs text-muted">
                  {x.vendor?.name} · {t('overview.quotes.qty', { qty: formatQty(x.quantity, null, lang) })} · {relativeTime(x.created_at, lang)}
                </p>
              </div>
              {isSafeHref(x.wa_link) && (
                <a
                  href={x.wa_link}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="press flex h-8 shrink-0 items-center gap-1.5 rounded-control border-2 bg-jade px-3 text-13 font-semibold text-on-fill shadow-hard-sm"
                >
                  <MessageCircle aria-hidden className="h-3.5 w-3.5" />
                  {t('overview.quotes.reply')}
                </a>
              )}
            </li>
          ))}
        </ul>
      )}
    </Card>
  )
}
