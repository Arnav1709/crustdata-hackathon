import { PlugZap, Store } from 'lucide-react'
import ChatPanel from '../components/chat/ChatPanel'
import { useChat } from '../components/chat/useChat'
import ActivityFeed from '../components/live/ActivityFeed'
import DemoControls from '../components/live/DemoControls'
import KpiStrip from '../components/live/KpiStrip'
import StockBoard from '../components/live/StockBoard'
import PageHeader from '../components/ui/PageHeader'
import { useLiveQuery } from '../hooks/useLiveQuery'
import { useShop } from '../hooks/useShop'
import { useT } from '../i18n'

function Callout({ icon: Icon, title, body }) {
  return (
    <div role="status" className="mb-4 flex items-start gap-3 rounded-card border-2 bg-marigold-soft px-4 py-3 shadow-hard-sm">
      <Icon aria-hidden className="mt-0.5 h-5 w-5 shrink-0" strokeWidth={2.4} />
      <div className="text-sm">
        <p className="font-bold">{title}</p>
        <p className="text-muted">{body}</p>
      </div>
    </div>
  )
}

export default function LiveDemo() {
  const { t } = useT()
  const { shop, online, ready } = useShop()
  const chat = useChat()
  const products = useLiveQuery('/products', { refreshOn: ['product.created', 'forecast.updated', 'upload.confirmed'] })
  const jobs = useLiveQuery('/jobs', { params: { limit: 20 } })
  const noShop = ready && online && !shop

  return (
    <>
      <PageHeader
        title={t('demo.title')}
        marker={t('demo.titleMarker')}
        subtitle={shop ? t('demo.subtitleShop', { name: shop.name || `#${shop.id}`, city: shop.city || '—' }) : t('demo.subtitle')}
      />
      {ready && !online && <Callout icon={PlugZap} title={t('common.backendDown')} body={t('demo.offlineBody')} />}
      {noShop && <Callout icon={Store} title={t('demo.noShopTitle')} body={t('demo.noShopBody')} />}

      <div className="grid gap-5 xl:grid-cols-[minmax(360px,410px)_minmax(0,1fr)]">
        <ChatPanel chat={chat} disabled={!shop} className="h-[680px] xl:sticky xl:top-[4.75rem] xl:h-[calc(100vh-10.5rem)] xl:min-h-[560px]" />
        <div className="flex min-w-0 flex-col gap-5">
          <DemoControls chat={chat} jobs={jobs} disabled={!shop} />
          <KpiStrip products={products.data} loading={products.loading} />
          <div className="grid gap-5 lg:grid-cols-2">
            <StockBoard query={products} className="h-[460px]" />
            <ActivityFeed className="h-[460px]" />
          </div>
        </div>
      </div>
    </>
  )
}
