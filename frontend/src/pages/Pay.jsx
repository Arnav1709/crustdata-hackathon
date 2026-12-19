import { CheckCircle2, CircleAlert, IndianRupee, Loader2, Store, Truck } from 'lucide-react'
import { useCallback, useEffect, useRef, useState } from 'react'
import { useParams } from 'react-router-dom'
import Button from '../components/ui/Button'
import { useT } from '../i18n'
import { api } from '../lib/api'
import { formatINR, formatQty, isSafeHref } from '../lib/format'

const DONE = new Set(['paid', 'delivered'])

function Shell({ children }) {
  return (
    <main className="min-h-dvh bg-bg px-4 py-6 text-fg">
      <div className="mx-auto flex w-full max-w-sm flex-col gap-4">
        <p className="font-display text-lg font-extrabold">
          Stock<span className="marker">Sense</span>
        </p>
        {children}
      </div>
    </main>
  )
}

function Status({ icon: Icon, tone, title, body }) {
  return (
    <div className="card flex animate-pop-in flex-col items-center gap-3 p-6 text-center">
      <span className={`grid h-14 w-14 place-items-center rounded-full border-2 shadow-hard-sm ${tone}`}>
        <Icon aria-hidden className="h-7 w-7" strokeWidth={2.4} />
      </span>
      <h1 className="text-2xl font-extrabold">{title}</h1>
      {body && <p className="text-sm text-muted">{body}</p>}
    </div>
  )
}

export default function Pay() {
  const { token } = useParams()
  const { t, lang, setLang } = useT()
  const [order, setOrder] = useState(null)
  const [error, setError] = useState(null)
  const [confirming, setConfirming] = useState(false)
  const launched = useRef(false)

  useEffect(() => {
    api
      .get(`/pay/${token}`)
      .then((data) => {
        setOrder(data)
        // A shopkeeper's phone has no saved choice: show the page in the shop's language.
        if (!localStorage.getItem('ss.lang') && data.language) setLang(data.language)
      })
      .catch(setError)
  }, [token, setLang])

  const confirm = useCallback(async () => {
    setConfirming(true)
    try {
      setOrder(await api.post(`/pay/${token}/confirm`))
    } catch (err) {
      setError(err)
    } finally {
      setConfirming(false)
    }
  }, [token])

  // Demo: no UPI callback, so coming back from the UPI app counts as paid.
  useEffect(() => {
    const onVisible = () => {
      if (document.visibilityState === 'visible' && launched.current) {
        launched.current = false
        confirm()
      }
    }
    document.addEventListener('visibilitychange', onVisible)
    return () => document.removeEventListener('visibilitychange', onVisible)
  }, [confirm])

  if (error) {
    const missing = error.status === 404
    return (
      <Shell>
        <Status icon={CircleAlert} tone="bg-chili text-on-fill" title={missing ? t('vendors.payPage.notFound') : t('vendors.payPage.failed')} body={missing ? t('vendors.payPage.notFoundBody') : error.message} />
      </Shell>
    )
  }
  if (!order) {
    return (
      <Shell>
        <div className="card grid h-64 place-items-center">
          <Loader2 aria-label={t('vendors.payPage.loading')} className="h-8 w-8 animate-spin" />
        </div>
      </Shell>
    )
  }

  const paid = DONE.has(order.status)
  const cancelled = order.status === 'cancelled' || order.status === 'expired'
  return (
    <Shell>
      {paid && <Status icon={CheckCircle2} tone="bg-jade text-on-fill" title={t('vendors.payPage.paidTitle')} body={t('vendors.payPage.paidBody', { vendor: order.vendor.name })} />}
      {cancelled && <Status icon={CircleAlert} tone="bg-surface-2" title={t('vendors.payPage.cancelled')} body={t('vendors.payPage.cancelledBody')} />}

      <section className="card flex flex-col">
        <header className="flex items-center gap-3 border-b-2 px-4 py-3">
          <span className="grid h-10 w-10 shrink-0 place-items-center rounded-control border-2 bg-marigold-soft">
            <Store aria-hidden className="h-5 w-5" strokeWidth={2.4} />
          </span>
          <div className="min-w-0 flex-1">
            <p className="truncate font-display text-lg font-bold leading-tight">{order.vendor.name}</p>
            <p className="truncate text-13 text-muted">{[order.vendor.contact_name, order.vendor.city].filter(Boolean).join(' · ')}</p>
          </div>
          <span className="font-mono text-xs text-muted">{order.ref}</span>
        </header>
        <ul className="flex flex-col gap-2 px-4 py-3">
          {order.items.map((item) => (
            <li key={item.name} className="flex items-baseline gap-2">
              <span className="min-w-0 flex-1">
                <span className="block truncate font-semibold">{item.name}</span>
                <span className="text-13 tabular-nums text-muted">
                  {formatQty(item.quantity, item.unit, lang)} × {formatINR(item.price_per_unit, lang)}
                </span>
              </span>
              <span className="font-semibold tabular-nums">{formatINR(item.total, lang)}</span>
            </li>
          ))}
        </ul>
        <div className="flex items-center justify-between border-t-2 px-4 py-3">
          <span className="font-semibold">{t('vendors.payPage.amount')}</span>
          <span className="font-display text-3xl font-extrabold tabular-nums">{formatINR(order.amount, lang)}</span>
        </div>
        <p className="flex items-center gap-2 border-t-2 bg-sky-soft px-4 py-3 text-sm font-semibold text-sky-strong">
          <Truck aria-hidden className="h-4 w-4 shrink-0" strokeWidth={2.4} />
          {t(paid ? 'vendors.payPage.arrives' : 'vendors.payPage.arrivesIfPaid', { when: order.eta_text })}
        </p>
      </section>

      {!paid && !cancelled && (
        <div className="flex flex-col gap-3">
          {isSafeHref(order.upi_link) && (
            <a
              href={order.upi_link}
              onClick={() => (launched.current = true)}
              className="press flex h-14 items-center justify-center gap-2 rounded-control border-2 bg-accent text-lg font-bold text-accent-fg shadow-hard"
            >
              <IndianRupee aria-hidden className="h-5 w-5" strokeWidth={2.6} />
              {t('vendors.payPage.payUpi', { amount: formatINR(order.amount, lang) })}
            </a>
          )}
          <Button size="lg" icon={confirming ? Loader2 : CheckCircle2} loading={confirming} onClick={confirm} className="justify-center">
            {t('vendors.payPage.iPaid')}
          </Button>
          <p className="text-center text-xs text-muted">{t('vendors.payPage.payee', { vpa: order.payee })}</p>
        </div>
      )}
    </Shell>
  )
}
