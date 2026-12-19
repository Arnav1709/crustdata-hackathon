import { cx } from './cx'

function stockTone(qty, reorderPoint) {
  if (qty <= 0) return 'chili'
  if (reorderPoint != null && qty <= reorderPoint) return 'marigold'
  return 'jade'
}

const FILL = { chili: 'bg-chili', marigold: 'bg-marigold', jade: 'bg-jade' }

export default function StockBar({ value, max, reorderPoint, label, className }) {
  const top = Math.max(max || 0, value || 0, 1)
  const pct = Math.min(100, Math.max(0, ((value || 0) / top) * 100))
  const tone = stockTone(value || 0, reorderPoint)
  return (
    <div
      role="meter"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={top}
      aria-valuenow={value || 0}
      className={cx('relative h-3 w-full overflow-hidden rounded-full border-2 bg-surface-2', className)}
    >
      <div
        className={cx('h-full rounded-full border-r-2 transition-[width,background-color] duration-700 ease-out', FILL[tone], pct === 0 && 'border-r-0')}
        style={{ width: `${pct}%` }}
      />
      {reorderPoint != null && reorderPoint > 0 && reorderPoint < top && (
        <span aria-hidden className="absolute inset-y-0 w-0.5 bg-ink/70" style={{ left: `${(reorderPoint / top) * 100}%` }} />
      )}
    </div>
  )
}
