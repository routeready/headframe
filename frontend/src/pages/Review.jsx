import { useCallback, useEffect, useState } from 'react'
import { api, fmt } from '../api'

export default function Review() {
  const [queue, setQueue] = useState(null)
  const [edits, setEdits] = useState({})

  const load = useCallback(() => {
    api.get('/api/review').then(setQueue).catch(() => setQueue({ facts: [], failed_workups: [] }))
  }, [])
  useEffect(load, [load])

  if (!queue) return <div className="animate-pulse h-40 rounded bg-greenstone-800" />

  const act = async (factId, action, value) => {
    try {
      await api.post(`/api/review/facts/${factId}`, { action, value })
      load()
    } catch (e) {
      alert(e.message)
    }
  }

  const retryWorkup = async (companyId) => {
    try {
      await api.post(`/api/companies/${companyId}/regenerate`)
      load()
    } catch (e) {
      alert(e.message)
    }
  }

  return (
    <div className="space-y-8">
      <section>
        <h2 className="text-xs uppercase text-bone/50 mb-2">
          Low-confidence facts (parked — not current until you act, §17.2)
        </h2>
        {queue.facts.length === 0 && <p className="text-bone/50 text-sm">Queue is clear.</p>}
        <ul className="space-y-2">
          {queue.facts.map((f) => (
            <li key={f.id} className="rounded border border-bone/10 bg-greenstone-800 p-3 text-sm">
              <div className="flex flex-wrap gap-x-4 gap-y-1 items-baseline">
                <span className="font-mono text-assay-gold">{f.ticker}</span>
                <span>{f.fact_type}</span>
                <span className="num">{fmt(f.value)} {f.unit}</span>
                <span className="text-xs text-bone/50">as of {f.as_of}</span>
                <span className="text-xs text-amber-flag num">conf {f.confidence}</span>
                {f.source_document && (
                  <span className="text-xs text-bone/40">
                    from “{f.source_document.title}” ({f.source_document.doc_type})
                  </span>
                )}
              </div>
              <div className="mt-2 flex gap-2 items-center text-xs">
                <button onClick={() => act(f.id, 'approve')}
                        className="rounded border border-vein-green px-2 py-1 text-vein-green">Approve</button>
                <input placeholder="corrected value"
                       value={edits[f.id] || ''}
                       onChange={(e) => setEdits({ ...edits, [f.id]: e.target.value })}
                       className="w-32 bg-greenstone-900 border border-bone/20 rounded px-2 py-1 num" />
                <button onClick={() => act(f.id, 'edit', Number(edits[f.id]))}
                        disabled={!edits[f.id]}
                        className="rounded border border-assay-gold px-2 py-1 text-assay-gold disabled:opacity-40">
                  Save edit
                </button>
                <button onClick={() => act(f.id, 'reject')}
                        className="rounded border border-oxide-red px-2 py-1 text-oxide-red">Reject</button>
              </div>
            </li>
          ))}
        </ul>
      </section>

      <section>
        <h2 className="text-xs uppercase text-bone/50 mb-2">Failed-provenance workups</h2>
        {queue.failed_workups.length === 0 && (
          <p className="text-bone/50 text-sm">No failed workups — the gate is holding.</p>
        )}
        <ul className="space-y-2">
          {queue.failed_workups.map((w) => (
            <li key={w.id} className="rounded border border-oxide-red/40 bg-greenstone-800 p-3 text-sm flex justify-between items-center">
              <span>
                <span className="font-mono text-assay-gold mr-2">{w.ticker}</span>
                v{w.version} failed the provenance gate · {w.generated_at.slice(0, 16).replace('T', ' ')}
              </span>
              <button onClick={() => retryWorkup(w.company_id)}
                      className="rounded border border-assay-gold px-2 py-1 text-assay-gold text-xs">
                Retry
              </button>
            </li>
          ))}
        </ul>
      </section>
    </div>
  )
}
