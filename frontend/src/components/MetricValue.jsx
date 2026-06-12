import { useState } from 'react'

/**
 * State rules (§16.3):
 * - insufficient_data → render — with a tooltip naming the missing inputs
 * - stale_inputs → amber dot beside the value, tooltip shows the as_of date
 */
export default function MetricValue({ metric, format }) {
  const [open, setOpen] = useState(false)
  if (!metric || metric.status === 'insufficient_data') {
    const missing = metric?.missing?.join(', ') || 'inputs unavailable'
    return (
      <span
        className="relative text-bone/40"
        data-testid="insufficient"
        onMouseEnter={() => setOpen(true)}
        onMouseLeave={() => setOpen(false)}
        onFocus={() => setOpen(true)}
        onBlur={() => setOpen(false)}
        tabIndex={0}
      >
        —
        {open && (
          <span
            role="tooltip"
            className="absolute z-20 left-0 top-full mt-1 w-56 rounded bg-greenstone-800 border border-bone/20 p-2 text-xs text-bone"
          >
            Missing: {missing}
          </span>
        )}
      </span>
    )
  }
  const display =
    metric.value_text ?? (format ? format(metric.value) : String(metric.value))
  const stale = metric.flags?.stale_inputs
  const manual = Object.keys(metric.flags || {}).some((k) => k.startsWith('manual_avg'))
  return (
    <span className="num inline-flex items-center gap-1">
      {display}
      {stale && (
        <span
          data-testid="stale-dot"
          title="Stale inputs (older than 200 days)"
          className="inline-block w-2 h-2 rounded-full bg-amber-flag"
        />
      )}
      {manual && (
        <span title="Uses a manually entered metal price" className="text-amber-flag">
          ⚠
        </span>
      )}
    </span>
  )
}
