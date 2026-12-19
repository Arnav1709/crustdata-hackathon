import { Moon, Sun } from 'lucide-react'
import { useEventStream } from '../../hooks/useEventStream'
import { useShop } from '../../hooks/useShop'
import { useTheme } from '../../hooks/useTheme'
import { useT } from '../../i18n'
import { cx } from '../ui/cx'
import { Logo } from './Sidebar'

function LiveDot() {
  const { connected } = useEventStream()
  const { t } = useT()
  return (
    <span
      data-testid="live-dot"
      data-connected={connected}
      className="inline-flex items-center gap-2 rounded-full border-2 bg-surface px-2.5 py-1 text-xs font-bold"
    >
      <span className={cx('h-2.5 w-2.5 rounded-full border-1.5', connected ? 'animate-pulse-dot bg-jade' : 'bg-chili')} />
      <span className="sr-only sm:not-sr-only">{connected ? t('common.live') : t('common.offline')}</span>
    </span>
  )
}

function ShopSwitcher() {
  const { shops, shopId, setShopId } = useShop()
  const { t } = useT()
  if (!shops.length) return null
  return (
    <label className="flex min-w-0 items-center gap-2 text-sm">
      <span className="sr-only">{t('common.shop')}</span>
      <select
        value={shopId}
        onChange={(e) => setShopId(e.target.value)}
        className="h-9 w-full min-w-[7rem] max-w-[14rem] truncate rounded-control border-2 bg-surface px-2 font-semibold shadow-hard-xs"
      >
        {shops.map((s) => (
          <option key={s.id} value={String(s.id)}>
            {s.name || t('common.unnamedShop', { id: s.id })}
            {s.is_demo ? ` · ${t('common.demo')}` : ''}
          </option>
        ))}
      </select>
    </label>
  )
}

export function LangToggle() {
  const { lang, setLang, t } = useT()
  return (
    <div role="group" aria-label={t('common.language')} className="flex rounded-control border-2 bg-surface p-0.5 shadow-hard-xs">
      {[
        ['en', 'EN'],
        ['hi', 'हि'],
      ].map(([code, label]) => (
        <button
          key={code}
          type="button"
          lang={code}
          aria-pressed={lang === code}
          onClick={() => setLang(code)}
          className={cx('h-7 min-w-8 rounded-[7px] px-2 text-13 font-bold', lang === code ? 'bg-ink text-bg' : 'text-muted hover:text-fg')}
        >
          {label}
        </button>
      ))}
    </div>
  )
}

function ThemeToggle() {
  const { theme, setTheme } = useTheme()
  const { t } = useT()
  const dark = theme === 'dark'
  return (
    <button
      type="button"
      onClick={() => setTheme(dark ? 'light' : 'dark')}
      aria-label={dark ? t('common.themeLight') : t('common.themeDark')}
      title={dark ? t('common.themeLight') : t('common.themeDark')}
      className="press grid h-9 w-9 place-items-center rounded-control border-2 bg-surface shadow-hard-xs"
    >
      {dark ? <Sun aria-hidden className="h-4 w-4" strokeWidth={2.4} /> : <Moon aria-hidden className="h-4 w-4" strokeWidth={2.4} />}
    </button>
  )
}

export default function Topbar() {
  return (
    <header className="sticky top-0 z-30 flex h-14 items-center gap-2 border-b-2 bg-bg/90 px-4 backdrop-blur sm:gap-3 lg:px-6">
      <img src="/favicon.svg" alt="StockSense" className="h-8 w-8 sm:hidden" />
      <div className="hidden sm:block lg:hidden">
        <Logo />
      </div>
      <div className="ml-auto flex min-w-0 items-center gap-2 sm:gap-3">
        <ShopSwitcher />
        <LiveDot />
        <LangToggle />
        <ThemeToggle />
      </div>
    </header>
  )
}
