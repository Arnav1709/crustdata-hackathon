import { CheckCircle2, Clock, Cog, Loader2, XCircle } from 'lucide-react'
import { useEffect, useState } from 'react'
import { useEvents } from '../../hooks/useEventStream'
import { useT } from '../../i18n'
import { cx } from '../ui/cx'

const LINGER_MS = 5000
const STATUS = {
  pending: { icon: Clock, cls: 'bg-surface-2' },
  running: { icon: Loader2, cls: 'bg-sky-soft text-sky-strong', spin: true },
  done: { icon: CheckCircle2, cls: 'bg-jade-soft text-jade-strong' },
  failed: { icon: XCircle, cls: 'bg-chili-soft text-chili-strong' },
}

// Running jobs from GET /api/jobs, kept current by job.updated; finished ones linger briefly.
export default function JobsTicker({ initial }) {
  const { t } = useT()
  const [jobs, setJobs] = useState({})
  const [now, setNow] = useState(() => Date.now())

  useEvents(['job.updated'], (e) => {
    const p = e.payload || {}
    setJobs((j) => ({ ...j, [p.job_id]: { id: p.job_id, job_type: p.job_type, status: p.status, at: Date.now() } }))
  })

  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(id)
  }, [])

  const merged = { ...Object.fromEntries((Array.isArray(initial) ? initial : []).filter((j) => ['pending', 'running'].includes(j.status)).map((j) => [j.id, j])), ...jobs }
  const visible = Object.values(merged)
    .filter((j) => ['pending', 'running'].includes(j.status) || (j.at && now - j.at < LINGER_MS))
    .sort((a, b) => b.id - a.id)
    .slice(0, 6)

  return (
    <div className="flex min-h-9 flex-wrap items-center gap-2" aria-live="polite">
      <span className="flex items-center gap-1.5 text-xs font-bold uppercase tracking-wide text-muted">
        <Cog aria-hidden className={cx('h-3.5 w-3.5', visible.some((j) => j.status === 'running') && 'animate-spin')} />
        {t('demo.jobs.title')}
      </span>
      {visible.length === 0 ? (
        <span className="text-13 text-muted">{t('demo.jobs.idle')}</span>
      ) : (
        visible.map((j) => {
          const s = STATUS[j.status] || STATUS.pending
          return (
            <span key={j.id} className={cx('inline-flex animate-pop-in items-center gap-1.5 rounded-full border-1.5 px-2 py-0.5 text-xs font-semibold', s.cls)}>
              <s.icon aria-hidden className={cx('h-3 w-3', s.spin && 'animate-spin')} strokeWidth={2.6} />
              <span className="font-mono">{j.job_type}</span>
              <span className="sr-only">{t(`demo.jobStatus.${j.status}`)}</span>
            </span>
          )
        })
      )}
    </div>
  )
}
