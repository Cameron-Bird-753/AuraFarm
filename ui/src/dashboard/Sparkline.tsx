interface SparklineProps {
  values: number[]
  /** Accessible description, e.g. "CPU, last 24 samples". */
  label: string
  width?: number
  height?: number
}

/** A small hand-made SVG line chart of `values` (scaled to their own min and max). */
export function Sparkline({ values, label, width = 120, height = 28 }: SparklineProps) {
  if (values.length < 2) {
    return null
  }
  const min = Math.min(...values)
  const max = Math.max(...values)
  const range = max - min || 1
  const step = width / (values.length - 1)
  const points = values
    .map((value, index) => {
      const x = (index * step).toFixed(1)
      const y = (height - 2 - ((value - min) / range) * (height - 4)).toFixed(1)
      return `${x},${y}`
    })
    .join(' ')
  return (
    <svg
      className="sparkline"
      role="img"
      aria-label={label}
      viewBox={`0 0 ${width} ${height}`}
      width={width}
      height={height}
    >
      <polyline points={points} fill="none" stroke="currentColor" strokeWidth="1.5" />
    </svg>
  )
}
