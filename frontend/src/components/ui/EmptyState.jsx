import { Inbox } from 'lucide-react'
import { cx } from './cx'

export default function EmptyState({ icon: Icon = Inbox, title, body, action, className, compact }) {
  return (
    <div className={cx('flex flex-col items-center justify-center text-center', compact ? 'gap-1.5 py-6' : 'gap-3 py-12', className)}>
      <span className="grid h-12 w-12 -rotate-3 place-items-center rounded-card border-2 bg-marigold-soft shadow-hard-xs">
        <Icon aria-hidden className="h-6 w-6" strokeWidth={2.2} />
      </span>
      {title && <p className="font-display text-base font-bold">{title}</p>}
      {body && <p className="max-w-xs text-sm text-muted">{body}</p>}
      {action}
    </div>
  )
}
