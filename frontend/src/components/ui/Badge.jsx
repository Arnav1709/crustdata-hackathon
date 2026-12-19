import { cx, TONES } from './cx'

export default function Badge({ tone = 'neutral', icon: Icon, className, children, ...rest }) {
  return (
    <span
      className={cx(
        'inline-flex items-center gap-1 whitespace-nowrap rounded-full border-1.5 px-2 py-0.5 text-xs font-semibold',
        TONES[tone],
        className,
      )}
      {...rest}
    >
      {Icon && <Icon aria-hidden className="h-3 w-3" strokeWidth={2.6} />}
      {children}
    </span>
  )
}
