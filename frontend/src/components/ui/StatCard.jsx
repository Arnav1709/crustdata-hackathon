import { cx } from './cx'
import Skeleton from './Skeleton'

const ICON_BG = {
  jade: 'bg-jade',
  marigold: 'bg-marigold',
  chili: 'bg-chili',
  violet: 'bg-violet',
  sky: 'bg-sky',
  neutral: 'bg-surface-2',
}

export default function StatCard({ label, value, hint, icon: Icon, tone = 'neutral', loading, className }) {
  return (
    <div className={cx('card flex items-center gap-3 p-3', className)}>
      {Icon && (
        <span className={cx('grid h-10 w-10 shrink-0 place-items-center rounded-control border-2 text-on-fill', ICON_BG[tone])}>
          <Icon aria-hidden className="h-5 w-5" strokeWidth={2.4} />
        </span>
      )}
      <div className="min-w-0">
        <p className="truncate text-xs font-semibold uppercase tracking-wide text-muted">{label}</p>
        {loading ? (
          <Skeleton className="mt-1 h-6 w-16" />
        ) : (
          <p className="truncate font-display text-xl font-extrabold tabular-nums leading-tight">{value}</p>
        )}
        {hint && <p className="truncate text-xs text-muted">{hint}</p>}
      </div>
    </div>
  )
}
