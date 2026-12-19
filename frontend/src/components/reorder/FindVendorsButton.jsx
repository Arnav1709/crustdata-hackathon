import { Search } from 'lucide-react'
import { useState } from 'react'
import { useT } from '../../i18n'
import { api } from '../../lib/api'
import Button from '../ui/Button'
import { useToast } from '../ui/Toast'

// Same path as the bot's [Find vendors] button: the vendors feature replies in the chat.
export default function FindVendorsButton({ productId, variant = 'secondary', className }) {
  const { t } = useT()
  const toast = useToast()
  const [busy, setBusy] = useState(false)
  const run = async () => {
    setBusy(true)
    try {
      await api.post('/chat/action', { action: `vendors.find:${productId}` })
      toast({ title: t('reorder.vendorsAsked'), body: t('reorder.vendorsAskedBody'), tone: 'sky' })
    } catch (err) {
      toast({ title: t('reorder.vendorsFailed'), body: err.status ? err.message : t('common.backendDown'), tone: 'chili' })
    } finally {
      setBusy(false)
    }
  }
  return (
    <Button size="sm" variant={variant} icon={Search} loading={busy} onClick={run} className={className}>
      {t('reorder.findVendors')}
    </Button>
  )
}
