import { useT } from '../../i18n'
import Badge from '../ui/Badge'

// Fewer units than this in the 14-day backtest make the WAPE noise.
const MIN_VOLUME = 14
const toneOf = (pct) => (pct >= 75 ? 'jade' : pct >= 55 ? 'marigold' : 'chili')

export default function AccuracyBadge({ pct, volume, compact, className }) {
  const { t } = useT()
  if (pct == null || (volume != null && volume < MIN_VOLUME)) {
    return (
      <Badge tone="neutral" className={className} title={t('forecasts.fewSales')} aria-label={`${t('forecasts.accuracy')}: ${t('forecasts.fewSales')}`}>
        —
      </Badge>
    )
  }
  return (
    <Badge tone={toneOf(pct)} className={className} title={compact ? t('forecasts.accuracy') : undefined}>
      <span className="tabular-nums">{compact ? `${pct.toFixed(1)}%` : t('forecasts.accuracyValue', { n: pct.toFixed(1) })}</span>
    </Badge>
  )
}
