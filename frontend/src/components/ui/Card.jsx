import { cx } from './cx'

export default function Card({ title, icon: Icon, actions, className, bodyClassName, children, as: Tag = 'section', ...rest }) {
  return (
    <Tag className={cx('card flex flex-col', className)} {...rest}>
      {(title || actions) && (
        <header className="flex items-center gap-2 border-b-2 px-4 py-3">
          {Icon && <Icon aria-hidden className="h-4 w-4 shrink-0" strokeWidth={2.4} />}
          {title && <h2 className="min-w-0 flex-1 truncate text-base font-bold">{title}</h2>}
          {actions && <div className="flex shrink-0 items-center gap-2">{actions}</div>}
        </header>
      )}
      <div className={cx('min-h-0 flex-1', bodyClassName ?? 'p-4')}>{children}</div>
    </Tag>
  )
}
