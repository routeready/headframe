import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import MetricValue from '../components/MetricValue'
import ProvenancePopover from '../components/ProvenancePopover'
import ShapeTag from '../components/ShapeTag'

describe('ProvenancePopover (§16.1 provenance affordance)', () => {
  it('shows value with dotted underline and opens popover on hover', () => {
    render(
      <ProvenancePopover
        value="12,500,000"
        unit="CAD"
        source="Q1 2026 MD&A"
        asOf="2026-03-31"
        confidence={0.95}
        method="llm"
      />,
    )
    const trigger = screen.getByTestId('provenance')
    expect(trigger).toHaveClass('provenance')
    expect(screen.queryByTestId('provenance-popover')).toBeNull()

    fireEvent.mouseEnter(trigger)
    const popover = screen.getByTestId('provenance-popover')
    expect(popover).toHaveTextContent('Q1 2026 MD&A')
    expect(popover).toHaveTextContent('2026-03-31')
    expect(popover).toHaveTextContent('0.95')
    expect(popover).toHaveTextContent('llm')

    fireEvent.mouseLeave(trigger)
    expect(screen.queryByTestId('provenance-popover')).toBeNull()
  })

  it('labels manual entries as such', () => {
    render(<ProvenancePopover value="7.25" unit="USD/lb" method="manual" asOf="2026-06-01" />)
    fireEvent.mouseEnter(screen.getByTestId('provenance'))
    expect(screen.getByTestId('provenance-popover')).toHaveTextContent('Manual entry')
  })
})

describe('MetricValue (§16.3 state rules)', () => {
  it('renders — with missing-inputs tooltip for insufficient_data', () => {
    render(
      <MetricValue
        metric={{ status: 'insufficient_data', missing: ['total_debt', 'last_close'] }}
      />,
    )
    const el = screen.getByTestId('insufficient')
    expect(el).toHaveTextContent('—')
    fireEvent.mouseEnter(el)
    expect(screen.getByRole('tooltip')).toHaveTextContent('total_debt, last_close')
  })

  it('renders the value with an amber dot when inputs are stale', () => {
    render(
      <MetricValue
        metric={{ status: 'ok', value: 42.5, flags: { stale_inputs: true } }}
        format={(v) => v.toFixed(1)}
      />,
    )
    expect(screen.getByText('42.5')).toBeInTheDocument()
    expect(screen.getByTestId('stale-dot')).toBeInTheDocument()
  })

  it('renders value_text for categorical metrics', () => {
    render(<MetricValue metric={{ status: 'ok', value: null, value_text: 'within' }} />)
    expect(screen.getByText('within')).toBeInTheDocument()
  })
})

describe('ShapeTag', () => {
  it('renders each shape with its assay-tag color class', () => {
    const { rerender } = render(<ShapeTag shape="compounder" />)
    expect(screen.getByText('compounder')).toHaveClass('border-vein-green')
    rerender(<ShapeTag shape="lottery" />)
    expect(screen.getByText('lottery')).toHaveClass('border-oxide-red')
    rerender(<ShapeTag shape={null} />)
    expect(screen.getByText('unclassified')).toBeInTheDocument()
  })
})
