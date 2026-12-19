import { useT } from '../../i18n'
import { formatQty } from '../../lib/format'
import Badge from '../ui/Badge'

export default function DaysLeft({ days, leadTime = 3 }) {
  const { t, lang } = useT()
  if (days == null) return <span className="text-muted">—</span>
  const tone = days <= leadTime + 1 ? 'chili' : days <= 14 ? 'marigold' : 'jade'
  return (
    <Badge tone={tone} className="tabular-nums">
      {t('reorder.daysLeft', { n: days >= 365 ? '365+' : formatQty(days, null, lang) })}
    </Badge>
  )
}
