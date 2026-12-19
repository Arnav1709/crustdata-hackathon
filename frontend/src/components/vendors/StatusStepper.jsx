import { Check } from 'lucide-react'
import { useT } from '../../i18n'
import Badge from '../ui/Badge'
import { cx } from '../ui/cx'

const STEPS = ['sent', 'replied', 'approved', 'ordered', 'paid', 'delivered']

export default function StatusStepper({ status }) {
  const { t } = useT()
  if (status === 'cancelled' || status === 'expired') {
    return <Badge tone={status === 'expired' ? 'marigold' : 'neutral'}>{t(`vendors.status.${status}`)}</Badge>
  }
  const at = Math.max(0, STEPS.indexOf(status === 'drafted' ? 'sent' : status))
  return (
    <div className="flex items-center gap-2">
      <ol className="flex items-center" aria-label={t('vendors.quotes.progress')}>
        {STEPS.map((s, i) => {
          const done = i < at || status === 'delivered'
          const current = i === at && status !== 'delivered'
          return (
            <li key={s} className="flex items-center" aria-current={current ? 'step' : undefined} title={t(`vendors.step.${s}`)}>
              {i > 0 && <span aria-hidden className={cx('h-0.5 w-2.5', i <= at ? 'bg-ink' : 'bg-ink/20')} />}
              <span
                className={cx(
                  'grid h-5 w-5 place-items-center rounded-full border-2 text-[10px] font-bold',
                  done ? 'bg-jade text-on-fill' : current ? 'bg-marigold text-on-fill shadow-hard-xs' : 'border-ink/30 bg-surface text-muted',
                )}
              >
                {done ? <Check aria-hidden className="h-3 w-3" strokeWidth={3.2} /> : i + 1}
                <span className="sr-only">{t(`vendors.step.${s}`)}</span>
              </span>
            </li>
          )
        })}
      </ol>
      <span className="whitespace-nowrap text-xs font-semibold">{t(`vendors.step.${STEPS[at]}`)}</span>
    </div>
  )
}
