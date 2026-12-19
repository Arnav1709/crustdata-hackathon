import { Boxes, CloudSun, LayoutDashboard, LineChart, Radio, Settings, ShoppingCart, Store } from 'lucide-react'

// Order = sidebar order = route order (§2.8).
export const NAV = [
  { to: '/', key: 'live', icon: Radio, end: true },
  { to: '/overview', key: 'overview', icon: LayoutDashboard },
  { to: '/inventory', key: 'inventory', icon: Boxes },
  { to: '/forecasts', key: 'forecasts', icon: LineChart },
  { to: '/reorder', key: 'reorder', icon: ShoppingCart },
  { to: '/vendors', key: 'vendors', icon: Store },
  { to: '/signals', key: 'signals', icon: CloudSun },
  { to: '/settings', key: 'settings', icon: Settings },
]
