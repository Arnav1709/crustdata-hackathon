import { Outlet } from 'react-router-dom'
import { useEffect } from 'react'
import { useEventStream, useEvents } from '../../hooks/useEventStream'
import { useShop } from '../../hooks/useShop'
import { useT } from '../../i18n'
import Sidebar, { MobileNav } from './Sidebar'
import Topbar from './Topbar'

export default function Layout() {
  const { shopId, refresh, online, shop } = useShop()
  const { connected } = useEventStream()
  const { t, followShop } = useT()
  useEvents(['shop.updated'], refresh)
  useEffect(() => followShop(shop?.language), [shop?.language, followShop])
  // Backend came up after the page loaded: load the shop list now.
  useEffect(() => {
    if (connected && (!online || !shop)) refresh()
  }, [connected, online, shop, refresh])
  return (
    <div className="flex min-h-screen">
      <a href="#main" className="sr-only z-50 rounded-control border-2 bg-surface px-3 py-2 focus:not-sr-only focus:fixed focus:left-3 focus:top-3">
        {t('common.skip')}
      </a>
      <Sidebar />
      <div className="flex min-w-0 flex-1 flex-col">
        <Topbar />
        <MobileNav />
        <main id="main" className="min-w-0 flex-1 px-4 py-5 lg:px-6">
          {/* Remount pages on shop switch so every query starts clean. */}
          <Outlet key={shopId} />
        </main>
      </div>
    </div>
  )
}
