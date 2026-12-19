import { Coins, Loader2, Search, Sparkles } from 'lucide-react'
import { useState } from 'react'
import { useEvents } from '../../hooks/useEventStream'
import { useT } from '../../i18n'
import { api } from '../../lib/api'
import { formatLatency, formatQty } from '../../lib/format'
import Badge from '../ui/Badge'
import Button from '../ui/Button'
import Card from '../ui/Card'
import { useToast } from '../ui/Toast'

export const input = 'h-10 w-full rounded-control border-2 bg-bg px-3 text-sm focus:outline-none focus-visible:ring-2 focus-visible:ring-jade'

// Most urgent first: products closest to running out.
function byUrgency(products) {
  return [...(products || [])].sort((a, b) => (a.days_to_stockout ?? 1e9) - (b.days_to_stockout ?? 1e9) || a.name.localeCompare(b.name))
}

function SearchStatus({ run, products }) {
  const { t, lang } = useT()
  if (!run) return null
  const name = products.find((p) => p.id === run.product_id)?.name
  if (run.status !== 'done') {
    return (
      <p role="status" className="flex animate-fade-in items-center gap-2 text-sm font-semibold">
        <Loader2 aria-hidden className="h-4 w-4 animate-spin" strokeWidth={2.6} />
        {t('vendors.find.searching')}
        {name && <span className="text-muted">· {name}</span>}
        {run.found > 0 && <Badge tone="jade">{t('vendors.find.found', { n: run.found })}</Badge>}
      </p>
    )
  }
  return (
    <p role="status" className="flex flex-wrap animate-pop-in items-center gap-2 text-sm font-semibold">
      <Sparkles aria-hidden className="h-4 w-4 text-jade-strong" strokeWidth={2.6} />
      {t('vendors.find.done', { n: formatQty(run.count ?? 0, null, lang), s: formatLatency(run.ms) ?? '—' })}
      {name && <span className="text-muted">· {name}</span>}
      {run.source === 'cache' && <Badge tone="sky">{t('vendors.find.cached')}</Badge>}
      {run.source === 'demo' && <Badge tone="violet">{t('vendors.find.demo')}</Badge>}
      <Badge icon={Coins} tone={run.credits ? 'marigold' : 'jade'}>
        {run.credits ? t('vendors.find.credits', { n: run.credits }) : t('vendors.find.noCredits')}
      </Badge>
    </p>
  )
}

export default function FindVendors({ products, loading }) {
  const { t, lang } = useT()
  const toast = useToast()
  const list = byUrgency(products)
  const [picked, setPicked] = useState('')
  const [qty, setQty] = useState('')
  const [busy, setBusy] = useState(false)
  const [run, setRun] = useState(null)
  const productId = picked || (list[0] ? String(list[0].id) : '')

  useEvents(['vendor.search'], ({ payload: p }) => {
    setRun((r) => {
      if (p.status === 'started') return { product_id: p.product_id, status: 'started', found: 0 }
      if (p.status === 'found') return { ...(r || {}), product_id: p.product_id, status: r?.status === 'done' ? 'done' : 'started', found: (r?.found || 0) + 1 }
      return { ...p, found: r?.found || 0 }
    })
  })

  const submit = async (e) => {
    e.preventDefault()
    setBusy(true)
    try {
      const res = await api.post('/vendors/search', { product_id: Number(productId), quantity: qty ? Number(qty) : null })
      toast({ title: res?.status === 'running' ? t('vendors.find.running') : t('vendors.find.queued'), tone: 'sky' })
    } catch (err) {
      toast({ title: t('vendors.find.failed'), body: err.status ? err.message : t('common.backendDown'), tone: 'chili' })
    } finally {
      setBusy(false)
    }
  }

  return (
    <Card title={t('vendors.find.title')} icon={Search} bodyClassName="flex flex-col gap-3 p-4">
      <form onSubmit={submit} className="grid items-end gap-3 sm:grid-cols-[minmax(0,1fr)_8rem_auto]">
        <label className="flex flex-col gap-1 text-sm">
          <span className="font-semibold">{t('vendors.find.product')}</span>
          <select className={input} value={productId} onChange={(e) => setPicked(e.target.value)} disabled={loading || !list.length}>
            {!list.length && <option value="">{t('vendors.find.noProducts')}</option>}
            {list.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
                {p.days_to_stockout != null ? ` · ${t('vendors.find.left', { n: formatQty(p.days_to_stockout, null, lang) })}` : ''}
              </option>
            ))}
          </select>
        </label>
        <label className="flex flex-col gap-1 text-sm">
          <span className="font-semibold">{t('vendors.find.quantity')}</span>
          <input className={input} type="number" min="1" step="any" inputMode="decimal" value={qty} onChange={(e) => setQty(e.target.value)} placeholder={list.find((p) => String(p.id) === productId)?.order_qty ?? '—'} />
        </label>
        <Button type="submit" variant="primary" icon={Search} loading={busy} disabled={!productId}>
          {t('vendors.find.button')}
        </Button>
      </form>
      <SearchStatus run={run} products={list} />
    </Card>
  )
}
