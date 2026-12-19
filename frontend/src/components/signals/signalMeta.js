import { CloudRain, Newspaper, PartyPopper, ThermometerSun } from 'lucide-react'

const TONE = { weather: 'sky', news: 'violet', festival: 'marigold' }

export const FILL = { sky: 'bg-sky', violet: 'bg-violet', marigold: 'bg-marigold', chili: 'bg-chili', jade: 'bg-jade' }

export function signalMeta(s) {
  const icon =
    s.kind === 'weather' ? (s.categories?.includes('rainwear') ? CloudRain : ThermometerSun) : s.kind === 'festival' ? PartyPopper : Newspaper
  return { icon, tone: TONE[s.kind] || 'violet' }
}

export const signalTitle = (s, lang) => (lang === 'hi' && s.title_hi ? s.title_hi : s.title)

export const formatX = (m) => `×${Number(m ?? 1).toFixed(2).replace(/\.?0+$/, '')}`

// "2026-12-20" is a calendar day; parse it as local midnight, not UTC.
export const localDay = (d) => (d ? new Date(`${d}T00:00:00`) : null)
