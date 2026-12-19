import { AlertCircle, Check, CheckCheck, ExternalLink, FileText, Image, Loader2, MapPin, Mic, Phone, Send, Zap } from 'lucide-react'
import { useT } from '../../i18n'
import { formatDuration, formatLatency, formatTime, isSafeHref, parseTs } from '../../lib/format'
import { cx } from '../ui/cx'
import RichText from './RichText'

const FILE_ICON = { voice: Mic, audio: Mic, photo: Image, document: FileText, contact: Phone, location: MapPin }

function LatencyChip({ ms, timings }) {
  const { t } = useT()
  const tone = ms < 3000 ? 'bg-jade-soft text-jade-strong' : ms < 5000 ? 'bg-marigold-soft text-marigold-strong' : 'bg-chili-soft text-chili-strong'
  const detail = timings && Object.entries(timings).map(([k, v]) => `${k} ${formatLatency(v)}`).join(' · ')
  return (
    <span
      title={detail ? `${t('demo.chat.latency')}: ${detail}` : t('demo.chat.latency')}
      aria-label={`${t('demo.chat.latency')} ${formatLatency(ms)}`}
      className={cx('inline-flex items-center gap-0.5 rounded-full border-1.5 px-1.5 text-[10px] font-bold tabular-nums leading-4', tone)}
    >
      <Zap aria-hidden className="h-2.5 w-2.5" strokeWidth={3} />
      {formatLatency(ms)}
    </span>
  )
}

function Attachment({ kind, fileName, transcript, durationS }) {
  const { t } = useT()
  const Icon = FILE_ICON[kind] || FileText
  const voice = kind === 'voice' || kind === 'audio'
  return (
    <div className="mb-1 flex flex-col gap-1">
      <div className="flex items-center gap-2">
        <span className="grid h-8 w-8 shrink-0 place-items-center rounded-full border-2 bg-marigold text-on-fill">
          <Icon aria-hidden className="h-4 w-4" strokeWidth={2.4} />
        </span>
        {voice ? (
          <span className="flex items-end gap-[2px]" aria-label={t('demo.chat.voiceNote')}>
            {[5, 9, 13, 7, 11, 15, 9, 6, 12, 8, 14, 10, 6, 9, 5].map((h, i) => (
              <span key={i} className="w-[3px] rounded-full bg-current opacity-60" style={{ height: h }} />
            ))}
            {durationS != null && <span className="ml-2 text-xs tabular-nums opacity-70">{formatDuration(durationS)}</span>}
          </span>
        ) : (
          <span className="min-w-0 truncate text-sm font-semibold">{fileName || t(`demo.chat.kind.${kind}`)}</span>
        )}
      </div>
      {transcript && (
        <p className="border-l-2 border-ink/30 pl-2 text-[13px] italic opacity-80">
          <span className="sr-only">{t('demo.chat.transcript')}: </span>“{transcript}”
        </p>
      )}
    </div>
  )
}

function ReplyButtons({ rows, onAction, onRequest, disabled }) {
  const { t } = useT()
  const base = 'press flex min-h-9 flex-1 items-center justify-center gap-1.5 rounded-control border-2 bg-surface px-2 py-1.5 text-center text-13 font-semibold text-sky-strong shadow-hard-xs'
  return (
    <div className="mt-1.5 flex flex-col gap-1.5">
      {rows.map((row, r) => (
        <div key={r} className="flex gap-1.5">
          {row.map((b, i) => {
            if (b.url && isSafeHref(b.url)) {
              return (
                <a key={i} href={b.url} target="_blank" rel="noopener noreferrer" className={base}>
                  <span className="min-w-0 truncate">{b.text}</span>
                  <ExternalLink aria-hidden className="h-3 w-3 shrink-0" strokeWidth={2.6} />
                  <span className="sr-only">({t('demo.chat.opensNewTab')})</span>
                </a>
              )
            }
            if (b.request) {
              const Icon = b.request === 'contact' ? Phone : MapPin
              return (
                <button key={i} type="button" className={base} onClick={() => onRequest(b.request)}>
                  <Icon aria-hidden className="h-3.5 w-3.5 shrink-0" strokeWidth={2.6} />
                  <span className="min-w-0 truncate">{b.text}</span>
                </button>
              )
            }
            return (
              <button key={i} type="button" className={base} disabled={disabled || !b.action} onClick={() => onAction(b.action)}>
                <span className="min-w-0 truncate">{b.text}</span>
              </button>
            )
          })}
        </div>
      ))}
    </div>
  )
}

export default function MessageBubble({ message, labels, onAction, onRequest, disabled }) {
  const { lang, t } = useT()
  const m = message.payload || message
  const mine = m.direction === 'in'
  const temp = String(message.id).startsWith('tmp-')

  if (mine && m.kind === 'callback') {
    return (
      <div className="flex justify-center">
        <span className="rounded-full bg-ink/10 px-2.5 py-0.5 text-[11px] font-medium text-muted">
          {t('demo.chat.tapped', { text: m.text || labels?.[m.action] || m.action || '?' })}
        </span>
      </div>
    )
  }

  const hasFile = m.kind && !['text', 'command', 'callback', 'image'].includes(m.kind)
  const ts = parseTs(message.created_at)
  return (
    <div className={cx('flex animate-pop-in', mine ? 'justify-end' : 'justify-start')}>
      <div className={cx('flex max-w-[86%] flex-col', mine ? 'items-end' : 'items-start')}>
        <div
          className={cx(
            'relative rounded-2xl border-2 px-3 py-2 text-sm shadow-hard-xs',
            mine ? 'rounded-br-md bg-jade-soft' : 'rounded-bl-md bg-surface',
            message.failed && 'border-chili',
          )}
        >
          {m.image?.startsWith('data:image/') && (
            <img src={m.image} alt={t('demo.chat.kind.photo')} className="mb-1.5 w-full max-w-[20rem] rounded-xl border-2" />
          )}
          {hasFile && <Attachment kind={m.kind} fileName={m.file_name} transcript={m.transcript} durationS={message.durationS} />}
          {m.text && (mine ? <p className="whitespace-pre-wrap break-words">{m.text}</p> : <RichText text={m.text} />)}
          <div className="mt-0.5 flex items-center justify-end gap-1.5 text-[10px] text-muted">
            {m.channel === 'telegram' && <Send aria-label="Telegram" className="h-2.5 w-2.5" />}
            {!mine && m.latency_ms != null && <LatencyChip ms={m.latency_ms} timings={m.timings} />}
            {ts && <time dateTime={ts.toISOString()}>{formatTime(ts, lang)}</time>}
            {mine &&
              (message.failed ? (
                <AlertCircle aria-label={t('demo.chat.notSent')} className="h-3 w-3 text-chili" />
              ) : temp ? (
                <Loader2 aria-label={t('demo.chat.sending')} className="h-3 w-3 animate-spin" />
              ) : m.channel === 'web' ? (
                <CheckCheck aria-hidden className="h-3 w-3 text-jade-strong" />
              ) : (
                <Check aria-hidden className="h-3 w-3" />
              ))}
          </div>
        </div>
        {!mine && m.buttons?.length > 0 && (
          <div className="w-full min-w-[14rem]">
            <ReplyButtons rows={m.buttons} onAction={onAction} onRequest={onRequest} disabled={disabled} />
          </div>
        )}
      </div>
    </div>
  )
}

export function TypingBubble() {
  const { t } = useT()
  return (
    <div className="flex animate-fade-in justify-start" role="status" aria-label={t('demo.chat.typing')}>
      <div className="flex items-center gap-1 rounded-2xl rounded-bl-md border-2 bg-surface px-3.5 py-3 shadow-hard-xs">
        {[0, 1, 2].map((i) => (
          <span key={i} className="h-1.5 w-1.5 animate-blink rounded-full bg-ink" style={{ animationDelay: `${i * 160}ms` }} />
        ))}
      </div>
    </div>
  )
}
