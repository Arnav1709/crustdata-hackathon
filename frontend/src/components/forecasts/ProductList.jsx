import { CloudSun, Search } from 'lucide-react'
import { useState } from 'react'
import { useT } from '../../i18n'
import DaysLeft from '../reorder/DaysLeft'
import Card from '../ui/Card'
import { cx } from '../ui/cx'
import AccuracyBadge from './AccuracyBadge'
import ModelChip from './ModelChip'

export default function ProductList({ rows, selected, onSelect, className }) {
  const { t } = useT()
  const [filter, setFilter] = useState('')
  const q = filter.trim().toLowerCase()
  const visible = rows.filter((r) => !q || r.name.toLowerCase().includes(q))
  return (
    <Card
      title={t('forecasts.products')}
      className={className}
      bodyClassName="flex min-h-0 flex-col"
      actions={
        <label className="relative">
          <span className="sr-only">{t('forecasts.search')}</span>
          <Search aria-hidden className="pointer-events-none absolute left-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted" />
          <input
            value={filter}
            onChange={(e) => setFilter(e.target.value)}
            placeholder={t('forecasts.search')}
            className="h-8 w-36 rounded-control border-2 bg-bg pl-7 pr-2 text-13 focus:outline-none focus-visible:ring-2 focus-visible:ring-jade"
          />
        </label>
      }
    >
      <ul className="min-h-0 flex-1 divide-y divide-ink/10 overflow-y-auto">
        {visible.map((r) => {
          const active = r.product_id === selected
          return (
            <li key={r.product_id}>
              <button
                type="button"
                onClick={() => onSelect(r.product_id)}
                aria-current={active ? 'true' : undefined}
                className={cx(
                  'flex w-full flex-col gap-1 px-4 py-2 text-left transition-colors',
                  active ? 'bg-marigold-soft' : 'hover:bg-surface-2',
                )}
              >
                <span className="flex items-center gap-2">
                  <span className={cx('min-w-0 flex-1 truncate text-sm', active ? 'font-bold' : 'font-semibold')}>{r.name}</span>
                  {r.reasons.length > 0 && <CloudSun aria-label={t('forecasts.drivers.title')} className="h-4 w-4 shrink-0 text-violet-strong" strokeWidth={2.4} />}
                  <DaysLeft days={r.days_to_stockout} />
                </span>
                <span className="flex items-center justify-between gap-2">
                  <ModelChip model={r.model} />
                  <AccuracyBadge pct={r.accuracy_pct} volume={r.backtest_volume} compact />
                </span>
              </button>
            </li>
          )
        })}
      </ul>
    </Card>
  )
}
