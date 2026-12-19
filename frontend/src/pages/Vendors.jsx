import { Store } from 'lucide-react'
import EmptyState from '../components/ui/EmptyState'
import PageHeader from '../components/ui/PageHeader'
import { useT } from '../i18n'

// Placeholder: the owning task overwrites this file.
export default function Vendors() {
  const { t } = useT()
  const title = t('common.nav.vendors')
  return (
    <>
      <PageHeader title={title} marker={title} />
      <div className="card">
        <EmptyState icon={Store} title={t('common.stub.title')} body={t('common.stub.body')} />
      </div>
    </>
  )
}
