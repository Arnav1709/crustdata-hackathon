import { useT } from '../../i18n'
import { formatDate } from '../../lib/format'
import Badge from '../ui/Badge'
import Table from '../ui/Table'
import { cx } from '../ui/cx'
import { FILL, formatX, localDay, signalMeta, signalTitle } from './signalMeta'

export default function SignalHistory({ rows }) {
  const { t, lang } = useT()
  const columns = [
    {
      key: 'day',
      header: t('signals.col.day'),
      className: 'whitespace-nowrap tabular-nums text-muted',
      render: (s) => formatDate(localDay(s.day), lang, { weekday: 'short', day: 'numeric', month: 'short' }),
    },
    {
      key: 'title',
      header: t('signals.col.signal'),
      render: (s) => {
        const { icon: Icon, tone } = signalMeta(s)
        return (
          <span className="flex items-center gap-2">
            <span className={cx('grid h-6 w-6 shrink-0 place-items-center rounded-md border-1.5 text-on-fill', FILL[tone])}>
              <Icon aria-hidden className="h-3.5 w-3.5" strokeWidth={2.5} />
            </span>
            <span className="font-semibold">{signalTitle(s, lang)}</span>
          </span>
        )
      },
    },
    {
      key: 'multiplier',
      header: t('signals.col.effect'),
      align: 'right',
      render: (s) => <Badge tone={signalMeta(s).tone}>{formatX(s.multiplier)}</Badge>,
    },
    {
      key: 'products',
      header: t('signals.col.products'),
      align: 'right',
      className: 'tabular-nums',
      render: (s) => s.affected_products?.length ?? 0,
    },
  ]
  return (
    <Table
      columns={columns}
      rows={rows}
      caption={t('signals.history')}
      empty={<p className="px-3 py-6 text-center text-sm text-muted">{t('signals.historyEmpty')}</p>}
    />
  )
}
