import { Check, PlugZap, Plug, Send, Store, Workflow } from 'lucide-react'
import ShopForm from '../components/settings/ShopForm'
import Badge from '../components/ui/Badge'
import Card from '../components/ui/Card'
import EmptyState from '../components/ui/EmptyState'
import PageHeader from '../components/ui/PageHeader'
import Skeleton from '../components/ui/Skeleton'
import { cx } from '../components/ui/cx'
import { useLiveQuery } from '../hooks/useLiveQuery'
import { useT } from '../i18n'

const STEPS = ['phone', 'name', 'type', 'location', 'language', 'stock', 'sales', 'done']
const INTEGRATIONS = ['telegram', 'groq', 'gemini', 'sarvam', 'crustdata', 'whatsapp']

function Onboarding({ step }) {
  const { t } = useT()
  const at = STEPS.indexOf(step)
  return (
    <ol className="flex flex-wrap gap-2" aria-label={t('settings.onboarding')}>
      {STEPS.map((s, i) => {
        const done = at === STEPS.length - 1 || i < at
        const current = i === at && !done
        return (
          <li
            key={s}
            aria-current={current ? 'step' : undefined}
            className={cx(
              'flex items-center gap-1.5 rounded-full border-2 px-2.5 py-1 text-xs font-semibold',
              done ? 'bg-jade text-on-fill' : current ? 'bg-marigold text-on-fill shadow-hard-xs' : 'bg-surface text-muted',
            )}
          >
            {done ? <Check aria-hidden className="h-3 w-3" strokeWidth={3} /> : <span className="tabular-nums">{i + 1}</span>}
            {t(`settings.step.${s}`)}
          </li>
        )
      })}
    </ol>
  )
}

function Integrations() {
  const { t } = useT()
  const health = useLiveQuery('/health')
  const tg = useLiveQuery('/telegram/status', { refreshOn: ['shop.updated'] })
  if (health.loading) return <Skeleton className="h-24 w-full" />
  if (health.error) return <EmptyState icon={PlugZap} compact title={t('common.backendDown')} body={t('settings.healthDown')} />
  const on = health.data?.integrations || {}
  return (
    <div className="flex flex-col gap-4">
      <ul className="grid grid-cols-2 gap-2 sm:grid-cols-3">
        {INTEGRATIONS.map((k) => (
          <li key={k} className="flex items-center justify-between gap-2 rounded-control border-2 bg-surface-2 px-3 py-2 text-sm">
            <span className="font-semibold">{t(`settings.integration.${k}`)}</span>
            <Badge tone={on[k] ? 'jade' : 'neutral'}>{on[k] ? t('settings.on') : t('settings.off')}</Badge>
          </li>
        ))}
      </ul>
      {health.data?.demo_mode && <Badge tone="violet" className="self-start">{t('settings.demoMode')}</Badge>}
      <div className="flex flex-wrap items-center gap-2 rounded-control border-2 border-dashed border-ink/30 px-3 py-2 text-sm">
        <Send aria-hidden className="h-4 w-4" />
        <span className="font-semibold">{t('settings.telegram')}</span>
        {tg.loading ? (
          <Skeleton className="h-5 w-24" />
        ) : tg.error || !tg.data?.enabled ? (
          <Badge>{t('settings.notConfigured')}</Badge>
        ) : (
          <>
            {tg.data.bot_username && (
              <a href={`https://t.me/${tg.data.bot_username}`} target="_blank" rel="noopener noreferrer" className="font-semibold text-sky-strong underline underline-offset-2">
                @{tg.data.bot_username}
              </a>
            )}
            <Badge tone={tg.data.linked ? 'jade' : 'marigold'}>{tg.data.linked ? t('settings.linked') : t('settings.notLinked')}</Badge>
          </>
        )}
      </div>
    </div>
  )
}

export default function Settings() {
  const { t } = useT()
  const shop = useLiveQuery('/shop', { refreshOn: ['shop.updated'] })
  return (
    <>
      <PageHeader title={t('settings.title')} marker={t('settings.titleMarker')} subtitle={t('settings.subtitle')} />
      <div className="grid gap-5 xl:grid-cols-2">
        <Card title={t('settings.profile')} icon={Store}>
          {shop.loading ? (
            <Skeleton className="h-40 w-full" />
          ) : shop.error || !shop.data ? (
            <EmptyState icon={Store} compact title={shop.error?.status === 404 ? t('settings.noShop') : t('common.backendDown')} />
          ) : (
            <ShopForm key={`${shop.data.id}-${shop.data.updated_at ?? ''}-${shop.data.name}`} shop={shop.data} onSaved={shop.refetch} />
          )}
        </Card>
        <Card title={t('settings.integrations')} icon={Plug}>
          <Integrations />
        </Card>
        <Card title={t('settings.onboarding')} icon={Workflow} className="xl:col-span-2">
          {shop.data ? <Onboarding step={shop.data.onboarding_step} /> : shop.loading ? <Skeleton className="h-8 w-full" /> : <p className="text-sm text-muted">—</p>}
        </Card>
      </div>
    </>
  )
}
