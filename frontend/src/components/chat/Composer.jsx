import { Mic, Paperclip, SendHorizontal, Square, Trash2 } from 'lucide-react'
import { useRef, useState } from 'react'
import { useT } from '../../i18n'
import { formatDuration } from '../../lib/format'
import { useToast } from '../ui/Toast'
import { cx } from '../ui/cx'
import { useRecorder } from './useRecorder'

const ACCEPT = '.pdf,.xlsx,.xls,.csv,image/*,audio/*,.ogg,.oga,.opus'
const iconBtn = 'press grid h-10 w-10 shrink-0 place-items-center rounded-full border-2 disabled:opacity-40'

export default function Composer({ onText, onFile, disabled, hint, inputRef }) {
  const { t } = useT()
  const toast = useToast()
  const [text, setText] = useState('')
  const fileRef = useRef(null)
  const rec = useRecorder()

  const submit = (e) => {
    e.preventDefault()
    const value = text.trim()
    if (!value || disabled) return
    setText('')
    onText(value).catch(() => {})
  }

  const pickFile = (e) => {
    const file = e.target.files?.[0]
    e.target.value = ''
    if (file) onFile(file, { asVoice: file.type.startsWith('audio/') || /\.(ogg|oga|opus)$/i.test(file.name) }).catch(() => {})
  }

  const startRec = async () => {
    try {
      await rec.start()
    } catch {
      toast({ title: t('demo.chat.micDenied'), tone: 'marigold' })
    }
  }

  const stopRec = async () => {
    const secs = rec.seconds
    const file = await rec.stop()
    if (file) onFile(file, { asVoice: true, durationS: secs }).catch(() => {})
  }

  if (rec.recording) {
    return (
      <div className="flex items-center gap-2 border-t-2 bg-surface px-3 py-2.5">
        <button type="button" onClick={rec.cancel} aria-label={t('demo.chat.cancelRecording')} className={cx(iconBtn, 'bg-surface')}>
          <Trash2 aria-hidden className="h-4 w-4" strokeWidth={2.4} />
        </button>
        <div className="flex flex-1 items-center gap-2 text-sm font-semibold" role="status">
          <span className="h-2.5 w-2.5 animate-pulse rounded-full bg-chili" />
          {t('demo.chat.recording')} <span className="tabular-nums">{formatDuration(rec.seconds)}</span>
        </div>
        <button type="button" onClick={stopRec} aria-label={t('demo.chat.sendRecording')} className={cx(iconBtn, 'bg-chili text-on-fill')}>
          <Square aria-hidden className="h-3.5 w-3.5 fill-current" strokeWidth={2.4} />
        </button>
      </div>
    )
  }

  return (
    <form onSubmit={submit} className="flex items-center gap-2 border-t-2 bg-surface px-3 py-2.5">
      <input ref={fileRef} type="file" accept={ACCEPT} className="hidden" onChange={pickFile} tabIndex={-1} />
      <button type="button" disabled={disabled} onClick={() => fileRef.current?.click()} aria-label={t('demo.chat.attach')} title={t('demo.chat.attach')} className={cx(iconBtn, 'bg-surface')}>
        <Paperclip aria-hidden className="h-4 w-4" strokeWidth={2.4} />
      </button>
      <label className="min-w-0 flex-1">
        <span className="sr-only">{t('demo.chat.message')}</span>
        <input
          ref={inputRef}
          value={text}
          onChange={(e) => setText(e.target.value)}
          disabled={disabled}
          placeholder={hint || t('demo.chat.placeholder')}
          autoComplete="off"
          className="h-10 w-full rounded-full border-2 bg-bg px-4 text-sm placeholder:text-muted focus:outline-none focus-visible:ring-2 focus-visible:ring-jade disabled:opacity-60"
        />
      </label>
      {text.trim() || !rec.supported ? (
        <button type="submit" disabled={disabled || !text.trim()} aria-label={t('demo.chat.send')} className={cx(iconBtn, 'bg-accent text-accent-fg shadow-hard-xs')}>
          <SendHorizontal aria-hidden className="h-4 w-4" strokeWidth={2.4} />
        </button>
      ) : (
        <button type="button" disabled={disabled} onClick={startRec} aria-label={t('demo.chat.record')} title={t('demo.chat.record')} className={cx(iconBtn, 'bg-marigold text-on-fill shadow-hard-xs')}>
          <Mic aria-hidden className="h-4 w-4" strokeWidth={2.4} />
        </button>
      )}
    </form>
  )
}
