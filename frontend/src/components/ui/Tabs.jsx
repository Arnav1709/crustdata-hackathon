import { useRef } from 'react'
import { cx } from './cx'

// tabs: [{ id, label }]; the panel is rendered by the caller.
export default function Tabs({ tabs, value, onChange, label, className }) {
  const refs = useRef({})
  const onKey = (e, i) => {
    const step = { ArrowRight: 1, ArrowLeft: -1 }[e.key]
    if (!step) return
    const next = tabs[(i + step + tabs.length) % tabs.length]
    onChange(next.id)
    refs.current[next.id]?.focus()
  }
  return (
    <div role="tablist" aria-label={label} className={cx('inline-flex max-w-full gap-1 overflow-x-auto rounded-control border-2 bg-surface-2 p-1', className)}>
      {tabs.map((tab, i) => {
        const active = tab.id === value
        return (
          <button
            key={tab.id}
            ref={(el) => (refs.current[tab.id] = el)}
            type="button"
            role="tab"
            aria-selected={active}
            tabIndex={active ? 0 : -1}
            onClick={() => onChange(tab.id)}
            onKeyDown={(e) => onKey(e, i)}
            className={cx(
              'shrink-0 whitespace-nowrap rounded-[7px] px-3 py-1 text-13 font-semibold transition-colors',
              active ? 'border-2 bg-surface shadow-hard-xs' : 'border-2 border-transparent text-muted hover:text-fg',
            )}
          >
            {tab.label}
          </button>
        )
      })}
    </div>
  )
}
