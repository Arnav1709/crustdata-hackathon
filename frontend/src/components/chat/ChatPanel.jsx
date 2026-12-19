import { Bot, MessageCircleDashed, Upload } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { useT } from '../../i18n'
import { formatLatency } from '../../lib/format'
import EmptyState from '../ui/EmptyState'
import Skeleton from '../ui/Skeleton'
import { cx } from '../ui/cx'
import Composer from './Composer'
import MessageBubble, { TypingBubble } from './MessageBubble'
import { buttonLabels } from './useChat'

const SUGGESTIONS = ['s1', 's2', 's3', 's4']

export default function ChatPanel({ chat, disabled, className }) {
  const { t } = useT()
  const scroller = useRef(null)
  const inputRef = useRef(null)
  const [hint, setHint] = useState(null)
  const [dragging, setDragging] = useState(false)
  const all = [...chat.messages, ...chat.temps]
  const labels = buttonLabels(chat.messages)
  const lastLatency = [...chat.messages].reverse().find((m) => m.payload?.direction === 'out' && m.payload?.latency_ms != null)?.payload.latency_ms

  useEffect(() => {
    const el = scroller.current
    if (el) el.scrollTo({ top: el.scrollHeight, behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' })
  }, [all.length, chat.typing])

  const onRequest = (kind) => {
    setHint(t(kind === 'contact' ? 'demo.chat.typePhone' : 'demo.chat.typeCity'))
    inputRef.current?.focus()
  }

  const onText = (text) => {
    setHint(null)
    return chat.sendText(text)
  }

  const onDrop = (e) => {
    e.preventDefault()
    setDragging(false)
    const file = e.dataTransfer.files?.[0]
    if (file && !disabled) chat.sendFile(file, { asVoice: file.type.startsWith('audio/') }).catch(() => {})
  }

  return (
    <section
      aria-label={t('demo.chat.title')}
      className={cx('relative flex flex-col overflow-hidden rounded-[2rem] border-3 bg-surface shadow-hard-lg', className)}
      onDragOver={(e) => {
        e.preventDefault()
        setDragging(true)
      }}
      onDragLeave={(e) => e.currentTarget.contains(e.relatedTarget) || setDragging(false)}
      onDrop={onDrop}
    >
      <header className="flex items-center gap-3 border-b-2 bg-surface px-4 pb-3 pt-4">
        <span className="relative grid h-11 w-11 shrink-0 place-items-center rounded-full border-2 bg-marigold text-on-fill">
          <Bot aria-hidden className="h-6 w-6" strokeWidth={2.2} />
          <span className="absolute -bottom-0.5 -right-0.5 h-3 w-3 rounded-full border-2 border-surface bg-jade" />
        </span>
        <div className="min-w-0 flex-1">
          <h2 className="truncate text-base font-extrabold leading-tight">{t('demo.chat.botName')}</h2>
          <p className={cx('truncate text-xs', chat.typing ? 'font-semibold text-jade-strong' : 'text-muted')} aria-live="polite">
            {chat.typing ? t('demo.chat.typing') : lastLatency != null ? t('demo.chat.lastReply', { latency: formatLatency(lastLatency) }) : t('demo.chat.online')}
          </p>
        </div>
      </header>

      <div ref={scroller} className="chat-wall flex min-h-0 flex-1 flex-col gap-2 overflow-y-auto px-3 py-4" aria-live="polite" aria-relevant="additions">
        {chat.loading && !all.length ? (
          <div className="flex flex-col gap-3">
            <Skeleton className="h-10 w-2/3" />
            <Skeleton className="ml-auto h-8 w-1/2" />
            <Skeleton className="h-16 w-3/4" />
          </div>
        ) : !all.length ? (
          <EmptyState icon={MessageCircleDashed} title={t('demo.chat.emptyTitle')} body={t('demo.chat.emptyBody')} compact className="my-auto" />
        ) : (
          all.map((m) => <MessageBubble key={m.id} message={m} labels={labels} onAction={(a) => chat.sendAction(a).catch(() => {})} onRequest={onRequest} disabled={disabled} />)
        )}
        {chat.typing && <TypingBubble />}
      </div>

      <div className="flex gap-1.5 overflow-x-auto border-t-2 bg-surface-2 px-3 py-2" role="group" aria-label={t('demo.chat.suggestions')}>
        {SUGGESTIONS.map((k) => (
          <button
            key={k}
            type="button"
            disabled={disabled}
            onClick={() => onText(t(`demo.chat.suggest.${k}`)).catch(() => {})}
            className="press shrink-0 rounded-full border-2 bg-surface px-2.5 py-1 text-xs font-semibold disabled:opacity-50"
          >
            {t(`demo.chat.suggest.${k}`)}
          </button>
        ))}
      </div>
      <Composer onText={onText} onFile={chat.sendFile} disabled={disabled} hint={hint} inputRef={inputRef} />

      {dragging && (
        <div className="pointer-events-none absolute inset-2 grid place-items-center rounded-[1.6rem] border-3 border-dashed bg-surface/90 text-center font-display font-bold">
          <span className="flex flex-col items-center gap-2">
            <Upload aria-hidden className="h-8 w-8" />
            {t('demo.chat.dropHere')}
          </span>
        </div>
      )}
    </section>
  )
}
