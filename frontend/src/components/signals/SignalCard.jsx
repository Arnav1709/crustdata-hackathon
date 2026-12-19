import { CalendarDays, ExternalLink, Package, Quote } from 'lucide-react'
import { useT } from '../../i18n'
import { formatDate, isSafeHref } from '../../lib/format'
import Badge from '../ui/Badge'
import { cx } from '../ui/cx'
import { FILL, formatX, localDay, signalMeta, signalTitle } from './signalMeta'

const MAX_CHIPS = 6
const DAY = { weekday: 'short', day: 'numeric', month: 'short' }

function hostOf(url) {
  try {
    const host = new URL(url).hostname.replace(/^www\./, '')
    return host.startsWith('google.') ? null : host
  } catch {
    return null
  }
}

export default function SignalCard({ signal, fresh }) {
  const { t, lang } = useT()
  const { icon: Icon, tone } = signalMeta(signal)
  const pct = Math.round(((signal.multiplier ?? 1) - 1) * 100)
  const products = signal.affected_products || []
  const detail = lang === 'hi' && signal.detail_hi ? signal.detail_hi : signal.detail
  const from = formatDate(localDay(signal.starts), lang, DAY)
  const to = formatDate(localDay(signal.ends), lang, DAY)
  const link = isSafeHref(signal.source_url) && /^https?:/i.test(signal.source_url) ? signal.source_url : null

  return (
    <article className={cx('card flex flex-col gap-3 p-4', fresh && 'animate-pop-in')}>
      <header className="flex items-start gap-3">
        <span className={cx('grid h-11 w-11 shrink-0 -rotate-3 place-items-center rounded-control border-2 text-on-fill shadow-hard-xs', FILL[tone])}>
          <Icon aria-hidden className="h-5 w-5" strokeWidth={2.4} />
        </span>
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-1.5">
            <Badge tone={tone}>{t(`signals.kind.${signal.kind}`)}</Badge>
            {fresh && <Badge tone="jade">{t('signals.new')}</Badge>}
          </div>
          <h3 className="mt-1.5 font-display text-lg font-bold leading-snug">{signalTitle(signal, lang)}</h3>
        </div>
        <div className="shrink-0 rounded-control border-2 bg-surface-2 px-2.5 py-1 text-right shadow-hard-xs">
          <p className="font-display text-2xl font-extrabold leading-none tabular-nums">{formatX(signal.multiplier)}</p>
          <p className="mt-0.5 text-[11px] font-semibold text-muted">{t('signals.demand', { pct })}</p>
        </div>
      </header>

      {detail && detail !== signal.title && <p className="text-sm leading-snug text-muted">{detail}</p>}

      {signal.starts && (
        <p className="flex items-center gap-1.5 text-13 font-semibold">
          <CalendarDays aria-hidden className="h-4 w-4 text-muted" strokeWidth={2.4} />
          {signal.ends && signal.ends !== signal.starts ? t('signals.window', { from, to }) : from}
        </p>
      )}

      <div>
        <p className="mb-1.5 text-xs font-bold uppercase tracking-wide text-muted">{t('signals.affects')}</p>
        {products.length ? (
          <ul className="flex flex-wrap gap-1.5">
            {products.slice(0, MAX_CHIPS).map((p) => (
              <li key={p.id} className="inline-flex items-center gap-1 rounded-full border-1.5 bg-surface-2 px-2 py-0.5 text-xs font-semibold">
                <Package aria-hidden className="h-3 w-3" strokeWidth={2.4} />
                {p.name}
              </li>
            ))}
            {products.length > MAX_CHIPS && (
              <li className="rounded-full border-1.5 border-dashed px-2 py-0.5 text-xs font-semibold text-muted">{t('signals.more', { n: products.length - MAX_CHIPS })}</li>
            )}
          </ul>
        ) : (
          <p className="text-13 text-muted">{t('signals.noProducts')}</p>
        )}
      </div>

      {(signal.source_text || link) && (
        <footer className="mt-auto flex items-start gap-2 border-t-2 border-dashed border-ink/20 pt-3 text-xs text-muted">
          <Quote aria-hidden className="mt-0.5 h-3.5 w-3.5 shrink-0" strokeWidth={2.4} />
          <p className="line-clamp-2 min-w-0 flex-1 break-words">{signal.source_text || signal.source_url}</p>
          {link && (
            <a href={link} target="_blank" rel="noopener noreferrer" className="inline-flex shrink-0 items-center gap-1 font-semibold text-sky-strong underline underline-offset-2">
              {hostOf(link) || t('signals.source')}
              <ExternalLink aria-hidden className="h-3 w-3" />
            </a>
          )}
        </footer>
      )}
    </article>
  )
}
