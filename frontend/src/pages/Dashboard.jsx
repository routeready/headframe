import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, fmt, fmtBig } from '../api'
import MetricValue from '../components/MetricValue'
import ShapeTag from '../components/ShapeTag'

function Skeleton() {
  return (
    <div className="animate-pulse space-y-2">
      {[...Array(6)].map((_, i) => (
        <div key={i} className="h-10 rounded bg-greenstone-800" />
      ))}
    </div>
  )
}

const COLUMNS = [
  ['ticker', 'Ticker'],
  ['name', 'Name'],
  ['stage', 'Stage'],
  ['risk_shape', 'Shape'],
  ['score', 'Score'],
  ['move', '1d %'],
  ['runway', 'Runway'],
  ['ev_mii', 'EV/unit mii'],
]

export default function Dashboard() {
  const [companies, setCompanies] = useState(null)
  const [alerts, setAlerts] = useState([])
  const [portfolio, setPortfolio] = useState(null)
  const [sort, setSort] = useState(['ticker', 1])

  useEffect(() => {
    api.get('/api/companies').then(setCompanies).catch(() => setCompanies([]))
    api.get('/api/alerts?unread=true').then(setAlerts).catch(() => {})
    api.get('/api/portfolio').then(setPortfolio).catch(() => {})
  }, [])

  const sorted = useMemo(() => {
    if (!companies) return null
    const [key, dir] = sort
    const value = (c) =>
      ({
        ticker: c.ticker,
        name: c.name,
        stage: c.stage,
        risk_shape: c.risk_shape,
        score: c.composite_score?.value ?? -1,
        move: c.one_day_move_pct ?? -999,
        runway: c.runway_months?.value ?? -1,
        ev_mii: c.ev_per_mii?.value ?? -1,
      })[key]
    return [...companies].sort((a, b) => (value(a) > value(b) ? dir : -dir))
  }, [companies, sort])

  if (sorted === null) return <Skeleton />

  return (
    <div className="space-y-6">
      {alerts.length > 0 && (
        <Link
          to="/alerts"
          className="block rounded border border-assay-gold/40 bg-greenstone-800 px-4 py-2 text-sm"
        >
          <span className="text-assay-gold num">{alerts.length}</span> unread alert
          {alerts.length === 1 ? '' : 's'} — latest: {alerts[0].headline}
        </Link>
      )}

      {portfolio && portfolio.rows.length > 0 && (
        <div className="rounded border border-bone/10 bg-greenstone-800 p-4 flex gap-8 flex-wrap text-sm">
          <div>
            <div className="text-bone/50 text-xs uppercase">Book value</div>
            <div className="num text-lg">${fmtBig(portfolio.totals.book_value)}</div>
          </div>
          <div>
            <div className="text-bone/50 text-xs uppercase">Day move</div>
            <div
              className={`num text-lg ${portfolio.totals.day_move_abs >= 0 ? 'text-vein-green' : 'text-oxide-red'}`}
            >
              ${fmtBig(portfolio.totals.day_move_abs)}
            </div>
          </div>
          <BarbellBar barbell={portfolio.barbell} />
        </div>
      )}

      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-bone/50 text-xs uppercase">
              {COLUMNS.map(([key, label]) => (
                <th key={key} className="py-2 pr-4">
                  <button
                    onClick={() => setSort(([k, d]) => [key, k === key ? -d : 1])}
                    className="hover:text-bone"
                  >
                    {label}
                  </button>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {sorted.map((c) => (
              <tr key={c.id} className="border-t border-bone/10 hover:bg-greenstone-800">
                <td className="py-2 pr-4">
                  <Link to={`/c/${c.ticker}`} className="text-assay-gold font-mono">
                    {c.ticker}
                    {c.stale_inputs && (
                      <span
                        title="Some inputs are stale"
                        className="ml-1 inline-block w-2 h-2 rounded-full bg-amber-flag align-middle"
                      />
                    )}
                  </Link>
                </td>
                <td className="pr-4">{c.name}</td>
                <td className="pr-4">
                  <span className="rounded bg-greenstone-800 border border-bone/20 px-1.5 py-0.5 text-xs">
                    {c.stage}
                  </span>
                </td>
                <td className="pr-4">
                  <ShapeTag shape={c.risk_shape} />
                </td>
                <td className="pr-4">
                  <MetricValue metric={c.composite_score} format={(v) => fmt(v, 1)} />
                </td>
                <td className={`pr-4 num ${c.one_day_move_pct > 0 ? 'text-vein-green' : c.one_day_move_pct < 0 ? 'text-oxide-red' : ''}`}>
                  {c.one_day_move_pct == null ? '—' : `${fmt(c.one_day_move_pct, 1)}%`}
                </td>
                <td className="pr-4">
                  <MetricValue
                    metric={c.runway_months}
                    format={(v) => (v > 60 ? '60+' : fmt(v, 1))}
                  />
                </td>
                <td className="pr-4">
                  <MetricValue metric={c.ev_per_mii} format={(v) => `$${fmt(v, 2)}`} />
                </td>
              </tr>
            ))}
            {sorted.length === 0 && (
              <tr>
                <td colSpan={8} className="py-8 text-center text-bone/50">
                  No coverage yet — add a company on the System page.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  )
}

export function BarbellBar({ barbell }) {
  if (!barbell) return null
  const { allocation, targets, deviation_pp } = barbell
  const shapes = ['compounder', 'torque', 'lottery']
  const colors = {
    compounder: 'bg-vein-green',
    torque: 'bg-core-copper',
    lottery: 'bg-oxide-red',
  }
  return (
    <div className="flex-1 min-w-[240px]">
      <div className="text-bone/50 text-xs uppercase mb-1">Barbell</div>
      <div className="flex h-4 rounded overflow-hidden border border-bone/10">
        {shapes.map((s) => (
          <div key={s} className={colors[s]} style={{ width: `${allocation[s] || 0}%` }} />
        ))}
        <div className="bg-bone/20" style={{ width: `${allocation.unclassified || 0}%` }} />
      </div>
      <div className="flex gap-4 mt-1 text-xs text-bone/60">
        {shapes.map((s) => (
          <span key={s}>
            {s}: <span className="num">{fmt(allocation[s] || 0, 0)}%</span>
            {targets && deviation_pp && (
              <span className="num"> ({deviation_pp[s] >= 0 ? '+' : ''}{fmt(deviation_pp[s], 0)}pp)</span>
            )}
          </span>
        ))}
        {!targets && <span className="text-amber-flag">Set your target allocation →</span>}
      </div>
    </div>
  )
}
