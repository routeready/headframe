import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../api'

export default function Alerts() {
  const [alerts, setAlerts] = useState(null)
  const [unreadOnly, setUnreadOnly] = useState(false)
  const [severity, setSeverity] = useState('all')

  const load = useCallback(() => {
    api.get(`/api/alerts?unread=${unreadOnly}`).then(setAlerts).catch(() => setAlerts([]))
  }, [unreadOnly])
  useEffect(load, [load])

  if (!alerts) return <div className="animate-pulse h-40 rounded bg-greenstone-800" />

  const visible = alerts.filter((a) => severity === 'all' || a.severity === severity)

  const markRead = async (id) => {
    await api.post(`/api/alerts/${id}/read`)
    load()
  }
  const markAll = async () => {
    await api.post('/api/alerts/read-all')
    load()
  }

  return (
    <div className="space-y-4">
      <div className="flex gap-3 items-center text-sm flex-wrap">
        <label className="flex items-center gap-1">
          <input type="checkbox" checked={unreadOnly} onChange={(e) => setUnreadOnly(e.target.checked)} />
          unread only
        </label>
        <select value={severity} onChange={(e) => setSeverity(e.target.value)}
                className="bg-greenstone-800 border border-bone/20 rounded px-2 py-1">
          <option value="all">all severities</option>
          <option value="material">material</option>
          <option value="info">info</option>
        </select>
        <button onClick={markAll} className="rounded border border-bone/30 px-2 py-1 text-bone/70">
          Mark all read
        </button>
      </div>
      <ul className="space-y-2">
        {visible.map((a) => (
          <li key={a.id}
              className={`rounded border p-3 text-sm ${a.read_at ? 'border-bone/10 text-bone/50' : 'border-assay-gold/30 bg-greenstone-800'}`}>
            <div className="flex justify-between gap-2 flex-wrap">
              <div>
                <span className={`mr-2 text-xs uppercase ${a.severity === 'material' ? 'text-oxide-red' : 'text-bone/50'}`}>
                  {a.severity}
                </span>
                <Link to={`/c/${a.ticker}`} className="font-mono text-assay-gold mr-2">{a.ticker}</Link>
                {a.headline}
              </div>
              <div className="flex gap-3 items-center text-xs text-bone/40">
                <span className="num">{a.created_at.slice(0, 16).replace('T', ' ')}</span>
                {!a.read_at && (
                  <button onClick={() => markRead(a.id)} className="underline">mark read</button>
                )}
              </div>
            </div>
            {a.body && <p className="mt-1 text-xs text-bone/60 whitespace-pre-wrap">{a.body}</p>}
          </li>
        ))}
        {visible.length === 0 && <li className="text-bone/50 text-sm">Nothing here.</li>}
      </ul>
    </div>
  )
}
