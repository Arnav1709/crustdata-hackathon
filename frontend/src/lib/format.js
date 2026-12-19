const locale = (lang) => (lang === 'hi' ? 'hi-IN' : 'en-IN')

export function formatINR(value, lang = 'en', { compact = false } = {}) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return '—'
  return new Intl.NumberFormat(locale(lang), {
    style: 'currency',
    currency: 'INR',
    minimumFractionDigits: 0,
    maximumFractionDigits: compact || Math.abs(value) >= 1000 ? 0 : 2,
    notation: compact ? 'compact' : 'standard',
  }).format(value)
}

export function formatQty(value, unit, lang = 'en') {
  if (value === null || value === undefined) return '—'
  const n = new Intl.NumberFormat(locale(lang), { maximumFractionDigits: 1 }).format(value)
  return unit ? `${n} ${unit}` : n
}

export function formatDate(value, lang = 'en', opts = { day: 'numeric', month: 'short' }) {
  if (!value) return '—'
  const d = value instanceof Date ? value : new Date(value)
  return Number.isNaN(d.getTime()) ? '—' : new Intl.DateTimeFormat(locale(lang), opts).format(d)
}

export function formatTime(value, lang = 'en') {
  return formatDate(value, lang, { hour: 'numeric', minute: '2-digit' })
}

export function formatLatency(ms) {
  if (ms === null || ms === undefined) return null
  return ms < 1000 ? `${Math.round(ms)} ms` : `${(ms / 1000).toFixed(1)} s`
}

// Backend timestamps are UTC; a bare ISO string without zone would parse as local time.
export function parseTs(value) {
  if (!value) return null
  if (value instanceof Date) return value
  return new Date(/[zZ]|[+-]\d\d:?\d\d$/.test(value) ? value : `${value}Z`)
}

export function relativeTime(value, lang = 'en', now = Date.now()) {
  const d = parseTs(value)
  if (!d) return '—'
  const s = Math.round((d.getTime() - now) / 1000)
  const rtf = new Intl.RelativeTimeFormat(locale(lang), { numeric: 'auto' })
  const abs = Math.abs(s)
  if (abs < 45) return rtf.format(0, 'second')
  if (abs < 3600) return rtf.format(Math.round(s / 60), 'minute')
  if (abs < 86400) return rtf.format(Math.round(s / 3600), 'hour')
  return rtf.format(Math.round(s / 86400), 'day')
}

export const isSafeHref = (href) => /^(https?:|tg:|upi:|mailto:|tel:)/i.test(href || '')

export function stripHtml(text) {
  if (!text) return ''
  return new DOMParser().parseFromString(`<body>${text}</body>`, 'text/html').body.textContent || ''
}

export function formatDuration(seconds) {
  const s = Math.max(0, Math.round(seconds || 0))
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`
}
