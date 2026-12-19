import { ArrowRight, BarChart3, FileText, Languages, ReceiptText, Send } from 'lucide-react'
import { Link } from 'react-router-dom'
import { LangToggle } from '../components/layout/Topbar'
import { Logo } from '../components/layout/Sidebar'
import Badge from '../components/ui/Badge'
import { cx } from '../components/ui/cx'
import { useLiveQuery } from '../hooks/useLiveQuery'
import { useT } from '../i18n'

// Used until /api/telegram/status answers (or when the API has no shop yet).
const DEFAULT_BOT = 'Dukaan67bot'
const STEPS = [
  { icon: Languages, tone: 'bg-violet' },
  { icon: FileText, tone: 'bg-sky' },
  { icon: ReceiptText, tone: 'bg-marigold' },
  { icon: BarChart3, tone: 'bg-jade' },
]

function StartButton({ href, className }) {
  const { t } = useT()
  return (
    <a
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      className={cx(
        'press inline-flex h-14 items-center justify-center gap-3 rounded-control border-2 bg-accent px-7 text-lg font-bold text-accent-fg shadow-hard',
        className,
      )}
    >
      <Send aria-hidden className="h-5 w-5" strokeWidth={2.6} />
      {t('landing.cta')}
      <ArrowRight aria-hidden className="h-5 w-5" strokeWidth={2.6} />
    </a>
  )
}

function Bubble({ mine, children }) {
  return (
    <div className={cx('flex', mine ? 'justify-end' : 'justify-start')}>
      <div className={cx('max-w-[85%] rounded-2xl border-2 px-3 py-2 text-sm shadow-hard-xs', mine ? 'rounded-br-md bg-jade-soft' : 'rounded-bl-md bg-surface')}>
        {children}
      </div>
    </div>
  )
}

function Runway({ name, status, out, points }) {
  return (
    <div className="rounded-control border-2 bg-surface px-2.5 py-2">
      <div className="flex items-center justify-between gap-2">
        <span className="truncate text-13 font-bold">{name}</span>
        <Badge tone={out ? 'chili' : 'jade'}>{status}</Badge>
      </div>
      <svg viewBox="0 0 140 28" className="mt-1.5 h-7 w-full" aria-hidden>
        <polygon points={`0,26 ${points} 140,26`} className="fill-jade-soft" />
        <polyline points={points} fill="none" strokeWidth="2.5" className="stroke-jade" />
        {out && <line x1="34" y1="26" x2="140" y2="26" strokeWidth="2.5" className="stroke-chili" />}
        {out && <circle cx="34" cy="26" r="4" strokeWidth="1.5" className="fill-chili stroke-ink" />}
      </svg>
    </div>
  )
}

function ChatPreview({ bot }) {
  const { t } = useT()
  return (
    <figure aria-label={t('landing.preview.label')} className="card mx-auto w-full max-w-sm overflow-hidden rotate-1 lg:mr-0">
      <figcaption className="flex items-center gap-2.5 border-b-2 bg-surface px-4 py-3">
        <img src="/favicon.svg" alt="" className="h-9 w-9" />
        <div className="leading-tight">
          <p className="font-display text-sm font-bold">StockSense</p>
          <p className="text-xs text-muted">
            @{bot} · {t('landing.preview.bot')}
          </p>
        </div>
      </figcaption>
      <div className="chat-wall flex flex-col gap-2.5 px-3 py-4">
        <Bubble>{t('landing.preview.hello')}</Bubble>
        <Bubble mine>
          <span className="flex items-center gap-2 font-semibold">
            <FileText aria-hidden className="h-4 w-4" strokeWidth={2.4} />
            {t('landing.preview.file')}
          </span>
        </Bubble>
        <Bubble>{t('landing.preview.saved')}</Bubble>
        <Bubble>
          <p className="mb-2 font-display font-bold">📈 {t('landing.preview.forecast')}</p>
          <div className="flex flex-col gap-2">
            <Runway name={t('landing.preview.product')} status={t('landing.preview.runsOut')} out points="0,4 18,15 34,26" />
            <Runway name="ORS sachets" status={t('landing.preview.ok')} points="0,4 70,10 140,17" />
          </div>
        </Bubble>
      </div>
    </figure>
  )
}

export default function Landing() {
  const { t } = useT()
  const tg = useLiveQuery('/telegram/status')
  const bot = tg.data?.bot_username || DEFAULT_BOT
  const href = `https://t.me/${bot}?start=onboard`

  return (
    <div className="min-h-screen overflow-x-hidden">
      <header className="mx-auto flex max-w-6xl items-center justify-between gap-3 px-4 py-4 sm:px-6">
        <Logo />
        <LangToggle />
      </header>

      <main>
        <section className="mx-auto grid max-w-6xl gap-10 px-4 pb-14 pt-4 sm:px-6 lg:grid-cols-[1.15fr_0.85fr] lg:items-center lg:pb-20 lg:pt-12">
          <div className="animate-pop-in">
            <Badge tone="violet">{t('landing.badge')}</Badge>
            <h1 className="mt-4 text-[2.5rem] font-extrabold leading-[1.08] sm:text-6xl">
              {t('landing.title')} <span className="marker">{t('landing.titleMarker')}</span>
            </h1>
            <p className="mt-5 max-w-xl text-lg text-muted">{t('landing.subtitle')}</p>
            <StartButton href={href} className="mt-7 w-full sm:w-auto" />
            <p className="mt-3 text-sm font-medium text-muted">{t('landing.ctaHint')}</p>
          </div>
          <ChatPreview bot={bot} />
        </section>

        <section className="border-y-2 bg-surface-2">
          <div className="mx-auto max-w-6xl px-4 py-12 sm:px-6 lg:py-16">
            <h2 className="text-3xl font-extrabold sm:text-4xl">
              {t('landing.how.title')} <span className="marker">{t('landing.how.titleMarker')}</span>
            </h2>
            <ol className="mt-8 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
              {STEPS.map(({ icon: Icon, tone }, i) => (
                <li key={i} className="card flex flex-col gap-3 p-5">
                  <div className="flex items-center justify-between">
                    <span className={cx('grid h-11 w-11 place-items-center rounded-control border-2 text-on-fill shadow-hard-xs', tone)}>
                      <Icon aria-hidden className="h-5 w-5" strokeWidth={2.4} />
                    </span>
                    <span className="font-display text-3xl font-extrabold text-ink/20">{i + 1}</span>
                  </div>
                  <h3 className="text-lg font-bold">{t(`landing.how.steps.${i}.title`)}</h3>
                  <p className="text-sm text-muted">{t(`landing.how.steps.${i}.body`)}</p>
                </li>
              ))}
            </ol>
            <div className="mt-6 rounded-card border-2 border-dashed border-ink/40 bg-bg/60 p-5">
              <h3 className="font-bold">{t('landing.after.title')}</h3>
              <p className="mt-1 text-sm text-muted">{t('landing.after.body')}</p>
            </div>
          </div>
        </section>

        <section className="mx-auto max-w-6xl px-4 py-12 sm:px-6 lg:py-16">
          <div className="card flex flex-col items-start gap-5 bg-marigold-soft p-6 sm:flex-row sm:items-center sm:justify-between sm:p-8">
            <div>
              <h2 className="text-2xl font-extrabold sm:text-3xl">{t('landing.final.title')}</h2>
              <p className="mt-1 text-muted">{t('landing.final.body')}</p>
            </div>
            <StartButton href={href} className="w-full shrink-0 sm:w-auto" />
          </div>
        </section>
      </main>

      <footer className="mx-auto flex max-w-6xl items-center justify-between gap-3 px-4 pb-8 text-sm text-muted sm:px-6">
        <span>StockSense</span>
        <Link to="/" className="font-semibold underline underline-offset-2 hover:text-fg">
          {t('landing.dashboard')}
        </Link>
      </footer>
    </div>
  )
}
