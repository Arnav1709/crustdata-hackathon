import {
  AlertTriangle, Bell, Building2, CloudSun, Cog, FileCheck2, FileText, FileWarning, FileX2, LineChart, MessageSquare,
  MessageSquareReply, PackagePlus, PackageMinus, PackageCheck, ReceiptText, Search, Store,
} from 'lucide-react'
import { formatLatency, stripHtml } from '../../lib/format'

const clip = (s, n = 90) => (s && s.length > n ? `${s.slice(0, n - 1)}…` : s || '')

// type → { icon, tone, line(t, payload) }
const META = {
  'chat.message': {
    icon: (p) => (p.direction === 'in' ? MessageSquare : MessageSquareReply),
    tone: (p) => (p.direction === 'in' ? 'jade' : 'sky'),
    line: (t, p, labels) =>
      p.direction === 'in' && p.kind === 'callback'
        ? t('demo.chat.tapped', { text: p.text || labels[p.action] || p.action || '?' })
        : p.direction === 'in'
        ? t('demo.feed.chatIn', { text: clip(p.transcript || stripHtml(p.text) || p.file_name || t(`demo.chat.kind.${p.kind}`)) })
        : p.latency_ms != null
          ? t('demo.feed.chatOutLatency', { latency: formatLatency(p.latency_ms) })
          : t('demo.feed.chatOut'),
  },
  'stock.changed': {
    icon: (p) => (p.delta < 0 ? PackageMinus : PackageCheck),
    tone: (p) => (p.delta < 0 ? 'chili' : 'jade'),
    line: (t, p) => t('demo.feed.stock', { name: p.name, delta: p.delta > 0 ? `+${p.delta}` : p.delta, qty: p.qty_after }),
  },
  'product.created': { icon: PackagePlus, tone: 'jade', line: (t, p) => t('demo.feed.product', { name: p.name }) },
  'upload.received': { icon: FileText, tone: 'sky', line: (t, p) => t('demo.feed.uploadReceived', { file: p.filename }) },
  'upload.parsed': { icon: FileText, tone: 'violet', line: (t, p) => t('demo.feed.uploadParsed', { file: p.filename }) },
  'upload.confirmed': { icon: FileCheck2, tone: 'jade', line: (t, p) => t('demo.feed.uploadConfirmed', { file: p.filename }) },
  'upload.duplicate': { icon: FileWarning, tone: 'marigold', line: (t, p) => t('demo.feed.uploadDuplicate', { file: p.filename }) },
  'upload.progress': { icon: FileText, tone: 'violet', line: (t, p) => t('demo.feed.uploadProgress', { file: p.filename, done: p.done, total: p.total }) },
  'upload.cancelled': { icon: FileX2, tone: 'neutral', line: (t, p) => t('demo.feed.uploadCancelled', { file: p.filename }) },
  'forecast.updated': { icon: LineChart, tone: 'violet', line: (t, p) => t('demo.feed.forecast', { n: p.product_ids?.length ?? '—' }) },
  'alert.raised': { icon: (p) => (p.kind === 'morning' ? Bell : AlertTriangle), tone: (p) => (p.kind === 'morning' ? 'sky' : 'chili'), line: (t, p) => clip(stripHtml(p.text)) || t('demo.feed.alert') },
  'signal.created': { icon: CloudSun, tone: 'violet', line: (t, p) => t('demo.feed.signal', { title: p.title, x: p.multiplier }) },
  'vendor.search': {
    icon: Search,
    tone: 'sky',
    line: (t, p) =>
      p.status === 'done'
        ? t('demo.feed.vendorsDone', { n: p.count ?? 0 })
        : p.status === 'found'
          ? t('demo.feed.vendorFound', { name: p.name })
          : t('demo.feed.vendorsStarted'),
  },
  'quote.updated': { icon: ReceiptText, tone: 'marigold', line: (t, p) => t('demo.feed.quote', { id: p.quote_id, status: t(`demo.quoteStatus.${p.status}`) }) },
  'crustdata.call': { icon: Building2, tone: 'violet', line: (t, p) => t('demo.feed.crustdata', { path: p.path, ms: p.ms, status: p.status }) },
  'job.updated': { icon: Cog, tone: (p) => (p.status === 'failed' ? 'chili' : 'neutral'), line: (t, p) => t('demo.feed.job', { type: p.job_type, status: t(`demo.jobStatus.${p.status}`) }) },
  'shop.updated': { icon: Store, tone: 'sky', line: (t) => t('demo.feed.shop') },
}

const pick = (v, p) => (typeof v === 'function' ? v(p) : v)

// labels: buttonLabels(events), to name callback taps.
export function describeEvent(e, t, labels = {}) {
  const m = META[e.type]
  const p = e.payload || {}
  if (!m) return { icon: Cog, tone: 'neutral', text: e.type }
  return { icon: pick(m.icon, p), tone: pick(m.tone, p), text: m.line(t, p, labels) }
}
