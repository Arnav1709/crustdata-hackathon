import { useEffect, useRef } from 'react'
import { NavLink, useLocation } from 'react-router-dom'
import { useT } from '../../i18n'
import { cx } from '../ui/cx'
import { NAV } from './nav'

function Logo() {
  const { t } = useT()
  return (
    <div className="flex items-center gap-2.5 px-2">
      <img src="/favicon.svg" alt="" className="h-9 w-9" />
      <div className="leading-none">
        <p className="font-display text-lg font-extrabold tracking-tight">StockSense</p>
        <p className="text-[11px] font-medium text-muted">{t('common.tagline')}</p>
      </div>
    </div>
  )
}

export default function Sidebar() {
  const { t } = useT()
  return (
    <aside className="sticky top-0 hidden h-screen w-56 shrink-0 flex-col gap-6 overflow-y-auto border-r-2 bg-surface px-3 py-5 lg:flex">
      <Logo />
      <nav aria-label={t('common.nav.label')} className="flex flex-col gap-1">
        {NAV.map(({ to, key, icon: Icon, end }) => (
          <NavLink
            key={to}
            to={to}
            end={end}
            className={({ isActive }) =>
              cx(
                'flex items-center gap-3 rounded-control border-2 px-3 py-2 text-sm font-semibold transition-colors',
                isActive ? 'bg-marigold text-on-fill shadow-hard-xs' : 'border-transparent text-muted hover:bg-surface-2 hover:text-fg',
              )
            }
          >
            <Icon aria-hidden className="h-4 w-4" strokeWidth={2.4} />
            {t(`common.nav.${key}`)}
          </NavLink>
        ))}
      </nav>
      <p className="mt-auto px-2 text-[11px] leading-snug text-muted">{t('common.footer')}</p>
    </aside>
  )
}

export function MobileNav() {
  const { t } = useT()
  const { pathname } = useLocation()
  const ref = useRef(null)
  // Deep links land on pages past the fold of this strip: bring the active one into view.
  useEffect(() => {
    const nav = ref.current
    const active = nav?.querySelector('[aria-current="page"]')
    if (active) nav.scrollLeft = active.offsetLeft - (nav.clientWidth - active.offsetWidth) / 2
  }, [pathname])
  return (
    <nav ref={ref} aria-label={t('common.nav.label')} className="flex gap-1 overflow-x-auto border-b-2 bg-surface px-3 py-2 lg:hidden">
      {NAV.map(({ to, key, icon: Icon, end }) => (
        <NavLink
          key={to}
          to={to}
          end={end}
          className={({ isActive }) =>
            cx(
              'flex shrink-0 items-center gap-1.5 rounded-control border-2 px-2.5 py-1 text-13 font-semibold',
              isActive ? 'bg-marigold text-on-fill' : 'border-transparent text-muted',
            )
          }
        >
          <Icon aria-hidden className="h-3.5 w-3.5" strokeWidth={2.4} />
          {t(`common.nav.${key}`)}
        </NavLink>
      ))}
    </nav>
  )
}

export { Logo }
