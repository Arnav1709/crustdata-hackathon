import { Area, Bar, CartesianGrid, ComposedChart, Legend, Line, ReferenceArea, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { useTheme } from '../../hooks/useTheme'
import { useT } from '../../i18n'
import { chartTheme } from '../../lib/chartTheme'
import { formatDate, formatQty } from '../../lib/format'

const asDate = (day) => new Date(`${day}T00:00:00`)

// One row per day: history bars, backtest line, then forecast line + low–high band.
function buildRows(detail) {
  const rows = new Map()
  const row = (day) => rows.get(day) || rows.set(day, { day }).get(day)
  for (const h of detail.history) row(h.day).actual = h.qty
  for (const b of detail.backtest) row(b.day).backtest = b.forecast
  for (const f of detail.forecast) Object.assign(row(f.day), { likely: f.likely, band: [f.low, f.high], multiplier: f.multiplier })
  return [...rows.values()].sort((a, b) => a.day.localeCompare(b.day))
}

// Contiguous runs of signal-boosted days, shaded on the chart.
function boostedRuns(forecast) {
  const runs = []
  for (const f of forecast) {
    const last = runs.at(-1)
    if (f.multiplier === 1) continue
    if (last && last.mult === f.multiplier && asDate(f.day) - asDate(last.end) === 86400000) last.end = f.day
    else runs.push({ start: f.day, end: f.day, mult: f.multiplier })
  }
  return runs
}

function ChartTooltip({ active, payload, label, unit }) {
  const { t, lang } = useT()
  if (!active || !payload?.length) return null
  const r = payload[0].payload
  return (
    <div className="rounded-control border-2 bg-surface px-3 py-2 text-13 shadow-hard-sm">
      <p className="font-bold">{formatDate(asDate(label), lang, { weekday: 'short', day: 'numeric', month: 'short' })}</p>
      {r.actual != null && <p>{t('forecasts.chart.actual')}: <b className="tabular-nums">{formatQty(r.actual, unit, lang)}</b></p>}
      {r.backtest != null && <p>{t('forecasts.chart.backtest')}: <b className="tabular-nums">{formatQty(r.backtest, null, lang)}</b></p>}
      {r.likely != null && (
        <>
          <p>{t('forecasts.chart.likely')}: <b className="tabular-nums">{formatQty(r.likely, unit, lang)}</b></p>
          <p className="text-muted tabular-nums">{t('forecasts.range', { low: formatQty(r.band[0], null, lang), high: formatQty(r.band[1], null, lang) })}</p>
          {r.multiplier !== 1 && <p className="font-semibold text-violet-strong">{t('forecasts.drivers.boost', { x: r.multiplier })}</p>}
        </>
      )}
    </div>
  )
}

export default function ForecastChart({ detail }) {
  const { t, lang } = useT()
  useTheme()
  const c = chartTheme()
  const rows = buildRows(detail)
  const today = detail.forecast[0]?.day
  const tick = { fill: c.muted, fontSize: 11 }
  return (
    <div role="img" aria-label={t('forecasts.chart.label')} className="h-[320px] w-full">
      <ResponsiveContainer width="100%" height="100%">
        <ComposedChart data={rows} margin={{ top: 16, right: 8, bottom: 0, left: -12 }}>
          <CartesianGrid stroke={c.grid} vertical={false} strokeDasharray="3 4" />
          <XAxis dataKey="day" tick={tick} tickLine={false} axisLine={{ stroke: c.ink, strokeWidth: 1.5 }} minTickGap={28} tickFormatter={(d) => formatDate(asDate(d), lang)} />
          <YAxis tick={tick} tickLine={false} axisLine={false} allowDecimals={false} width={44} />
          {boostedRuns(detail.forecast).map((r) => (
            <ReferenceArea key={r.start} x1={r.start} x2={r.end} fill={c.violet} fillOpacity={0.1} stroke="none" ifOverflow="hidden" />
          ))}
          <Area dataKey="band" name={t('forecasts.chart.band')} fill={c.violet} fillOpacity={0.22} stroke="none" isAnimationActive={false} />
          <Bar dataKey="actual" name={t('forecasts.chart.actual')} fill={c.sky} fillOpacity={0.75} radius={[3, 3, 0, 0]} maxBarSize={10} isAnimationActive={false} />
          <Line dataKey="backtest" name={t('forecasts.chart.backtest')} stroke={c.marigold} strokeWidth={2.5} strokeDasharray="5 4" dot={false} isAnimationActive={false} />
          <Line dataKey="likely" name={t('forecasts.chart.likely')} stroke={c.violet} strokeWidth={2.5} dot={false} isAnimationActive={false} />
          {today && <ReferenceLine x={today} stroke={c.ink} strokeWidth={1.5} strokeDasharray="2 3" label={{ value: t('forecasts.chart.today'), position: 'top', fill: c.fg, fontSize: 11, fontWeight: 700 }} />}
          <Tooltip content={<ChartTooltip unit={detail.product.unit} />} cursor={{ stroke: c.ink, strokeOpacity: 0.25 }} />
          <Legend iconType="circle" iconSize={8} wrapperStyle={{ fontSize: 12, color: c.fg, paddingTop: 4 }} />
        </ComposedChart>
      </ResponsiveContainer>
    </div>
  )
}
