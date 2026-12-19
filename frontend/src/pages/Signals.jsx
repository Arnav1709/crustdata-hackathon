import { Bell, CloudSun, CloudSunRain, History, Package, Radar, TrendingUp } from 'lucide-react'
import { useState } from 'react'
import AlertList from '../components/signals/AlertList'
import SignalCard from '../components/signals/SignalCard'
import SignalHistory from '../components/signals/SignalHistory'
import { formatX } from '../components/signals/signalMeta'
import Button from '../components/ui/Button'
import Card from '../components/ui/Card'
import EmptyState from '../components/ui/EmptyState'
import PageHeader from '../components/ui/PageHeader'
import Skeleton from '../components/ui/Skeleton'
import StatCard from '../components/ui/StatCard'
import { useToast } from '../components/ui/Toast'
import { useEvents } from '../hooks/useEventStream'
import { useLiveQuery } from '../hooks/useLiveQuery'
import { useShop } from '../hooks/useShop'
import { useT } from '../i18n'
import { api } from '../lib/api'

const REFRESH = ['signal.created', 'alert.raised', 'forecast.updated', 'product.created']
const list = (q) => (Array.isArray(q.data) ? q.data : [])

function useRunSignals() {
  const { t } = useT()
  const toast = useToast()
  const [jobId, setJobId] = useState(null)
  const [hidden, setHidden] = useState(false)

  useEvents(['job.updated'], (e) => {
    const p = e.payload || {}
    if (p.job_id !== jobId || !['done', 'failed'].includes(p.status)) return
    setJobId(null)
    toast(p.status === 'done' ? { title: t('signals.done'), tone: 'jade' } : { title: t('signals.failed'), tone: 'chili' })
  })

  const run = async () => {
    setJobId('starting')
    try {
      const job = await api.post('/jobs', { job_type: 'signals.daily' })
      setJobId(job.id)
    } catch (err) {
      setJobId(null)
      if (err.status === 404) setHidden(true)
      else toast({ title: t('signals.failed'), body: err.status ? `HTTP ${err.status}` : t('common.backendDown'), tone: 'chili' })
    }
  }
  return { run, running: jobId !== null, hidden }
}

export default function Signals() {
  const { t } = useT()
  const { shop } = useShop()
  const today = useLiveQuery('/signals', { params: { days: 1 }, refreshOn: REFRESH })
  const week = useLiveQuery('/signals', { params: { days: 7 }, refreshOn: REFRESH })
  const alerts = useLiveQuery('/alerts', { params: { days: 7 }, refreshOn: ['alert.raised'] })
  const runner = useRunSignals()
  const [fresh, setFresh] = useState(() => ({ signals: new Set(), alerts: new Set() }))

  useEvents(['signal.created', 'alert.raised'], (e) => {
    const p = e.payload || {}
    setFresh((f) =>
      e.type === 'alert.raised'
        ? { ...f, alerts: new Set(f.alerts).add(e.id) }
        : p.new
          ? { ...f, signals: new Set(f.signals).add(p.signal_id) }
          : f,
    )
  })

  const todays = list(today)
  const todayIds = new Set(todays.map((s) => s.id))
  const earlier = list(week).filter((s) => !todayIds.has(s.id))
  const affected = new Set(todays.flatMap((s) => (s.affected_products || []).map((p) => p.id)))
  const strongest = todays.reduce((m, s) => Math.max(m, s.multiplier ?? 1), 0)
  const missing = today.error?.status === 404

  return (
    <>
      <PageHeader
        title={t('signals.title')}
        marker={t('signals.titleMarker')}
        subtitle={shop?.city ? t('signals.subtitle', { city: shop.city }) : t('signals.subtitleNoCity')}
        actions={
          !runner.hidden && (
            <Button variant="violet" icon={CloudSunRain} loading={runner.running} disabled={!shop} onClick={runner.run}>
              {runner.running ? t('signals.running') : t('signals.runNow')}
            </Button>
          )
        }
      />

      <div className="mb-5 grid grid-cols-2 gap-3 lg:grid-cols-4">
        <StatCard loading={today.loading} icon={Radar} tone="violet" label={t('signals.kpi.today')} value={today.error ? '—' : todays.length} />
        <StatCard
          loading={today.loading}
          icon={TrendingUp}
          tone={strongest > 1 ? 'chili' : 'jade'}
          label={t('signals.kpi.strongest')}
          value={todays.length ? formatX(strongest) : '—'}
          hint={t('signals.kpi.strongestHint')}
        />
        <StatCard loading={today.loading} icon={Package} tone="sky" label={t('signals.kpi.products')} value={today.error ? '—' : affected.size} />
        <StatCard loading={alerts.loading} icon={Bell} tone="marigold" label={t('signals.kpi.alerts')} value={alerts.error ? '—' : list(alerts).length} />
      </div>

      <div className="grid gap-5 xl:grid-cols-[minmax(0,1fr)_360px]">
        <div className="flex min-w-0 flex-col gap-5">
          <section aria-labelledby="signals-today">
            <h2 id="signals-today" className="mb-3 flex items-center gap-2 text-xl font-extrabold">
              <CloudSun aria-hidden className="h-5 w-5" strokeWidth={2.4} />
              {t('signals.today')}
            </h2>
            {today.loading ? (
              <div className="grid gap-4 lg:grid-cols-2">
                <Skeleton className="h-56 w-full" />
                <Skeleton className="h-56 w-full" />
              </div>
            ) : today.error ? (
              <div className="card">
                <EmptyState icon={CloudSun} title={missing ? t('settings.noShop') : t('common.backendDown')} />
              </div>
            ) : todays.length ? (
              <div className="grid gap-4 lg:grid-cols-2">
                {todays.map((s) => (
                  <SignalCard key={s.id} signal={s} fresh={fresh.signals.has(s.id)} />
                ))}
              </div>
            ) : (
              <div className="card">
                <EmptyState
                  icon={Radar}
                  title={t('signals.emptyTitle')}
                  body={t('signals.emptyBody')}
                  action={
                    !runner.hidden && (
                      <Button size="sm" variant="violet" icon={CloudSunRain} loading={runner.running} disabled={!shop} onClick={runner.run}>
                        {t('signals.runNow')}
                      </Button>
                    )
                  }
                />
              </div>
            )}
          </section>

          <section aria-labelledby="signals-history">
            <h2 id="signals-history" className="mb-3 flex items-center gap-2 text-xl font-extrabold">
              <History aria-hidden className="h-5 w-5" strokeWidth={2.4} />
              {t('signals.history')}
            </h2>
            {week.loading ? <Skeleton className="h-32 w-full" /> : <SignalHistory rows={earlier} />}
          </section>
        </div>

        <Card title={t('signals.alerts')} icon={Bell} className="self-start xl:sticky xl:top-[4.75rem]" bodyClassName="max-h-[calc(100vh-12rem)] overflow-y-auto p-3">
          {alerts.loading ? (
            <div className="flex flex-col gap-2">
              {[0, 1, 2].map((i) => (
                <Skeleton key={i} className="h-16 w-full" />
              ))}
            </div>
          ) : (
            <AlertList alerts={list(alerts)} freshIds={fresh.alerts} />
          )}
        </Card>
      </div>
    </>
  )
}
