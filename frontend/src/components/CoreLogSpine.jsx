/**
 * Signature element (§16.1): a vertical strip styled as a drill-core log —
 * ten interval markers with depth-style tick labels; the in-view section
 * highlighted in assay-gold; clicking an interval scrolls to the section.
 */
const SECTIONS = [
  ['1', 'Snapshot'],
  ['2', 'Valuation'],
  ['3', 'Cost & margin'],
  ['4', 'Treasury'],
  ['5', 'Structure'],
  ['6', 'Management'],
  ['7', 'Catalysts'],
  ['8', 'Risk shape'],
  ['9', 'Score'],
  ['10', 'Position'],
]

export default function CoreLogSpine({ active, onJump }) {
  return (
    <nav
      aria-label="Workup sections"
      className="hidden md:flex flex-col sticky top-4 self-start border-l-2 border-bone/20 pl-0"
    >
      {SECTIONS.map(([key, label], i) => (
        <button
          key={key}
          onClick={() => onJump(key)}
          className={`group flex items-center gap-2 py-2 pl-3 text-left border-l-2 -ml-0.5 ${
            active === key
              ? 'border-assay-gold text-assay-gold'
              : 'border-transparent text-bone/50 hover:text-bone'
          }`}
        >
          <span className="num text-[10px] w-8">{(i * 10).toFixed(0)}m</span>
          <span className="text-xs uppercase tracking-wide">{label}</span>
        </button>
      ))}
    </nav>
  )
}
