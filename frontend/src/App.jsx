import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'
import Layout from './components/layout/Layout'
import { ToastProvider } from './components/ui/Toast'
import { EventStreamProvider } from './hooks/useEventStream'
import { ShopProvider } from './hooks/useShop'
import { ThemeProvider } from './hooks/useTheme'
import { I18nProvider } from './i18n'
import Forecasts from './pages/Forecasts'
import Inventory from './pages/Inventory'
import Landing from './pages/Landing'
import LiveDemo from './pages/LiveDemo'
import Overview from './pages/Overview'
import Pay from './pages/Pay'
import Reorder from './pages/Reorder'
import Settings from './pages/Settings'
import Signals from './pages/Signals'
import Vendors from './pages/Vendors'

export default function App() {
  return (
    <I18nProvider>
      <ThemeProvider>
        <ToastProvider>
          <ShopProvider>
            <EventStreamProvider>
              <BrowserRouter>
                <Routes>
                  <Route path="welcome" element={<Landing />} />
                  <Route path="pay/:token" element={<Pay />} />
                  <Route element={<Layout />}>
                    <Route index element={<Navigate to="/overview" replace />} />
                    <Route path="live" element={<LiveDemo />} />
                    <Route path="overview" element={<Overview />} />
                    <Route path="inventory" element={<Inventory />} />
                    <Route path="forecasts" element={<Forecasts />} />
                    <Route path="reorder" element={<Reorder />} />
                    <Route path="vendors" element={<Vendors />} />
                    <Route path="signals" element={<Signals />} />
                    <Route path="settings" element={<Settings />} />
                    <Route path="*" element={<Navigate to="/overview" replace />} />
                  </Route>
                </Routes>
              </BrowserRouter>
            </EventStreamProvider>
          </ShopProvider>
        </ToastProvider>
      </ThemeProvider>
    </I18nProvider>
  )
}
