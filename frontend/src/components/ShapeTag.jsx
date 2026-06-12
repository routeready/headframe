/** Risk shape as an assay tag: bordered, mono type, slightly rotated (§16.1). */
const STYLES = {
  compounder: 'border-vein-green text-vein-green',
  torque: 'border-core-copper text-core-copper',
  lottery: 'border-oxide-red text-oxide-red',
  unclassified: 'border-bone/50 text-bone/50',
}

export default function ShapeTag({ shape, className = '' }) {
  const key = shape || 'unclassified'
  return (
    <span
      className={`inline-block -rotate-2 border px-2 py-0.5 font-mono text-xs uppercase tracking-widest ${STYLES[key] || STYLES.unclassified} ${className}`}
    >
      {key}
    </span>
  )
}
