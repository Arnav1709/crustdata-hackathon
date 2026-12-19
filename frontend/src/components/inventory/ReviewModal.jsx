import { Check, CircleHelp, Sparkles, Trash2 } from 'lucide-react'
import { useState } from 'react'
import { useLiveQuery } from '../../hooks/useLiveQuery'
import { useT } from '../../i18n'
import { api } from '../../lib/api'
import { formatDate, formatINR, formatLatency, formatQty } from '../../lib/format'
import Badge from '../ui/Badge'
import Button from '../ui/Button'
import EmptyState from '../ui/EmptyState'
import Modal from '../ui/Modal'
import Skeleton from '../ui/Skeleton'
import Table from '../ui/Table'
import Tabs from '../ui/Tabs'
import { useToast } from '../ui/Toast'
import { STATUS_TONE } from './uploadMeta'

const KINDS = ['inventory', 'sales_history', 'daily_sales', 'stock_received']
const SHOWN_ROWS = 200
const AI_READ = /image|vision|llm/
const control = 'h-9 w-full rounded-control border-2 bg-bg px-2 text-13 focus:outline-none focus-visible:ring-2 focus-visible:ring-jade'

function Stat({ label, value }) {
  return (
    <div className="rounded-control border-2 bg-surface-2 px-3 py-2">
      <p className="text-[11px] font-bold uppercase tracking-wide text-muted">{label}</p>
      <p className="truncate font-display text-lg font-extrabold tabular-nums leading-tight">{value}</p>
    </div>
  )
}

// Remount (key) per upload so picks start fresh.
export default function ReviewModal({ uploadId, onClose }) {
  const { t, lang } = useT()
  const toast = useToast()
  const query = useLiveQuery(uploadId ? `/uploads/${uploadId}` : null, { refreshOn: ['upload.parsed', 'upload.confirmed', 'upload.cancelled'] })
  const [picks, setPicks] = useState({}) // norm → { row, value }
  const [kind, setKind] = useState(null)
  const [busy, setBusy] = useState(null)
  const u = query.data
  const s = u?.summary || {}
  const editable = u?.status === 'review'
  const chosenKind = kind || (u?.kind !== 'unknown' ? u?.kind : null)

  const decisionOf = (r) => {
    const p = picks[r.norm]
    if (!p) return r.decision
    return p.value === 'new' || p.value === 'skip' ? p.value : Number(p.value)
  }
  const nameOf = (r, d) => (d === r.match?.product_id ? r.match.name : r.match?.candidates?.find((c) => c.product_id === d)?.name)

  const submit = async (action) => {
    setBusy(action)
    try {
      if (action === 'confirm') {
        const body = { picks: Object.fromEntries(Object.values(picks).map((p) => [p.row, p.value === 'new' || p.value === 'skip' ? p.value : Number(p.value)])) }
        if (kind) body.kind = kind
        await api.post(`/uploads/${uploadId}/confirm`, body)
        toast({ title: t('inventory.modal.saved'), body: t('inventory.modal.savedBody', { file: u.filename }), tone: 'jade' })
      } else {
        await api.post(`/uploads/${uploadId}/cancel`)
        toast({ title: t('inventory.modal.discarded'), tone: 'sky' })
      }
      onClose()
    } catch (err) {
      toast({ title: t('inventory.modal.failed'), body: err.status ? err.message : t('common.backendDown'), tone: 'chili' })
    } finally {
      setBusy(null)
    }
  }

  const columns = [
    { key: 'row', header: t('inventory.modal.col.row'), className: 'text-muted tabular-nums', render: (r) => r.row + 1 },
    { key: 'text', header: t('inventory.modal.col.text'), className: 'font-semibold', render: (r) => r.product_text },
    {
      key: 'product',
      header: t('inventory.modal.col.product'),
      render: (r) => {
        const d = decisionOf(r)
        if (d === 'new') return <Badge tone="jade">{t('inventory.modal.decisionNew')}</Badge>
        if (d === 'skip') return <Badge>{t('inventory.modal.decisionSkip')}</Badge>
        return <span className="text-13">{nameOf(r, d) || `#${d}`}</span>
      },
    },
    { key: 'qty', header: t('inventory.modal.col.qty'), align: 'right', className: 'tabular-nums', render: (r) => formatQty(r.qty, r.unit, lang) },
    { key: 'day', header: t('inventory.modal.col.day'), className: 'whitespace-nowrap tabular-nums', render: (r) => (r.day ? formatDate(r.day, lang) : r.expiry ? formatDate(r.expiry, lang, { month: 'short', year: '2-digit' }) : '—') },
    { key: 'bill', header: t('inventory.modal.col.bill'), className: 'tabular-nums text-muted', render: (r) => r.bill_no || '—' },
    { key: 'amount', header: t('inventory.modal.col.amount'), align: 'right', className: 'tabular-nums', render: (r) => formatINR(r.amount ?? (r.qty != null && r.price != null ? r.qty * r.price : null), lang) },
  ]

  const footer = u && (
    <div className="flex w-full items-center gap-2">
      {editable && (
        <Button variant="ghost" icon={Trash2} loading={busy === 'cancel'} disabled={Boolean(busy)} onClick={() => submit('cancel')} className="text-chili-strong">
          {t('inventory.modal.cancel')}
        </Button>
      )}
      <span className="flex-1" />
      {editable ? (
        <Button variant="primary" icon={Check} loading={busy === 'confirm'} disabled={Boolean(busy) || !chosenKind} onClick={() => submit('confirm')}>
          {t('inventory.modal.confirm')}
        </Button>
      ) : (
        <Button onClick={onClose}>{t('inventory.modal.close')}</Button>
      )}
    </div>
  )

  return (
    <Modal open={Boolean(uploadId)} onClose={onClose} title={u ? t('inventory.modal.title', { name: u.filename }) : t('inventory.review')} footer={footer} className="!w-[min(64rem,calc(100vw-2rem))]">
      {query.loading ? (
        <div className="flex flex-col gap-3">
          <Skeleton className="h-16 w-full" />
          <Skeleton className="h-48 w-full" />
        </div>
      ) : !u ? (
        <EmptyState compact title={query.error?.status === 404 ? t('inventory.files.emptyTitle') : t('common.backendDown')} />
      ) : (
        <div className="flex flex-col gap-5">
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-sm font-semibold">{t('inventory.modal.kindLabel')}</span>
            {editable ? (
              <Tabs tabs={KINDS.map((k) => ({ id: k, label: t(`inventory.kind.${k}`) }))} value={chosenKind} onChange={setKind} label={t('inventory.modal.kindLabel')} />
            ) : (
              <>
                <Badge tone="violet">{t(`inventory.kind.${u.kind}`)}</Badge>
                <Badge tone={STATUS_TONE[u.status]}>{t('inventory.modal.readOnly', { status: t(`inventory.status.${u.status}`) })}</Badge>
              </>
            )}
            {s.ms != null && <span className="ml-auto text-xs text-muted">{t('inventory.modal.readIn', { ms: formatLatency(s.ms) })}</span>}
          </div>
          {editable && !chosenKind && <p className="-mt-3 text-sm font-semibold text-marigold-strong">{t('inventory.modal.chooseKind')}</p>}

          <div className="grid grid-cols-2 gap-2 sm:grid-cols-5">
            <Stat label={t('inventory.modal.rows')} value={formatQty(s.rows, null, lang)} />
            <Stat label={t('inventory.modal.products')} value={`${s.products ?? '—'}`} />
            <Stat label={`${t('inventory.modal.known')} / ${t('inventory.modal.new')}`} value={`${s.matched ?? 0} / ${s.new ?? 0}`} />
            <Stat label={s.bills ? t('inventory.modal.bills') : t('inventory.modal.dates')} value={s.bills ? formatQty(s.bills, null, lang) : s.date_from ? `${formatDate(s.date_from, lang)}${s.date_to !== s.date_from ? ` – ${formatDate(s.date_to, lang)}` : ''}` : '—'} />
            <Stat label={t('inventory.modal.value')} value={formatINR(s.value, lang, { compact: s.value >= 100000 })} />
          </div>
          {(AI_READ.test(s.method || '') || s.unread_pages > 0) && (
            <div className="-mt-2 flex flex-wrap gap-2">
              {AI_READ.test(s.method || '') && (
                <Badge tone="violet" icon={Sparkles}>
                  {t('inventory.modal.aiRead')}
                </Badge>
              )}
              {s.unread_pages > 0 && <Badge tone="chili">{t('inventory.modal.unreadPages', { n: s.unread_pages })}</Badge>}
            </div>
          )}

          {editable && s.unclear?.length > 0 && (
            <section className="rounded-card border-2 bg-marigold-soft/50 p-4">
              <h3 className="flex items-center gap-2 text-base font-bold">
                <CircleHelp aria-hidden className="h-4 w-4" strokeWidth={2.6} />
                {t('inventory.modal.unclearTitle')}
              </h3>
              <p className="mb-3 text-sm text-muted">{t('inventory.modal.unclearBody')}</p>
              <ul className="grid gap-2 sm:grid-cols-2">
                {s.unclear.map((item) => {
                  const row = u.rows.find((r) => r.row === item.row)
                  const value = picks[item.norm]?.value ?? String(row?.decision ?? 'skip')
                  return (
                    <li key={item.norm} className="flex items-center gap-2 rounded-control border-2 bg-surface px-3 py-2">
                      <span className="w-28 shrink-0 truncate text-sm font-bold" title={item.text}>{item.text}</span>
                      <label className="min-w-0 flex-1">
                        <span className="sr-only">{item.text}</span>
                        <select className={control} value={value} onChange={(e) => setPicks((p) => ({ ...p, [item.norm]: { row: item.row, value: e.target.value } }))}>
                          {item.candidates.map((c) => (
                            <option key={c.product_id} value={String(c.product_id)}>
                              {t('inventory.modal.match', { name: c.name, score: Math.round(c.score) })}
                            </option>
                          ))}
                          <option value="new">{t('inventory.modal.asNew')}</option>
                          <option value="skip">{t('inventory.modal.skip')}</option>
                        </select>
                      </label>
                    </li>
                  )
                })}
              </ul>
            </section>
          )}

          <section className="flex flex-col gap-2">
            <div className="flex items-baseline justify-between gap-2">
              <h3 className="text-base font-bold">{t('inventory.modal.rowsTitle')}</h3>
              {u.rows_total > SHOWN_ROWS && <span className="text-xs text-muted">{t('inventory.modal.showing', { n: SHOWN_ROWS, total: formatQty(u.rows_total, null, lang) })}</span>}
            </div>
            <Table columns={columns} rows={u.rows.slice(0, SHOWN_ROWS)} rowKey="row" caption={t('inventory.modal.rowsTitle')} className="shadow-none" />
          </section>
        </div>
      )}
    </Modal>
  )
}
