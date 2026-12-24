import { useEffect, useMemo, useState } from 'react'
import { api, clock, num, useApi, type Outcome, type Plan, type Sla, type Store } from '../api'
import type { Shared } from '../App'
import { useWidth } from '../chart'
import { DamageBar, ErrorBox, Loading, Problems, Protections, RunPicker, SlaBox, cap } from '../ui'

interface Log { end: number; slot: [number, number]; events: [number, string, string, boolean][]; no_disaster_problems: number }
type Result = Outcome & { sla: Sla; engine_ms: number }
const LANES: Store[] = ['orders', 'files', 'sensors']

function Lanes({ log, plan, onMove }: { log: Log; plan: Plan; onMove: (s: Store | 'queue', t: number) => void }) {
  const [ref, width] = useWidth<HTMLDivElement>()
  const [drag, setDrag] = useState<Store | 'queue' | null>(null)
  const lo = Math.max(0, log.slot[0] - 120_000), hi = Math.min(log.end, log.slot[1] + 120_000)
  const L = 92, R = 44, H = 58
  const X = (t: number) => L + ((t - lo) / (hi - lo)) * (width - L - R)
  const T = (x: number) => Math.round(Math.min(hi, Math.max(lo, lo + ((x - L) / (width - L - R)) * (hi - lo))))
  const lanes: (Store | 'queue')[] = plan.queue === null ? LANES : [...LANES, 'queue']
  const times = lanes.map((s) => plan[s]!)
  const marks = useMemo(() => Array.from({ length: 30 }, (_, i) => i * 120_000).filter((t) => t >= lo && t <= hi), [lo, hi])
  const step = (s: Store | 'queue', dir: number, far: boolean) => {
    const own = log.events.filter((e) => e[1] === s).map((e) => e[0])
    const t = plan[s]!
    const near = dir > 0 ? own.find((v) => v > t) : own.findLast((v) => v < t)
    onMove(s, Math.min(hi, Math.max(lo, far ? t + dir * 30_000 : near ?? t)))
  }
  return (
    <div ref={ref} onPointerMove={(e) => drag && onMove(drag, T(e.clientX - e.currentTarget.getBoundingClientRect().left))}
      onPointerUp={() => setDrag(null)} onPointerCancel={() => setDrag(null)}>
      <svg width={width} height={lanes.length * H + 34}>
        <rect className="gap" x={X(Math.min(...times))} width={X(Math.max(...times)) - X(Math.min(...times))} y={0} height={lanes.length * H - 8} />
        {lanes.map((s, i) => (
          <g key={s}>
            <text x={0} y={i * H + 32} className="lane-name">{cap(s)}</text>
            <rect className="lane" x={L} width={width - L - R} y={i * H + 14} height={24} rx={4} />
            {log.events.filter((e) => e[1] === s && e[0] >= lo && e[0] <= hi).map((e) => <line key={e[0]} className={e[3] ? 'tick hot' : 'tick'} x1={X(e[0])} x2={X(e[0])} y1={i * H + 17} y2={i * H + 35} />)}
          </g>
        ))}
        {lanes.map((s, i) => (
          <g key={s} className="handle" tabIndex={0} role="slider" aria-label={`${s} backup time`} aria-valuemin={lo} aria-valuemax={hi} aria-valuenow={plan[s]!} aria-valuetext={clock(plan[s]!)}
            transform={`translate(${X(plan[s]!)},${i * H})`}
            onPointerDown={(e) => { e.preventDefault(); (e.currentTarget as SVGGElement).focus(); setDrag(s) }}
            onKeyDown={(e) => { const d = e.key === 'ArrowRight' ? 1 : e.key === 'ArrowLeft' ? -1 : 0; if (d) { e.preventDefault(); step(s, d, e.shiftKey) } }}>
            <line y1={12} y2={42} /><rect x={-38} y={-1 + 0} width={76} height={20} rx={4} transform="translate(0,1)" /><text y={15} textAnchor="middle">{clock(plan[s]!)}</text>
          </g>
        ))}
        {marks.filter((_, i) => width > 600 || i % 3 === 0).map((t) => <text key={t} x={X(t)} y={lanes.length * H + 18} textAnchor="middle">{clock(t, false)}</text>)}
      </svg>
    </div>
  )
}

export function Timeline({ run, setRun, plan, setPlan, go }: Shared) {
  const { data: log, error, reload } = useApi<Log>(`/runs/${run.profile}/${run.seed}?protections=${(run.protections ?? []).join(',')}`)
  const [result, setResult] = useState<Result | null>(null)
  const [failed, setFailed] = useState<string | null>(null)
  const [risk, setRisk] = useState<{ predicted_total: number } | null>(null)
  useEffect(() => {
    if (log && !plan) {
      const t = log.slot[0] + 60_000
      setPlan({ orders: t + 120_000, files: t, sensors: t + 60_000, queue: null, pause_ms: 0, repair: false })
    }
  }, [log, plan, setPlan])
  const key = plan && JSON.stringify([plan, run])
  useEffect(() => {
    if (!plan || !log) return
    let live = true
    const t = setTimeout(async () => {
      try {
        const r = await api<Result>('/evaluate', { ...run, plan })
        if (live) { setResult(r); setFailed(null) }
        const p = plan.repair || plan.queue !== null || run.protections?.length ? null : await api<{ predicted_total: number }>('/model/predict', { ...run, plan })
        if (live) setRisk(p)
      } catch (e) { if (live) setFailed((e as Error).message) }
    }, 40)
    return () => { live = false; clearTimeout(t) }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, log])
  const align = () => { if (plan) { const t = Math.max(plan.orders, plan.files, plan.sensors); setPlan({ ...plan, orders: t, files: t, sensors: t, queue: plan.queue === null ? null : t }) } }
  const gap = plan ? (Math.max(plan.orders, plan.files, plan.sensors, plan.queue ?? 0) - Math.min(plan.orders, plan.files, plan.sensors, plan.queue ?? Infinity)) / 1000 : 0
  return (
    <>
      <h1>Timeline</h1>
      <p className="lead">Drag the backup time of each store. The fast engine rebuilds the restored app and checks every rule after each move.</p>
      <div className="row toolbar">
        <RunPicker run={run} onChange={(r) => { setResult(null); setRun(r) }} />
        <button onClick={align} disabled={!plan}>Align all backups</button>
        {plan && <><label><input type="checkbox" checked={plan.queue !== null} onChange={(e) => setPlan({ ...plan, queue: e.target.checked ? plan.orders : null })} />Back up the queue</label>
          <label><input type="checkbox" checked={plan.repair} onChange={(e) => setPlan({ ...plan, repair: e.target.checked })} />Repair step</label>
          <Protections value={run.protections ?? []} onChange={(protections) => { const keep = plan; setRun({ ...run, protections }); setPlan(keep) }} /></>}
      </div>
      {error && <ErrorBox message={error} retry={reload} />}
      {!log && !error && <Loading what="the event log" />}
      {log && plan && <section className="panel">
        <Lanes log={log} plan={plan} onMove={(s, t) => setPlan({ ...plan, [s]: t })} />
        <p className="dim">Each line is one committed write, red lines are readings above 8 °C. The backups are {num(gap)} s apart. With the keyboard, the arrow keys move a backup to the next write, and Shift moves it by 30 s.</p>
      </section>}
      {failed && <ErrorBox message={failed} />}
      {log && !result && !failed && <Loading what="the damage" />}
      {result && <>
        <section className="panel">
          <div className="row between"><p><span className="total">{num(result.total)}</span> <span className="dim">damage score from {num(result.count)} problems, computed in {num(result.engine_ms, 1)} ms{risk && `. The risk model predicted ${num(risk.predicted_total)} without running the engine.`}</span></p>
            <button onClick={() => go('incident')}>Open the incident report</button></div>
          <DamageBar scores={result.scores} counts={result.counts} />
          <SlaBox sla={result.sla} />
        </section>
        <Problems outcome={result} />
      </>}
    </>
  )
}
