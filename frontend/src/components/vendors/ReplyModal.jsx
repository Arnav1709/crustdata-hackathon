import { MessageSquareReply } from 'lucide-react'
import { useState } from 'react'
import { useT } from '../../i18n'
import { api } from '../../lib/api'
import Button from '../ui/Button'
import Modal from '../ui/Modal'
import { useToast } from '../ui/Toast'

// Remount (key) per quote to reset the text.
export default function ReplyModal({ quote, onClose, onSaved }) {
  const { t } = useT()
  const toast = useToast()
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)

  const save = async (e) => {
    e?.preventDefault()
    setBusy(true)
    try {
      await api.post(`/quotes/${quote.id}/reply`, { text })
      toast({ title: t('vendors.reply.saved'), tone: 'jade' })
      onSaved?.()
      onClose()
    } catch (err) {
      const body = err.status === 422 ? t('vendors.reply.noPrice') : err.status ? err.message : t('common.backendDown')
      toast({ title: t('vendors.quotes.failed'), body, tone: 'chili' })
    } finally {
      setBusy(false)
    }
  }

  return (
    <Modal
      open={Boolean(quote)}
      onClose={onClose}
      title={quote ? t('vendors.reply.title', { name: quote.vendor.name }) : ''}
      footer={
        <Button variant="primary" icon={MessageSquareReply} loading={busy} disabled={!text.trim()} onClick={save}>
          {t('vendors.reply.save')}
        </Button>
      }
    >
      <form onSubmit={save} className="flex flex-col gap-2">
        <label htmlFor="vendor-reply" className="text-sm font-semibold">
          {t('vendors.reply.label')}
        </label>
        <textarea
          id="vendor-reply"
          rows={4}
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder={t('vendors.reply.placeholder')}
          className="w-full rounded-control border-2 bg-bg px-3 py-2 text-sm focus:outline-none focus-visible:ring-2 focus-visible:ring-jade"
          autoFocus
        />
        <p className="text-xs text-muted">{t('vendors.reply.hint')}</p>
      </form>
    </Modal>
  )
}
