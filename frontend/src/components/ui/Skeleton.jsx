import { cx } from './cx'

export default function Skeleton({ className }) {
  return <span aria-hidden className={cx('block animate-pulse rounded-control bg-ink/10', className)} />
}
