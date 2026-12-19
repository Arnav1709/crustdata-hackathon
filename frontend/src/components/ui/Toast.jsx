import { CheckCircle2, Info, TriangleAlert, X } from 'lucide-react'
import { createContext, useCallback, useContext, useMemo, useState } from 'react'
import { useT } from '../../i18n'
import { uid } from '../../lib/api'
import { cx } from './cx'

const ToastContext = createContext(() => {})
const ICONS = { jade: CheckCircle2, chili: TriangleAlert, marigold: TriangleAlert, sky: Info }
const BG = { jade: 'bg-jade', chili: 'bg-chili', marigold: 'bg-marigold', sky: 'bg-sky' }

export function ToastProvider({ children }) {
  const [toasts, setToasts] = useState([])
  const { t } = useT()

  const dismiss = useCallback((id) => setToasts((list) => list.filter((x) => x.id !== id)), [])
  const toast = useCallback(
    ({ title, body, tone = 'jade', ms = 3500 }) => {
      const id = uid()
      setToasts((list) => [...list.slice(-3), { id, title, body, tone }])
      setTimeout(() => dismiss(id), ms)
    },
    [dismiss],
  )
  const value = useMemo(() => toast, [toast])

  return (
    <ToastContext.Provider value={value}>
      {children}
      <div aria-live="polite" className="pointer-events-none fixed bottom-4 right-4 z-50 flex w-80 max-w-[calc(100vw-2rem)] flex-col gap-2">
        {toasts.map((x) => {
          const Icon = ICONS[x.tone] || Info
          return (
            <div key={x.id} role="status" className="card pointer-events-auto flex animate-pop-in items-start gap-3 p-3">
              <span className={cx('grid h-7 w-7 shrink-0 place-items-center rounded-full border-2 text-on-fill', BG[x.tone])}>
                <Icon aria-hidden className="h-4 w-4" strokeWidth={2.6} />
              </span>
              <div className="min-w-0 flex-1 text-sm">
                <p className="font-semibold">{x.title}</p>
                {x.body && <p className="text-muted">{x.body}</p>}
              </div>
              <button type="button" onClick={() => dismiss(x.id)} aria-label={t('common.close')} className="rounded p-0.5 text-muted hover:text-fg">
                <X aria-hidden className="h-4 w-4" />
              </button>
            </div>
          )
        })}
      </div>
    </ToastContext.Provider>
  )
}

export function useToast() {
  return useContext(ToastContext)
}
