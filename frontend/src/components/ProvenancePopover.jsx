import { useState } from 'react'

/**
 * The visible face of the fact store (§16.1): every sourced number renders
 * with a dotted underline; hover/tap opens value, unit, source document,
 * as-of, confidence, and method.
 */
export default function ProvenancePopover({ value, unit, source, asOf, confidence, method, children }) {
  const [open, setOpen] = useState(false)
  return (
    <span
      className="relative provenance"
      data-testid="provenance"
      onMouseEnter={() => setOpen(true)}
      onMouseLeave={() => setOpen(false)}
      onClick={() => setOpen((o) => !o)}
      onFocus={() => setOpen(true)}
      onBlur={() => setOpen(false)}
      tabIndex={0}
    >
      <span className="num">{children ?? value}</span>
      {open && (
        <span
          role="tooltip"
          data-testid="provenance-popover"
          className="absolute z-30 left-0 top-full mt-1 w-64 rounded border border-assay-gold/40 bg-greenstone-800 p-3 text-xs shadow-xl"
        >
          <span className="block num text-sm text-assay-gold">
            {value} {unit}
          </span>
          <span className="block mt-1 text-bone/80">
            {method === 'manual' ? 'Manual entry' : `Source: ${source || 'unknown'}`}
          </span>
          <span className="block text-bone/60">as of {asOf || '—'}</span>
          {confidence != null && (
            <span className="block text-bone/60">
              confidence <span className="num">{confidence}</span> · {method}
            </span>
          )}
        </span>
      )}
    </span>
  )
}
