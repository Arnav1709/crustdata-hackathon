import { CircleCheck, Clock, ShoppingCart } from 'lucide-react'
import { useT } from '../../i18n'
import Badge from '../ui/Badge'

const STYLE = { order_now: ['chili', ShoppingCart], soon: ['marigold', Clock], ok: ['jade', CircleCheck] }

export default function StatusBadge({ status }) {
  const { t } = useT()
  const [tone, icon] = STYLE[status] || STYLE.ok
  return (
    <Badge tone={tone} icon={icon}>
      {t(`reorder.status.${status}`)}
    </Badge>
  )
}
