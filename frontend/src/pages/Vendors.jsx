import FindVendors from '../components/vendors/FindVendors'
import OrdersCard from '../components/vendors/OrdersCard'
import PriceList from '../components/vendors/PriceList'
import QuoteBoard from '../components/vendors/QuoteBoard'
import VendorList from '../components/vendors/VendorList'
import PageHeader from '../components/ui/PageHeader'
import { useLiveQuery } from '../hooks/useLiveQuery'
import { useT } from '../i18n'

export default function Vendors() {
  const { t } = useT()
  const products = useLiveQuery('/products', { refreshOn: ['product.created', 'forecast.updated'] })
  const vendors = useLiveQuery('/vendors', { refreshOn: ['vendor.search', 'quote.updated'] })
  const quotes = useLiveQuery('/quotes', { refreshOn: ['quote.updated', 'vendor.search'] })
  const prices = useLiveQuery('/vendors/prices', { refreshOn: ['vendor.search', 'forecast.updated', 'product.created'] })
  return (
    <>
      <PageHeader title={t('vendors.title')} marker={t('vendors.titleMarker')} subtitle={t('vendors.subtitle')} />
      <div className="grid gap-5 xl:grid-cols-[minmax(0,1fr)_360px]">
        <div className="flex min-w-0 flex-col gap-5">
          <OrdersCard query={quotes} />
          <PriceList query={prices} />
          <FindVendors products={Array.isArray(products.data) ? products.data : []} loading={products.loading} />
          <QuoteBoard query={quotes} />
        </div>
        <VendorList query={vendors} className="xl:sticky xl:top-[4.75rem] xl:max-h-[calc(100vh-6.5rem)]" />
      </div>
    </>
  )
}
