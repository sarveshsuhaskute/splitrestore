import { useEffect, useRef, useState } from 'react'
import { num } from './api'

export interface Series { name: string; color: string; points: [number, number][]; band?: [number, number, number][] }

export function useWidth<T extends HTMLElement>() {
  const ref = useRef<T>(null)
  const [w, setW] = useState(800)
  useEffect(() => {
    if (!ref.current) return
    const o = new ResizeObserver(([e]) => setW(Math.max(280, e.contentRect.width)))
    o.observe(ref.current)
    return () => o.disconnect()
  }, [])
  return [ref, w] as const
}

export function niceTicks(max: number, count = 5) {
  if (max <= 0) return [0, 1]
  const raw = max / count
  const mag = 10 ** Math.floor(Math.log10(raw))
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw)!
  return Array.from({ length: Math.ceil(max / step - 1e-9) + 1 }, (_, i) => +(i * step).toFixed(10))
}

/** Line chart with a crosshair that reads every series at once, and a table with the same numbers. */
export function LineChart({ series, xLabel, yLabel, title, height = 300, digits = 1, percent = false, tableStep = 1 }: {
  series: Series[]; xLabel: string; yLabel: string; title: string; height?: number; digits?: number; percent?: boolean; tableStep?: number
}) {
  const [ref, width] = useWidth<HTMLDivElement>()
  const [at, setAt] = useState<number | null>(null)
  const m = { l: 56, r: 16, t: 12, b: 44 }
  const xs = [...new Set(series.flatMap((s) => s.points.map((p) => p[0])))].sort((a, b) => a - b)
  if (!xs.length) return null
  const fmt = (v: number) => percent ? `${num(v * 100, v < 1 && v > 0 ? digits : 0)}%` : num(v, Number.isInteger(v) ? 0 : digits)
  const maxY = Math.max(...series.flatMap((s) => [...s.points.map((p) => p[1]), ...(s.band ?? []).map((b) => b[2])]))
  const yt = percent ? [0, 0.25, 0.5, 0.75, 1] : niceTicks(maxY)
  const x0 = xs[0], x1 = xs[xs.length - 1] === x0 ? x0 + 1 : xs[xs.length - 1]
  const X = (v: number) => m.l + ((v - x0) / (x1 - x0)) * (width - m.l - m.r)
  const Y = (v: number) => height - m.b - (v / yt[yt.length - 1]) * (height - m.t - m.b)
  const xt = xs.length <= 10 ? xs : niceTicks(x1).filter((v) => v >= x0 && v <= x1)
  const line = (p: [number, number][]) => p.map(([x, y], i) => `${i ? 'L' : 'M'}${X(x).toFixed(1)},${Y(y).toFixed(1)}`).join('')
  const near = (px: number) => xs.reduce((a, b) => (Math.abs(X(b) - px) < Math.abs(X(a) - px) ? b : a))
  const value = (s: Series, x: number) => s.points.filter((p) => p[0] <= x).at(-1)?.[1]
  return (
    <figure className="chart" ref={ref}>
      <figcaption>{title}</figcaption>
      {series.length > 1 && <ul className="keys">{series.map((s) => <li key={s.name}><i style={{ background: s.color }} aria-hidden />{s.name}</li>)}</ul>}
      <div className="plot">
        <svg width={width} height={height} role="img" aria-label={title} tabIndex={0}
          onPointerMove={(e) => setAt(near(e.clientX - e.currentTarget.getBoundingClientRect().left))}
          onPointerLeave={() => setAt(null)} onBlur={() => setAt(null)}
          onKeyDown={(e) => {
            const d = e.key === 'ArrowRight' ? 1 : e.key === 'ArrowLeft' ? -1 : 0
            if (d) { e.preventDefault(); setAt(xs[Math.min(xs.length - 1, Math.max(0, (at === null ? -1 : xs.indexOf(at)) + d))]) }
          }}>
          {yt.map((v) => <g key={v}><line x1={m.l} x2={width - m.r} y1={Y(v)} y2={Y(v)} className="grid" />
            <text x={m.l - 8} y={Y(v) + 4} textAnchor="end">{fmt(v)}</text></g>)}
          {xt.map((v) => <text key={v} x={X(v)} y={height - m.b + 20} textAnchor="middle">{num(v)}</text>)}
          <text x={(m.l + width - m.r) / 2} y={height - 4} textAnchor="middle" className="axis">{xLabel}</text>
          {series.map((s) => s.band && <path key={s.name + 'b'} fill={s.color} opacity={0.1}
            d={line(s.band.map((b) => [b[0], b[2]])) + 'L' + line([...s.band].reverse().map((b) => [b[0], b[1]])).slice(1) + 'Z'} />)}
          {at !== null && <line x1={X(at)} x2={X(at)} y1={m.t} y2={height - m.b} className="cross" />}
          {series.map((s) => <path key={s.name} d={line(s.points)} fill="none" stroke={s.color} strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />)}
          {at !== null && series.map((s) => { const v = value(s, at); return v === undefined ? null
            : <circle key={s.name} cx={X(at)} cy={Y(v)} r={5} fill={s.color} className="dot" /> })}
        </svg>
        {at !== null && (
          <div className="tip" style={X(at) > width / 2 ? { right: width - X(at) + 12 } : { left: X(at) + 12 }}>
            <b>{xLabel}: {num(at)}</b>
            {series.map((s) => <span key={s.name}><i style={{ background: s.color }} aria-hidden />{s.name}<em>{value(s, at) === undefined ? '–' : fmt(value(s, at)!)}</em></span>)}
          </div>
        )}
      </div>
      <details className="data"><summary>Show as table</summary>
        <table><thead><tr><th>{xLabel}</th>{series.map((s) => <th key={s.name} className="n">{s.name}</th>)}</tr></thead>
          <tbody>{xs.filter((_, i) => i % tableStep === 0 || i === xs.length - 1).map((x) => <tr key={x}><td>{num(x)}</td>
            {series.map((s) => <td key={s.name} className="n">{value(s, x) === undefined ? '–' : fmt(value(s, x)!)}</td>)}</tr>)}</tbody></table>
        <p className="dim">Vertical axis: {yLabel}</p>
      </details>
    </figure>
  )
}

/** Horizontal bars for one measure, each with its own value and an optional middle-half range. */
export function Bars({ title, rows, unit = '', digits = 1, scale }: {
  title: string; unit?: string; digits?: number; scale?: number // same scale for charts that are compared side by side
  rows: { name: string; value: number; q1?: number; q3?: number; note?: string; strong?: boolean }[]
}) {
  const max = scale ?? Math.max(...rows.map((r) => Math.max(r.value, r.q3 ?? 0)), 1e-9)
  return (
    <figure className="chart bars">
      <figcaption>{title}</figcaption>
      {rows.map((r) => (
        <div key={r.name} className="bar" title={`${r.name}: ${num(r.value, digits)}${unit}${r.q1 !== undefined ? `, middle half ${num(r.q1, digits)} to ${num(r.q3!, digits)}` : ''}`}>
          <span className="name">{r.name}{r.note && <small>{r.note}</small>}</span>
          <span className="track"><i className={r.strong ? 'strong' : ''} style={{ width: `${(r.value / max) * 82}%` }} />
            <b>{num(r.value, digits)}{unit}</b></span>
        </div>
      ))}
    </figure>
  )
}
