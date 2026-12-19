import { cx } from './cx'

const VARIANTS = {
  primary: 'bg-accent text-accent-fg shadow-hard-sm',
  secondary: 'bg-surface text-fg shadow-hard-sm',
  marigold: 'bg-marigold text-on-fill shadow-hard-sm',
  violet: 'bg-violet text-on-fill shadow-hard-sm',
  danger: 'bg-chili text-on-fill shadow-hard-sm',
  ghost: 'border-transparent bg-transparent text-fg hover:bg-surface-2',
}
const SIZES = {
  sm: 'h-8 px-3 text-13 gap-1.5',
  md: 'h-10 px-4 text-sm gap-2',
  lg: 'h-12 px-5 text-base gap-2',
  icon: 'h-10 w-10 justify-center',
  'icon-sm': 'h-8 w-8 justify-center',
}

export default function Button({ variant = 'secondary', size = 'md', icon: Icon, loading, className, children, type = 'button', ...rest }) {
  return (
    <button
      type={type}
      className={cx(
        'press inline-flex select-none items-center whitespace-nowrap rounded-control border-2 font-semibold',
        'disabled:cursor-not-allowed disabled:opacity-50',
        VARIANTS[variant],
        SIZES[size],
        className,
      )}
      disabled={loading || rest.disabled}
      aria-busy={loading || undefined}
      {...rest}
    >
      {Icon && <Icon aria-hidden className={cx('h-4 w-4 shrink-0', loading && 'animate-spin')} strokeWidth={2.4} />}
      {children}
    </button>
  )
}
