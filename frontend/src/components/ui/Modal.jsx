import { X } from 'lucide-react'
import { useEffect, useId, useRef } from 'react'
import { useT } from '../../i18n'
import { cx } from './cx'

// Native <dialog>: focus trap, Esc and top layer for free.
export default function Modal({ open, onClose, title, children, footer, className }) {
  const ref = useRef(null)
  const { t } = useT()
  const titleId = useId()

  useEffect(() => {
    const d = ref.current
    if (!d) return
    if (open && !d.open) d.showModal()
    if (!open && d.open) d.close()
  }, [open])

  return (
    <dialog
      ref={ref}
      onClose={onClose}
      onClick={(e) => e.target === ref.current && onClose?.()}
      aria-labelledby={titleId}
      className={cx(
        'w-[min(36rem,calc(100vw-2rem))] rounded-card border-2 bg-surface p-0 text-fg shadow-hard-lg backdrop:bg-ink/40 open:animate-pop-in',
        className,
      )}
    >
      {open && (
        <div className="flex max-h-[85vh] flex-col">
          <header className="flex items-center gap-2 border-b-2 px-5 py-3">
            <h2 id={titleId} className="flex-1 text-lg font-bold">{title}</h2>
            <button type="button" onClick={onClose} aria-label={t('common.close')} className="press grid h-8 w-8 place-items-center rounded-control border-2 bg-surface">
              <X aria-hidden className="h-4 w-4" strokeWidth={2.6} />
            </button>
          </header>
          <div className="overflow-y-auto px-5 py-4">{children}</div>
          {footer && <footer className="flex justify-end gap-2 border-t-2 px-5 py-3">{footer}</footer>}
        </div>
      )}
    </dialog>
  )
}
