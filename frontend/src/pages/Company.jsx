import { useCallback, useEffect, useRef, useState } from 'react'
import { useParams } from 'react-router-dom'
import {
  Bar, CartesianGrid, ComposedChart, Line, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from 'recharts'
import { api, fmt, fmtBig } from '../api'
import CoreLogSpine from '../components/CoreLogSpine'
import MetricValue from '../components/MetricValue'
import ProvenancePopover from '../components/ProvenancePopover'
import ShapeTag from '../components/ShapeTag'

const TABS = ['Workup', 'Price', 'Documents', 'Alerts', 'Settings']

export default function Company() {
  const { ticker } = useParams()
  const [detail, setDetail] = useState(null)
  const [error, setError] = useState(null)
  const [tab, setTab] = useState('Workup')

  const load = useCallback(() => {
    api
      .get('/api/companies')
      .then((list) => {
        const hit = list.find((c) => c.ticker === ticker)
        if (!hit) throw new Error(`${ticker} is not covered`)
        return api.get(`/api/companies/${hit.id}`)
      })
      .then(setDetail)
      .catch((e) => setError(e.message))
  }, [ticker])

  useEffect(load, [load])

  if (error) return <div className="text-oxide-red">{error}</div>
  if (!detail) return <div className="animate-pulse h-40 rounded bg-greenstone-800" />

  return (
    <div className="space-y-4">
      <SnapshotBand detail={detail} />
      <div className="flex gap-1 border-b border-bone/10 text-sm overflow-x-auto">
        {TABS.map((t) => (
          <button
            key={t}
            onClick={() => setTab(t)}
            className={`px-3 py-2 ${tab === t ? 'text-assay-gold border-b-2 border-assay-gold' : 'text-bone/60'}`}
          >
            {t}
          </button>
        ))}
      </div>
      {tab === 'Workup' && <WorkupTab detail={detail} reload={load} />}
      {tab === 'Price' && <PriceTab companyId={detail.id} />}
      {tab === 'Documents' && <DocumentsTab detail={detail} reload={load} />}
      {tab === 'Alerts' && <AlertsTab alerts={detail.alerts} />}
      {tab === 'Settings' && <SettingsTab detail={detail} reload={load} />}
    </div>
  )
}

function SnapshotBand({ detail }) {
  return (
    <div className="rounded border border-bone/10 bg-greenstone-800 p-4 flex items-start gap-6 flex-wrap">
      <div>
        <div className="flex items-center gap-3">
          <h2 className="font-display text-2xl">{detail.ticker}</h2>
          <ShapeTag shape={detail.risk_shape} />
        </div>
        <div className="text-bone/60 text-sm">
          {detail.name} · {detail.exchange} · {detail.stage} · {detail.primary_commodity}
        </div>
      </div>
      <Stat label="Last close" value={detail.last_close == null ? '—' : `$${fmt(detail.last_close)}`}
            sub={detail.last_close_date} />
      <Stat label="Mkt cap" value={<MetricValue metric={detail.metrics?.market_cap_basic} format={(v) => `$${fmtBig(v)}`} />} />
      <Stat label="EV" value={<MetricValue metric={detail.metrics?.ev} format={(v) => `$${fmtBig(v)}`} />} />
      <Stat label="Score" value={<MetricValue metric={detail.metrics?.composite_score} format={(v) => fmt(v, 1)} />} />
    </div>
  )
}

function Stat({ label, value, sub }) {
  return (
    <div>
      <div className="text-xs uppercase text-bone/50">{label}</div>
      <div className="num text-lg">{value}</div>
      {sub && <div className="text-xs text-bone/40 num">{sub}</div>}
    </div>
  )
}

function WorkupTab({ detail, reload }) {
  const [active, setActive] = useState('1')
  const [busy, setBusy] = useState(false)
  const refs = useRef({})
  const workup = detail.workup

  const jump = (key) => {
    setActive(key)
    refs.current[key]?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  }

  const regenerate = async () => {
    setBusy(true)
    try {
      await api.post(`/api/companies/${detail.id}/regenerate`)
      reload()
    } catch (e) {
      alert(e.message)
    } finally {
      setBusy(false)
    }
  }

  if (!workup) {
    return (
      <div className="rounded border border-bone/10 p-8 text-center text-bone/60">
        No published workup yet.{' '}
        {detail.documents?.length === 0 && (
          <span>
            Upload the latest MD&A and NI 43-101 to populate treasury, structure, and
            resource data.
          </span>
        )}
        <div className="mt-4">
          <button onClick={regenerate} disabled={busy}
                  className="rounded border border-assay-gold px-3 py-1.5 text-assay-gold text-sm">
            {busy ? 'Generating…' : 'Generate workup'}
          </button>
        </div>
      </div>
    )
  }

  return (
    <div className="flex gap-6">
      <CoreLogSpine active={active} onJump={jump} />
      <div className="flex-1 space-y-6 min-w-0">
        <div className="flex justify-between items-center text-xs text-bone/50">
          <span>
            v{workup.version} · generated {workup.generated_at?.slice(0, 16).replace('T', ' ')}
          </span>
          <button onClick={regenerate} disabled={busy}
                  className="rounded border border-assay-gold/60 px-2 py-1 text-assay-gold">
            {busy ? 'Generating…' : 'Regenerate'}
          </button>
        </div>
        {Object.keys(workup.sections)
          .sort((a, b) => Number(a) - Number(b))
          .map((key) => (
            <section
              key={key}
              ref={(el) => (refs.current[key] = el)}
              onMouseEnter={() => setActive(key)}
              className="rounded border border-bone/10 bg-greenstone-800 p-4"
            >
              <h3 className="font-display text-sm uppercase tracking-widest text-assay-gold mb-2">
                {key}. {workup.sections[key].title}
              </h3>
              {workup.sections[key].prose && (
                <p className="text-sm leading-relaxed whitespace-pre-wrap">
                  {workup.sections[key].prose}
                </p>
              )}
              <SectionData sectionKey={key} section={workup.sections[key]} facts={detail} />
            </section>
          ))}
      </div>
    </div>
  )
}

function SectionData({ sectionKey, section }) {
  const data = section.data || {}
  if (sectionKey === '9') {
    const bars = [
      ['Valuation', data.subscore_valuation],
      ['Treasury', data.subscore_treasury],
      ['Structure', data.subscore_structure],
      ['Operations', data.subscore_operations],
    ]
    return (
      <div className="mt-3 space-y-1">
        {bars.map(([label, value]) => (
          <div key={label} className="flex items-center gap-2 text-xs">
            <span className="w-20 text-bone/60">{label}</span>
            <div className="flex-1 h-2 rounded bg-greenstone-900">
              <div className="h-2 rounded bg-assay-gold" style={{ width: `${value || 0}%` }} />
            </div>
            <span className="num w-10 text-right">{value == null ? '—' : fmt(value, 0)}</span>
          </div>
        ))}
        <div className="text-sm mt-2">
          Composite: <span className="num text-assay-gold">{data.composite_score == null ? '—' : fmt(data.composite_score, 1)}</span>
        </div>
      </div>
    )
  }
  if (sectionKey === '7') {
    return (
      <div className="mt-2 flex flex-wrap gap-2 text-xs">
        {(data.tripwires || []).map((t, i) => (
          <span key={i}
                className={`rounded border px-2 py-0.5 ${t.status === 'fired' ? 'border-oxide-red text-oxide-red' : t.status === 'armed' ? 'border-vein-green text-vein-green' : 'border-bone/30 text-bone/40'}`}>
            {t.label} · {t.status}
          </span>
        ))}
      </div>
    )
  }
  if (sectionKey === '10' && data.position) {
    const p = data.position
    return (
      <div className="mt-2 text-sm num">
        {p.shares == null
          ? 'Position on file — complete shares and average cost in the Portfolio page.'
          : `You hold ${fmt(p.shares, 0)} shares @ $${fmt(p.avg_cost)} avg · value $${fmtBig(p.market_value)} · P&L ${p.pnl_pct == null ? '—' : `${fmt(p.pnl_pct, 1)}%`}`}
      </div>
    )
  }
  if (sectionKey === '10') {
    return <div className="mt-2 text-sm text-bone/50">No position.</div>
  }
  const entries = Object.entries(data).filter(([, v]) => v && typeof v === 'object' && 'status' in v)
  if (!entries.length) return null
  return (
    <table className="mt-3 text-xs w-full">
      <tbody>
        {entries.map(([key, metric]) => (
          <tr key={key} className="border-t border-bone/5">
            <td className="py-1 pr-4 text-bone/60">{key}</td>
            <td className="num">
              <MetricValue metric={metric} format={(v) => fmt(v, 2)} />
              {metric.unit ? ` ${metric.unit}` : ''}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

function PriceTab({ companyId }) {
  const [days, setDays] = useState(365)
  const [bars, setBars] = useState(null)
  useEffect(() => {
    api.get(`/api/companies/${companyId}/prices?days=${days}`).then(setBars).catch(() => setBars([]))
  }, [companyId, days])
  if (!bars) return <div className="animate-pulse h-64 rounded bg-greenstone-800" />
  return (
    <div>
      <div className="flex gap-2 mb-2 text-xs">
        {[[90, '3M'], [365, '1Y'], [1095, '3Y']].map(([d, label]) => (
          <button key={d} onClick={() => setDays(d)}
                  className={`rounded px-2 py-1 border ${days === d ? 'border-assay-gold text-assay-gold' : 'border-bone/20 text-bone/60'}`}>
            {label}
          </button>
        ))}
      </div>
      <ResponsiveContainer width="100%" height={320}>
        <ComposedChart data={bars}>
          <CartesianGrid stroke="#1B201B" />
          <XAxis dataKey="date" tick={{ fill: '#E8E6DF', fontSize: 10 }} minTickGap={48} />
          <YAxis yAxisId="price" domain={['auto', 'auto']} tick={{ fill: '#E8E6DF', fontSize: 10 }} />
          <YAxis yAxisId="vol" orientation="right" hide />
          <Tooltip contentStyle={{ background: '#1B201B', border: '1px solid #C9A22744' }} />
          <Bar yAxisId="vol" dataKey="volume" fill="#B8735066" />
          <Line yAxisId="price" type="monotone" dataKey="close" stroke="#C9A227" dot={false} strokeWidth={1.5} />
        </ComposedChart>
      </ResponsiveContainer>
    </div>
  )
}

function DocumentsTab({ detail, reload }) {
  const [file, setFile] = useState(null)
  const [docType, setDocType] = useState('mdna')
  const [restricted, setRestricted] = useState(false)
  const [busy, setBusy] = useState(false)

  const upload = async (e) => {
    e.preventDefault()
    if (!file) return
    const form = new FormData()
    form.append('doc_type', docType)
    form.append('restricted', restricted)
    form.append('file', file)
    setBusy(true)
    try {
      await api.post(`/api/companies/${detail.id}/documents`, form)
      setFile(null)
      reload()
    } catch (err) {
      alert(err.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="space-y-4">
      <form onSubmit={upload} className="flex gap-2 items-center flex-wrap text-sm">
        <input type="file" accept=".pdf,.html,.txt" onChange={(e) => setFile(e.target.files[0])}
               className="text-xs" />
        <select value={docType} onChange={(e) => setDocType(e.target.value)}
                className="bg-greenstone-800 border border-bone/20 rounded px-2 py-1">
          {['ni43101', 'mdna', 'financials', 'news_release', 'presentation', 'other'].map((t) => (
            <option key={t}>{t}</option>
          ))}
        </select>
        <label className="flex items-center gap-1 text-xs text-bone/60">
          <input type="checkbox" checked={restricted} onChange={(e) => setRestricted(e.target.checked)} />
          restricted (personal-use paywalled source)
        </label>
        <button disabled={!file || busy}
                className="rounded border border-assay-gold px-3 py-1 text-assay-gold disabled:opacity-40">
          {busy ? 'Uploading…' : 'Upload'}
        </button>
      </form>
      {detail.documents.length === 0 && (
        <p className="text-bone/50 text-sm">
          Upload the latest MD&A and NI 43-101 to populate treasury, structure, and resource data.
        </p>
      )}
      <table className="w-full text-sm">
        <tbody>
          {detail.documents.map((d) => (
            <tr key={d.id} className="border-t border-bone/10">
              <td className="py-2 pr-3">{d.title}</td>
              <td className="pr-3 text-bone/60">{d.doc_type}</td>
              <td className="pr-3 text-bone/60">{d.ingest_source}</td>
              <td className="pr-3">
                <span className={`text-xs ${d.extraction_status === 'extracted' ? 'text-vein-green' : d.extraction_status === 'failed' ? 'text-oxide-red' : 'text-bone/60'}`}>
                  {d.extraction_status}
                </span>
              </td>
              <td className="text-xs text-bone/40 num">{(d.published_at || d.fetched_at || '').slice(0, 10)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function AlertsTab({ alerts }) {
  if (!alerts?.length) return <div className="text-bone/50 text-sm">No alerts for this company.</div>
  return (
    <ul className="space-y-2 text-sm">
      {alerts.map((a) => (
        <li key={a.id} className="rounded border border-bone/10 bg-greenstone-800 p-3">
          <span className={`mr-2 text-xs uppercase ${a.severity === 'material' ? 'text-oxide-red' : 'text-bone/50'}`}>
            {a.severity}
          </span>
          {a.headline}
          <span className="float-right text-xs text-bone/40 num">{a.created_at.slice(0, 16).replace('T', ' ')}</span>
        </li>
      ))}
    </ul>
  )
}

function SettingsTab({ detail, reload }) {
  const [notes, setNotes] = useState(detail.mgmt_notes || '')
  const [fields, setFields] = useState({
    stage: detail.stage,
    recovery_override: detail.recovery_override ?? '',
    website_rss: detail.website_rss || '',
    newswire_query: detail.newswire_query || '',
  })
  const [keyword, setKeyword] = useState('')

  const save = async () => {
    try {
      await api.patch(`/api/companies/${detail.id}`, {
        mgmt_notes: notes,
        stage: fields.stage,
        recovery_override: fields.recovery_override === '' ? null : Number(fields.recovery_override),
        website_rss: fields.website_rss || null,
        newswire_query: fields.newswire_query,
      })
      reload()
    } catch (e) {
      alert(e.message)
    }
  }

  const setTripwire = async (tw, status) => {
    await api.patch(`/api/tripwires/${tw.id}`, { status })
    reload()
  }

  const addKeyword = async () => {
    if (!keyword) return
    await api.post(`/api/companies/${detail.id}/tripwires`, { keyword })
    setKeyword('')
    reload()
  }

  return (
    <div className="grid md:grid-cols-2 gap-6 text-sm">
      <div className="space-y-3">
        <h3 className="text-xs uppercase text-bone/50">Coverage settings</h3>
        <label className="block">
          Stage
          <select value={fields.stage} onChange={(e) => setFields({ ...fields, stage: e.target.value })}
                  className="block mt-1 bg-greenstone-800 border border-bone/20 rounded px-2 py-1">
            {['explorer', 'developer', 'producer'].map((s) => <option key={s}>{s}</option>)}
          </select>
        </label>
        <label className="block">
          Recovery override (0–1, blank = 1.0 in-situ)
          <input value={fields.recovery_override}
                 onChange={(e) => setFields({ ...fields, recovery_override: e.target.value })}
                 className="block mt-1 w-32 bg-greenstone-800 border border-bone/20 rounded px-2 py-1 num" />
        </label>
        <label className="block">
          Website RSS
          <input value={fields.website_rss}
                 onChange={(e) => setFields({ ...fields, website_rss: e.target.value })}
                 className="block mt-1 w-full bg-greenstone-800 border border-bone/20 rounded px-2 py-1" />
        </label>
        <label className="block">
          Newswire query
          <input value={fields.newswire_query}
                 onChange={(e) => setFields({ ...fields, newswire_query: e.target.value })}
                 className="block mt-1 w-full bg-greenstone-800 border border-bone/20 rounded px-2 py-1" />
        </label>
        <label className="block">
          Management notes (workup section 6, rendered verbatim)
          <textarea value={notes} onChange={(e) => setNotes(e.target.value)} rows={6}
                    className="block mt-1 w-full bg-greenstone-800 border border-bone/20 rounded px-2 py-1" />
        </label>
        <button onClick={save} className="rounded border border-assay-gold px-3 py-1.5 text-assay-gold">
          Save
        </button>
      </div>
      <div className="space-y-3">
        <h3 className="text-xs uppercase text-bone/50">Tripwires</h3>
        {detail.tripwires.map((t) => (
          <div key={t.id} className="flex items-center justify-between rounded border border-bone/10 bg-greenstone-800 px-3 py-2">
            <div>
              {t.label}
              <span className="ml-2 text-xs text-bone/50">{JSON.stringify(t.params)}</span>
              <span className={`ml-2 text-xs uppercase ${t.status === 'fired' ? 'text-oxide-red' : t.status === 'armed' ? 'text-vein-green' : 'text-bone/40'}`}>
                {t.status}
              </span>
            </div>
            <div className="flex gap-1 text-xs">
              {t.status !== 'armed' && (
                <button onClick={() => setTripwire(t, 'armed')}
                        className="rounded border border-vein-green/60 px-2 py-0.5 text-vein-green">re-arm</button>
              )}
              {t.status !== 'disabled' && (
                <button onClick={() => setTripwire(t, 'disabled')}
                        className="rounded border border-bone/30 px-2 py-0.5 text-bone/60">disable</button>
              )}
            </div>
          </div>
        ))}
        <div className="flex gap-2">
          <input value={keyword} onChange={(e) => setKeyword(e.target.value)}
                 placeholder="Custom keyword (TW-9)"
                 className="flex-1 bg-greenstone-800 border border-bone/20 rounded px-2 py-1" />
          <button onClick={addKeyword} className="rounded border border-assay-gold px-3 py-1 text-assay-gold">
            Add
          </button>
        </div>
      </div>
    </div>
  )
}
