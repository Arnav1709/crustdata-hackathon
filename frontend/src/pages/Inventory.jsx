import { FileClock } from 'lucide-react'
import { useState } from 'react'
import ProductsTable from '../components/inventory/ProductsTable'
import ReviewModal from '../components/inventory/ReviewModal'
import UploadButton from '../components/inventory/UploadButton'
import UploadsCard from '../components/inventory/UploadsCard'
import KpiStrip from '../components/live/KpiStrip'
import Button from '../components/ui/Button'
import PageHeader from '../components/ui/PageHeader'
import { useLiveQuery } from '../hooks/useLiveQuery'
import { useShop } from '../hooks/useShop'
import { useT } from '../i18n'

const UPLOAD_EVENTS = ['upload.received', 'upload.progress', 'upload.parsed', 'upload.confirmed', 'upload.duplicate', 'upload.cancelled']

export default function Inventory() {
  const { t } = useT()
  const { shop } = useShop()
  const [reviewing, setReviewing] = useState(null)
  const products = useLiveQuery('/products', { refreshOn: ['product.created', 'upload.confirmed', 'forecast.updated'] })
  const uploads = useLiveQuery('/uploads', { refreshOn: UPLOAD_EVENTS })
  const pending = (Array.isArray(uploads.data) ? uploads.data : []).filter((u) => u.status === 'review')

  return (
    <>
      <PageHeader title={t('inventory.title')} marker={t('inventory.titleMarker')} subtitle={t('inventory.subtitle')} actions={<UploadButton disabled={!shop} />} />
      {pending.length > 0 && (
        <div role="status" className="mb-5 flex animate-pop-in flex-wrap items-center gap-3 rounded-card border-2 bg-marigold-soft px-4 py-3 shadow-hard-sm">
          <span className="grid h-9 w-9 shrink-0 place-items-center rounded-control border-2 bg-marigold text-on-fill">
            <FileClock aria-hidden className="h-5 w-5" strokeWidth={2.4} />
          </span>
          <div className="min-w-0 flex-1 text-sm">
            <p className="font-bold">{t(pending.length === 1 ? 'inventory.pending' : 'inventory.pendingMany', { n: pending.length })}</p>
            <p className="text-muted">{t('inventory.pendingBody')}</p>
          </div>
          <Button variant="marigold" onClick={() => setReviewing(pending[0].id)}>
            {t('inventory.review')}
          </Button>
        </div>
      )}
      <div className="flex flex-col gap-5">
        <KpiStrip products={products.data} loading={products.loading} />
        <div className="grid items-start gap-5 xl:grid-cols-[minmax(0,1fr)_340px]">
          <ProductsTable query={products} />
          <UploadsCard query={uploads} onReview={setReviewing} className="xl:sticky xl:top-[4.75rem]" />
        </div>
      </div>
      {reviewing && <ReviewModal key={reviewing} uploadId={reviewing} onClose={() => setReviewing(null)} />}
    </>
  )
}
