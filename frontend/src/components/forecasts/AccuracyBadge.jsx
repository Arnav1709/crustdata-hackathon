import { useT } from '../../i18n'
import Badge from '../ui/Badge'

const toneOf = (pct) => (pct == null ? 'neutral' : pct >= 75 ? 'jade' : pct >= 55 ? 'marigold' : 'chili')

export default function AccuracyBadge({ pct, compact, className }) {
  const { t } = useT()
  return (
    <Badge tone={toneOf(pct)} className={className} title={compact ? t('forecasts.accuracy') : undefined}>
      <span className="tabular-nums">{pct == null ? '—' : compact ? `${pct.toFixed(1)}%` : t('forecasts.accuracyValue', { n: pct.toFixed(1) })}</span>
    </Badge>
  )
}
