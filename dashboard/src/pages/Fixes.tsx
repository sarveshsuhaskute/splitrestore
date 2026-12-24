import { useState } from 'react'
import { num, useApi, type Spread } from '../api'
import { Bars, LineChart } from '../chart'
import { Empty, ErrorBox, Loading, Status } from '../ui'

type Measure = 'broken' | 'double_charges' | 'stuck_orders' | 'nameless_orders'
type Fix = Record<Measure | 'torn' | 'external' | 'unfinished' | 'total', Spread> & { fix: string; schedule: string }
interface Slow { backup: string; torn: Spread; broken: Spread; broken_predicted: Spread; seconds: Spread; writes_meanwhile: Spread }
interface K8s {
  step_seconds: number; orders: number; repeats: number
  scaling: { workers: number; seconds: Spread; speedup: number; broken_rules: number }[]
  failover: { idempotency: boolean; runs: number; orders: number; completed: number; killed_pods: number; double_charges: number; other_broken_rules: number }[]
  autoscaling: { rows: { second: number; pods: number; requests_per_second: number; median_ms: number | null }[]; errors: number; clients: number }
}
interface Results { e7?: { seeds: number; rows: Fix[] }; e8?: Partial<Record<'public' | 'private', { seeds: number; rows: Slow[] }>>; e9?: K8s }
const SCHEDULE: Record<string, string> = { 'files first': 'files, sensors, orders', 'recommended order': 'orders, sensors, files' }

export function Fixes() {
  const { data, error, loading, reload } = useApi<Results>('/results')
  const [schedule, setSchedule] = useState('files first')
  const e7 = data?.e7, e8 = data?.e8, e9 = data?.e9
  const rows = e7?.rows.filter((r) => r.schedule === schedule) ?? []
  return (
    <>
      <h1>Fixes and scaling</h1>
      <p className="lead">Do the textbook protections help after a restore? How should a backup be taken? What happens when workers are added or killed?</p>
      {loading && !data && <Loading what="experiment results" />}
      {error && (error.includes('make experiments') ? <Empty title="No results yet">{error}</Empty> : <ErrorBox message={error} retry={reload} />)}
      {data && !e7 && <Empty title="Experiment E7 has not been run">Run make experiments.</Empty>}
      {e7 && <section className="panel">
        <div className="row between"><h2>Standard fixes on {e7.seeds} unseen runs</h2>
          <label>Backup order<select value={schedule} onChange={(e) => setSchedule(e.target.value)}>{Object.entries(SCHEDULE).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label></div>
        <Bars title="Damage from broken rules (mean score, lower is better)" rows={rows.map((r) => ({ name: r.fix, value: r.broken.mean, strong: r.fix.startsWith('Repair') || r.fix === 'All three' }))} />
        <div className="scroll"><table><thead><tr><th>Mean per disaster</th><th className="n">Double charges</th><th className="n">Stuck orders</th><th className="n">Rebuilt orders without a name</th></tr></thead>
          <tbody>{rows.map((r) => <tr key={r.fix}><td>{r.fix}</td>{(['double_charges', 'stuck_orders', 'nameless_orders'] as const).map((k) => <td key={k} className="n">{num(r[k].mean, 2)}</td>)}</tr>)}</tbody></table></div>
        <br /><p>An outbox or a queue backup makes the app do forgotten work again. Without an idempotency key, that can charge a customer twice. Both fixes together are safe, but only the repair step brings back orders that the backup never contained, and only if the payment company stores enough about them.</p>
      </section>}
      {e8 && (e8.public || e8.private) && <section className="panel">
        <h2>Consistent snapshot or naive export?</h2>
        <p>All stores were backed up at the same moment under live traffic. Every contradiction therefore comes from the way the backup was taken.</p>
        {(['public', 'private'] as const).map((d) => e8[d] && <div key={d} className="scroll"><h3>{d}</h3><table><thead><tr><th>Backup</th><th className="n">Real seconds</th><th className="n">Writes meanwhile</th><th className="n">Torn problems</th><th className="n">Broken rules</th><th className="n">Predicted</th></tr></thead>
          <tbody>{e8[d]!.rows.map((r) => <tr key={r.backup}><td>{r.backup}</td><td className="n">{num(r.seconds.median, 1)}</td><td className="n">{num(r.writes_meanwhile.median)}</td><td className="n">{num(r.torn.median, 1)}</td><td className="n">{num(r.broken.median, 1)}</td><td className="n">{num(r.broken_predicted.median, 1)}</td></tr>)}</tbody></table><br /></div>)}
      </section>}
      {data && !e9 && <Empty title="The Kubernetes experiment has not been run">Run make k8s. It starts a one-node cluster in Docker.</Empty>}
      {e9 && <>
        <section className="panel">
          <h2>More workers after a restore (Kubernetes)</h2>
          <div className="two">
            <LineChart title={`Time to finish ${e9.orders} waiting orders`} xLabel="Worker pods" yLabel="Seconds (median)" height={260}
              series={[{ name: 'Seconds', color: 'var(--torn)', points: e9.scaling.map((r) => [r.workers, r.seconds.median]) }]} />
            <div><h3>Killing workers during the work</h3>
              <table><thead><tr><th>Idempotency key</th><th className="n">Pods killed</th><th className="n">Orders finished</th><th className="n">Double charges</th></tr></thead>
                <tbody>{e9.failover.map((r) => <tr key={String(r.idempotency)}><td>{r.idempotency ? 'on' : 'off'}</td><td className="n">{r.killed_pods}</td><td className="n">{num(r.completed)} of {num(r.orders)}</td>
                  <td><Status ok={r.double_charges === 0}>{r.double_charges}</Status></td></tr>)}</tbody></table></div>
          </div>
          <p className="dim">Every write of a worker was slowed down by {num(e9.step_seconds, 2)} s to stand for a slow payment company. This value is invented. All pods share one laptop.</p>
        </section>
        <section className="panel">
          <h2>Autoscaling of the API</h2>
          <p>{e9.autoscaling.clients} clients send requests without a pause. {e9.autoscaling.errors} requests failed.</p>
          <div className="two">
            <LineChart title="API pods" xLabel="Seconds of load" yLabel="Pods" height={230} series={[{ name: 'Pods', color: 'var(--torn)', points: e9.autoscaling.rows.map((r) => [r.second, r.pods]) }]} />
            <LineChart title="Requests per second" xLabel="Seconds of load" yLabel="Requests per second" height={230} series={[{ name: 'Requests per second', color: 'var(--torn)', points: e9.autoscaling.rows.map((r) => [r.second, r.requests_per_second]) }]} />
          </div>
        </section>
      </>}
    </>
  )
}
