import { useCallback, useEffect, useState } from 'react'
import { api, fmt } from '../api'

export default function System() {
  const [health, setHealth] = useState(null)
  const [jobs, setJobs] = useState([])
  const [metal, setMetal] = useState({ metal: 'nickel', price_usd: '', as_of: '' })
  const [company, setCompany] = useState({ ticker: '', exchange: 'TSXV', stage: 'explorer', primary_commodity: 'gold' })

  const load = useCallback(() => {
    api.get('/api/system').then(setHealth).catch(() => {})
    api.get('/api/jobs?limit=50').then(setJobs).catch(() => {})
  }, [])
  useEffect(load, [load])

  if (!health) return <div className="animate-pulse h-40 rounded bg-greenstone-800" />

  const toggleKill = async () => {
    await api.post('/api/system/email-kill-switch')
    load()
  }

  const submitMetal = async (e) => {
    e.preventDefault()
    try {
      await api.post('/api/metals', {
        metal: metal.metal, price_usd: Number(metal.price_usd), as_of: metal.as_of,
      })
      setMetal({ ...metal, price_usd: '' })
      load()
    } catch (err) {
      alert(err.message)
    }
  }

  const addCompany = async (e) => {
    e.preventDefault()
    try {
      await api.post('/api/companies', company)
      alert(`${company.ticker.toUpperCase()} added — upload its latest MD&A + NI 43-101 to seed facts.`)
      setCompany({ ...company, ticker: '' })
    } catch (err) {
      alert(err.message)
    }
  }

  return (
    <div className="grid md:grid-cols-2 gap-6 text-sm">
      <section className="space-y-4">
        <div className="rounded border border-bone/10 bg-greenstone-800 p-4 space-y-2">
          <h2 className="text-xs uppercase text-bone/50">Health</h2>
          <div>Database: {health.db_ok ? <span className="text-vein-green">ok</span> : <span className="text-oxide-red">down</span>}</div>
          <div>
            LLM spend (24h): <span className="num">${fmt(health.llm.spend_24h_usd, 2)}</span> /
            <span className="num"> ${fmt(health.llm.budget_usd, 0)}</span> budget
            {health.llm.budget_exceeded && <span className="text-oxide-red ml-2">EXCEEDED — queues holding</span>}
          </div>
          <div>
            Email kill switch:{' '}
            <button onClick={toggleKill}
                    className={`rounded border px-2 py-0.5 text-xs ${health.email_kill_switch ? 'border-oxide-red text-oxide-red' : 'border-vein-green text-vein-green'}`}>
              {health.email_kill_switch ? 'ON — email suppressed' : 'off — email flowing'}
            </button>
          </div>
          <div className="text-xs text-bone/60">
            Metals staleness:{' '}
            {Object.entries(health.metals).map(([m, s]) => (
              <span key={m} className={`mr-3 ${s.stale ? 'text-amber-flag' : ''}`}>
                {m}: {s.staleness_days == null ? 'missing' : `${s.staleness_days}d`}
              </span>
            ))}
          </div>
        </div>

        <form onSubmit={submitMetal} className="rounded border border-bone/10 bg-greenstone-800 p-4 space-y-2">
          <h2 className="text-xs uppercase text-bone/50">Manual metals entry (nickel path, D-04)</h2>
          <div className="flex gap-2 flex-wrap">
            <select value={metal.metal} onChange={(e) => setMetal({ ...metal, metal: e.target.value })}
                    className="bg-greenstone-900 border border-bone/20 rounded px-2 py-1">
              {['nickel', 'gold', 'silver', 'copper'].map((m) => <option key={m}>{m}</option>)}
            </select>
            <input placeholder="USD price" required value={metal.price_usd}
                   onChange={(e) => setMetal({ ...metal, price_usd: e.target.value })}
                   className="w-28 bg-greenstone-900 border border-bone/20 rounded px-2 py-1 num" />
            <input type="date" required value={metal.as_of}
                   onChange={(e) => setMetal({ ...metal, as_of: e.target.value })}
                   className="bg-greenstone-900 border border-bone/20 rounded px-2 py-1 num" />
            <button className="rounded border border-assay-gold px-3 py-1 text-assay-gold">Save</button>
          </div>
        </form>

        <form onSubmit={addCompany} className="rounded border border-bone/10 bg-greenstone-800 p-4 space-y-2">
          <h2 className="text-xs uppercase text-bone/50">Add coverage</h2>
          <div className="flex gap-2 flex-wrap">
            <input placeholder="Ticker" required value={company.ticker}
                   onChange={(e) => setCompany({ ...company, ticker: e.target.value })}
                   className="w-24 bg-greenstone-900 border border-bone/20 rounded px-2 py-1 font-mono" />
            <select value={company.exchange} onChange={(e) => setCompany({ ...company, exchange: e.target.value })}
                    className="bg-greenstone-900 border border-bone/20 rounded px-2 py-1">
              {['TSXV', 'TSX', 'CSE'].map((x) => <option key={x}>{x}</option>)}
            </select>
            <select value={company.stage} onChange={(e) => setCompany({ ...company, stage: e.target.value })}
                    className="bg-greenstone-900 border border-bone/20 rounded px-2 py-1">
              {['explorer', 'developer', 'producer'].map((s) => <option key={s}>{s}</option>)}
            </select>
            <select value={company.primary_commodity}
                    onChange={(e) => setCompany({ ...company, primary_commodity: e.target.value })}
                    className="bg-greenstone-900 border border-bone/20 rounded px-2 py-1">
              {['gold', 'silver', 'copper', 'nickel', 'lithium', 'uranium', 'other'].map((c) => <option key={c}>{c}</option>)}
            </select>
            <button className="rounded border border-assay-gold px-3 py-1 text-assay-gold">Add</button>
          </div>
        </form>
      </section>

      <section className="rounded border border-bone/10 bg-greenstone-800 p-4">
        <h2 className="text-xs uppercase text-bone/50 mb-2">Job history (last 50)</h2>
        <table className="w-full text-xs">
          <tbody>
            {jobs.map((j, i) => (
              <tr key={i} className="border-t border-bone/5">
                <td className="py-1 pr-2">{j.job_name}</td>
                <td className={`pr-2 ${j.status === 'ok' ? 'text-vein-green' : 'text-oxide-red'}`}>{j.status}</td>
                <td className="num text-bone/50">{j.started_at.slice(0, 19).replace('T', ' ')}</td>
              </tr>
            ))}
            {jobs.length === 0 && (
              <tr><td className="py-4 text-bone/50">No job runs yet — is the worker running?</td></tr>
            )}
          </tbody>
        </table>
      </section>
    </div>
  )
}
