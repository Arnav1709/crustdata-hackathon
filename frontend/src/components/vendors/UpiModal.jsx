import { CheckCircle2, ExternalLink, Save } from 'lucide-react'
import { useState } from 'react'
import { useShop } from '../../hooks/useShop'
import { useT } from '../../i18n'
import { api, buildUrl } from '../../lib/api'
import Button from '../ui/Button'
import Modal from '../ui/Modal'
import { useToast } from '../ui/Toast'
import { input } from './FindVendors'

const VPA = /^[\w.-]{2,256}@[A-Za-z]{2,64}$/
// Exact rupees and paise: this is the amount the UPI app will charge.
const exact = (n, lang) =>
  new Intl.NumberFormat(lang === 'hi' ? 'hi-IN' : 'en-IN', { style: 'currency', currency: 'INR', minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(n)

// Remount (key) per quote to reset the form.
export default function UpiModal({ quote, onClose, onChanged }) {
  const { t, lang } = useT()
  const toast = useToast()
  const { shopId } = useShop()
  const [vpa, setVpa] = useState('')
  const [busy, setBusy] = useState(null)
  const valid = VPA.test(vpa.trim())

  const run = async (id, fn, okTitle) => {
    setBusy(id)
    try {
      await fn()
      if (okTitle) toast({ title: okTitle, tone: 'jade' })
      onChanged?.()
      return true
    } catch (err) {
      toast({ title: t('vendors.quotes.failed'), body: err.status ? err.message : t('common.backendDown'), tone: 'chili' })
      return false
    } finally {
      setBusy(null)
    }
  }

  const saveVpa = (e) => {
    e.preventDefault()
    run('vpa', () => api.patch(`/vendors/${quote.vendor.id}`, { upi_vpa: vpa.trim() }))
  }
  const markPaid = async () => {
    if (await run('paid', () => api.post(`/quotes/${quote.id}/action`, { action: 'paid' }), t('vendors.pay.paid'))) onClose()
  }

  const q = quote
  return (
    <Modal
      open={Boolean(q)}
      onClose={onClose}
      title={q ? t('vendors.pay.title', { name: q.vendor.name }) : ''}
      footer={
        q?.upi_link && (
          <Button variant="primary" icon={CheckCircle2} loading={busy === 'paid'} onClick={markPaid}>
            {t('vendors.pay.markPaid')}
          </Button>
        )
      }
    >
      {q && (
        <div className="flex flex-col gap-4">
          <div className="flex items-baseline justify-between gap-3 rounded-control border-2 bg-surface-2 px-4 py-3">
            <span className="text-sm font-semibold text-muted">{t('vendors.pay.amount')}</span>
            <span className="font-display text-2xl font-extrabold tabular-nums">{exact(q.total, lang)}</span>
          </div>
          {q.upi_link ? (
            <div className="flex flex-col items-center gap-3">
              <img
                src={buildUrl(`/quotes/${q.id}/upi.png`, { shop_id: shopId, v: q.upi_link })}
                alt={t('vendors.pay.qrAlt')}
                width={232}
                height={232}
                className="rounded-card border-2 bg-white p-2 shadow-hard"
              />
              <p className="text-sm text-muted">{t('vendors.pay.scan')}</p>
              <p className="font-mono text-sm font-semibold">{q.vendor.upi_vpa}</p>
              <a href={q.upi_link} className="press inline-flex h-9 items-center gap-1.5 rounded-control border-2 bg-surface px-3 text-13 font-semibold shadow-hard-xs">
                <ExternalLink aria-hidden className="h-4 w-4" />
                {t('vendors.pay.open')}
              </a>
            </div>
          ) : (
            <form onSubmit={saveVpa} className="flex flex-col gap-2">
              <p className="text-sm">{t('vendors.pay.needVpa')}</p>
              <label htmlFor="vendor-vpa" className="text-sm font-semibold">
                {t('vendors.pay.vpa')}
              </label>
              <div className="flex gap-2">
                <input id="vendor-vpa" className={input} value={vpa} onChange={(e) => setVpa(e.target.value)} placeholder={t('vendors.pay.vpaPlaceholder')} autoComplete="off" />
                <Button type="submit" icon={Save} loading={busy === 'vpa'} disabled={!valid}>
                  {t('vendors.pay.saveVpa')}
                </Button>
              </div>
              {vpa.trim() && !valid && <p className="text-xs font-semibold text-chili-strong">{t('vendors.pay.vpaInvalid')}</p>}
            </form>
          )}
        </div>
      )}
    </Modal>
  )
}
