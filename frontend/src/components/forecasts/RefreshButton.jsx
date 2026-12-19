import { RefreshCw } from 'lucide-react'
import { useState } from 'react'
import { useT } from '../../i18n'
import { api } from '../../lib/api'
import Button from '../ui/Button'
import { useToast } from '../ui/Toast'

export default function RefreshButton() {
  const { t } = useT()
  const toast = useToast()
  const [busy, setBusy] = useState(false)
  const run = async () => {
    setBusy(true)
    try {
      await api.post('/forecasts/refresh')
      toast({ title: t('forecasts.refreshQueued'), tone: 'jade' })
    } catch (err) {
      toast({ title: t('forecasts.refreshFailed'), body: err.status ? err.message : t('common.backendDown'), tone: 'chili' })
    } finally {
      setBusy(false)
    }
  }
  return (
    <Button size="sm" icon={RefreshCw} loading={busy} onClick={run}>
      {t('forecasts.refresh')}
    </Button>
  )
}
