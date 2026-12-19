import { Sigma } from 'lucide-react'
import { useT } from '../../i18n'
import Badge from '../ui/Badge'

const TONE = { holt_winters: 'violet', seasonal_naive: 'sky', weekday_level: 'jade', ensemble: 'chili', moving_avg: 'neutral', category_profile: 'marigold' }

export default function ModelChip({ model, className }) {
  const { t } = useT()
  return (
    <Badge tone={TONE[model] || 'neutral'} icon={Sigma} className={className} title={t('forecasts.model.label')}>
      {t(`forecasts.model.${model || 'none'}`)}
    </Badge>
  )
}
