import { Globe, MapPin, MessageCircle, PhoneOff, Star, Store, Truck } from 'lucide-react'
import { useT } from '../../i18n'
import { isSafeHref } from '../../lib/format'
import Badge from '../ui/Badge'
import Card from '../ui/Card'
import EmptyState from '../ui/EmptyState'
import Skeleton from '../ui/Skeleton'
import { cx } from '../ui/cx'

const SOURCE_TONE = { crustdata: 'violet', saved: 'jade', demo: 'sky' }
const digits = (phone) => (phone || '').replace(/\D/g, '')
const pretty = (phone) => phone.replace(/^\+91(\d{5})(\d{5})$/, '+91 $1 $2')

function VendorCard({ vendor: v }) {
  const { t } = useT()
  const site = v.website && !/^https?:/i.test(v.website) ? `https://${v.website}` : v.website
  return (
    <li className={cx('flex animate-pop-in flex-col gap-2 rounded-control border-2 bg-surface p-3', v.is_supplier && 'bg-jade-soft/40')}>
      <div className="flex items-start gap-2">
        <span className={cx('grid h-9 w-9 shrink-0 place-items-center rounded-control border-2 font-display text-sm font-extrabold', v.is_supplier ? 'bg-jade text-on-fill' : 'bg-marigold-soft')}>
          {v.is_supplier ? <Star aria-hidden className="h-4 w-4" strokeWidth={2.6} /> : v.name.slice(0, 1).toUpperCase()}
        </span>
        <div className="min-w-0 flex-1">
          <p className="truncate font-bold leading-tight" title={v.name}>{v.name}</p>
          {v.contact_name && (
            <p className="truncate text-13 text-muted">
              {v.contact_name}
              {v.contact_title && ` · ${v.contact_title}`}
            </p>
          )}
        </div>
        <Badge tone={SOURCE_TONE[v.source] || 'neutral'}>{t(`vendors.list.source.${v.source}`)}</Badge>
      </div>
      <div className="flex flex-wrap items-center gap-1.5 text-xs">
        {v.is_supplier && <Badge tone="jade" icon={Star}>{t('vendors.list.supplier')}</Badge>}
        {(v.city || v.within_km) && (
          <Badge icon={MapPin}>
            {[v.city, v.within_km && t('vendors.list.within', { km: v.within_km })].filter(Boolean).join(' · ')}
          </Badge>
        )}
        {v.lead_time_days != null && <Badge icon={Truck} tone="sky">{t('vendors.list.leadTime', { n: v.lead_time_days })}</Badge>}
        {v.upi_vpa && <Badge tone="violet" className="font-mono">{v.upi_vpa}</Badge>}
      </div>
      <div className="flex flex-wrap items-center gap-2">
        {v.phone ? (
          <a
            href={`https://wa.me/${digits(v.phone)}`}
            target="_blank"
            rel="noopener noreferrer"
            className="press inline-flex h-8 items-center gap-1.5 rounded-control border-2 bg-jade px-3 text-13 font-semibold text-on-fill shadow-hard-xs"
          >
            <MessageCircle aria-hidden className="h-4 w-4" strokeWidth={2.4} />
            {t('vendors.list.whatsapp')}
            <span className="font-mono text-xs opacity-80">{pretty(v.phone)}</span>
          </a>
        ) : (
          <Badge icon={PhoneOff} tone="chili">{t('vendors.list.noPhone')}</Badge>
        )}
        {site && isSafeHref(site) && (
          <a href={site} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 text-13 font-semibold text-sky-strong underline underline-offset-2">
            <Globe aria-hidden className="h-3.5 w-3.5" />
            {t('vendors.list.website')}
          </a>
        )}
      </div>
    </li>
  )
}

export default function VendorList({ query, className }) {
  const { t } = useT()
  const list = Array.isArray(query.data) ? query.data : []
  return (
    <Card
      title={t('vendors.list.title')}
      icon={Store}
      className={className}
      actions={list.length > 0 && <Badge>{t('vendors.list.count', { n: list.length })}</Badge>}
      bodyClassName="min-h-0 overflow-y-auto p-3"
    >
      {query.loading ? (
        <div className="flex flex-col gap-3">
          {[0, 1, 2].map((i) => (
            <Skeleton key={i} className="h-24 w-full" />
          ))}
        </div>
      ) : !list.length ? (
        <EmptyState icon={Store} compact title={query.error && query.error.status !== 404 ? t('common.backendDown') : t('vendors.list.empty')} body={t('vendors.list.emptyBody')} />
      ) : (
        <ul className="flex flex-col gap-2.5">
          {list.map((v) => (
            <VendorCard key={v.id} vendor={v} />
          ))}
        </ul>
      )}
    </Card>
  )
}
