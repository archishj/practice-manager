interface Bar {
  label: string;
  value: number;
}

interface Props {
  bars: Bar[];
  /** Render a bar's value, e.g. formatMinor for money. */
  formatValue: (value: number) => string;
  height?: number;
}

/**
 * Dependency-free SVG bar chart (house style — no chart library). Bars carry
 * native <title> tooltips; empty periods show a 1px stub so gaps stay visible.
 */
export default function BarChart({ bars, formatValue, height = 160 }: Props) {
  const max = Math.max(...bars.map((b) => b.value), 1);
  const slot = 40;
  const chartHeight = height - 34; // room for labels
  const width = Math.max(bars.length * slot, 1);

  return (
    <svg
      className="bar-chart"
      viewBox={`0 0 ${width} ${height}`}
      role="img"
      aria-label="Bar chart"
    >
      {bars.map((bar, i) => {
        const barHeight = bar.value > 0 ? Math.max((bar.value / max) * chartHeight, 2) : 1;
        const x = i * slot + 6;
        const y = chartHeight - barHeight;
        return (
          <g key={bar.label}>
            <title>{`${bar.label}: ${formatValue(bar.value)}`}</title>
            <rect x={x} y={y} width={slot - 12} height={barHeight} rx="2" className="bar-chart-bar" />
            <text x={x + (slot - 12) / 2} y={height - 18} textAnchor="middle" className="bar-chart-label">
              {bar.label}
            </text>
          </g>
        );
      })}
      <line x1="0" y1={chartHeight} x2={width} y2={chartHeight} className="bar-chart-axis" />
    </svg>
  );
}
