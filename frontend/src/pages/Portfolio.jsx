import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, fmt, fmtBig } from '../api'
import ShapeTag from '../components/ShapeTag'
import { BarbellBar } from './Dashboard'

export default function Portfolio() {
  const [lens, setLens] = useState(null)
  const [editing, setEditing] = useState(null) // company_id being edited
  const [form, setForm] = useState({ shares: '', avg_cost: '', cost_currency: 'CAD' })
  const [targets, setTargets] = useState({ compounder: '', torque: '', lottery: '' })

  const load = useCallback(() => {
    api.get('/api/portfolio').then(setLens).catch(() => setLens({ rows: [] }))
  }, [])
  useEffect(load, [load])

  if (!lens) return <div className="animate-pulse h-40 rounded bg-greenstone-800" />

  const savePosition = async (companyId) => {
    try {
      await api.put(`/api/positions/${companyId}`, {
        shares: Number(form.shares),
        avg_cost: Number(form.avg_cost),
        cost_currency: form.cost_currency,
      })
      setEditing(null)
      load()
    } catch (e) {
      alert(e.message)
    }
  }

  const saveTargets = async (e) => {
    e.preventDefault()
    try {
      await api.put('/api/portfolio/targets', {
        compounder: Number(targets.compounder),
        torque: Number(targets.torque),
        lottery: Number(targets.lottery),
      })
      load()
    } catch (err) {
      alert(err.message)
    }
  }

  // incomplete positions render at top with a complete-this-position prompt (§16.4)
  const rows = [...lens.rows].sort((a, b) => Number(b.incomplete) - Number(a.incomplete))

  return (
    <div className="space-y-6">
      <div className="rounded border border-bone/10 bg-greenstone-800 p-4 flex gap-8 flex-wrap items-end">
        <div>
          <div className="text-xs uppercase text-bone/50">Book value</div>
          <div className="num text-xl">${fmtBig(lens.totals?.book_value)}</div>
        </div>
        <div>
          <div className="text-xs uppercase text-bone/50">Day move</div>
          <div className={`num text-xl ${lens.totals?.day_move_abs >= 0 ? 'text-vein-green' : 'text-oxide-red'}`}>
            ${fmtBig(lens.totals?.day_move_abs)}
            {lens.totals?.day_move_pct != null && (
              <span className="text-sm ml-1">({fmt(lens.totals.day_move_pct, 2)}%)</span>
            )}
          </div>
        </div>
        <BarbellBar barbell={lens.barbell} />
      </div>

      {!lens.barbell?.targets && (
        <form onSubmit={saveTargets}
              className="rounded border border-amber-flag/40 bg-greenstone-800 p-4 flex gap-3 items-end flex-wrap text-sm">
          <span className="text-amber-flag">Set your target allocation (must sum to 100):</span>
          {['compounder', 'torque', 'lottery'].map((s) => (
            <label key={s} className="text-xs text-bone/60">
              {s}
              <input value={targets[s]} required
                     onChange={(e) => setTargets({ ...targets, [s]: e.target.value })}
                     className="block w-20 mt-1 bg-greenstone-900 border border-bone/20 rounded px-2 py-1 num" />
            </label>
          ))}
          <button className="rounded border border-assay-gold px-3 py-1.5 text-assay-gold">Save</button>
        </form>
      )}

      <table className="w-full text-sm">
        <thead>
          <tr className="text-left text-xs uppercase text-bone/50">
            {['Ticker', 'Shares', 'Avg cost', 'Last', 'Value (CAD)', 'P&L $', 'P&L %', 'Weight', 'Shape', 'Tripwires'].map((h) => (
              <th key={h} className="py-2 pr-3">{h}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.company_id} className="border-t border-bone/10">
              <td className="py-2 pr-3">
                <Link to={`/c/${r.ticker}`} className="text-assay-gold font-mono">{r.ticker}</Link>
              </td>
              {r.incomplete && editing !== r.company_id ? (
                <td colSpan={7} className="text-amber-flag">
                  Complete your position —{' '}
                  <button onClick={() => { setEditing(r.company_id); setForm({ shares: '', avg_cost: '', cost_currency: 'CAD' }) }}
                          className="underline">enter shares & avg cost</button>
                </td>
              ) : editing === r.company_id ? (
                <td colSpan={7}>
                  <span className="inline-flex gap-2 items-center">
                    <input placeholder="shares" value={form.shares}
                           onChange={(e) => setForm({ ...form, shares: e.target.value })}
                           className="w-24 bg-greenstone-800 border border-bone/20 rounded px-2 py-1 num" />
                    <input placeholder="avg cost" value={form.avg_cost}
                           onChange={(e) => setForm({ ...form, avg_cost: e.target.value })}
                           className="w-24 bg-greenstone-800 border border-bone/20 rounded px-2 py-1 num" />
                    <select value={form.cost_currency}
                            onChange={(e) => setForm({ ...form, cost_currency: e.target.value })}
                            className="bg-greenstone-800 border border-bone/20 rounded px-2 py-1">
                      <option>CAD</option><option>USD</option>
                    </select>
                    <button onClick={() => savePosition(r.company_id)}
                            className="rounded border border-assay-gold px-2 py-1 text-assay-gold text-xs">Save</button>
                    <button onClick={() => setEditing(null)} className="text-xs text-bone/50">cancel</button>
                  </span>
                </td>
              ) : (
                <>
                  <td className="pr-3 num">{fmt(r.shares, 0)}</td>
                  <td className="pr-3 num">${fmt(r.avg_cost)}</td>
                  <td className="pr-3 num">{r.last_close == null ? '—' : `$${fmt(r.last_close)}`}</td>
                  <td className="pr-3 num">${fmtBig(r.market_value)}</td>
                  <td className={`pr-3 num ${r.pnl_abs >= 0 ? 'text-vein-green' : 'text-oxide-red'}`}>
                    ${fmtBig(r.pnl_abs)}
                  </td>
                  <td className={`pr-3 num ${r.pnl_pct >= 0 ? 'text-vein-green' : 'text-oxide-red'}`}>
                    {r.pnl_pct == null ? '—' : `${fmt(r.pnl_pct, 1)}%`}
                  </td>
                  <td className="pr-3 num">{r.weight_pct == null ? '—' : `${fmt(r.weight_pct, 1)}%`}</td>
                </>
              )}
              <td className="pr-3"><ShapeTag shape={r.risk_shape} /></td>
              <td className="text-xs">
                <span className="text-vein-green num">{r.tripwires.armed}</span> armed
                {r.tripwires.fired > 0 && (
                  <span className="text-oxide-red ml-1 num">{r.tripwires.fired} fired</span>
                )}
                {!r.incomplete && editing !== r.company_id && (
                  <button onClick={() => { setEditing(r.company_id); setForm({ shares: String(r.shares ?? ''), avg_cost: String(r.avg_cost ?? ''), cost_currency: r.cost_currency }) }}
                          className="ml-2 text-bone/40 underline">edit</button>
                )}
              </td>
            </tr>
          ))}
          {rows.length === 0 && (
            <tr><td colSpan={10} className="py-8 text-center text-bone/50">No positions on file.</td></tr>
          )}
        </tbody>
      </table>
    </div>
  )
}
