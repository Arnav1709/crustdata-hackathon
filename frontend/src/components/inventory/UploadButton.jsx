import { Upload } from 'lucide-react'
import { useRef, useState } from 'react'
import { useT } from '../../i18n'
import { api } from '../../lib/api'
import Button from '../ui/Button'
import { useToast } from '../ui/Toast'

const ACCEPT = '.pdf,.xlsx,.xls,.csv,image/jpeg,image/png,image/webp'

// Files go through the bot like any chat upload, so the reply and review flow are the same.
export default function UploadButton({ disabled }) {
  const { t } = useT()
  const toast = useToast()
  const input = useRef(null)
  const [busy, setBusy] = useState(false)

  const send = async (files) => {
    setBusy(true)
    try {
      for (const file of files) await api.upload('/chat/upload', file)
      toast({ title: t('inventory.uploadSent'), body: t('inventory.uploadSentBody'), tone: 'jade' })
    } catch (err) {
      toast({ title: t('inventory.uploadFailed'), body: err.status ? err.message : t('common.backendDown'), tone: 'chili' })
    } finally {
      setBusy(false)
      if (input.current) input.current.value = ''
    }
  }

  return (
    <>
      <input ref={input} type="file" accept={ACCEPT} multiple hidden onChange={(e) => e.target.files?.length && send([...e.target.files])} />
      <Button variant="primary" icon={Upload} loading={busy} disabled={disabled} onClick={() => input.current?.click()}>
        {t('inventory.upload')}
      </Button>
    </>
  )
}
