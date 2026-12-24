import { num, useApi, type Spread } from '../api'
import { Bars } from '../chart'
import { Empty, ErrorBox, Loading, Status } from '../ui'

interface Real { runs: number; agree: number; seeds: number; seconds: Record<string, Spread>; damage_total: Spread }
interface Live { runs: number; same_as_start: number; same_as_end: number; same_as_either: number; differences_to_start: Spread; differences_to_end: Spread; backup_seconds: Record<string, Spread>; writes_meanwhile: Record<string, Spread>; total_error_start: Spread }
interface Results { e4?: Partial<Record<'public' | 'private', Real>>; live?: Partial<Record<'public' | 'private', Live>> }
const DEPS = ['public', 'private'] as const
const STEPS = [['recovery', 'Whole recovery'], ['restore', 'Restore all stores'], ['repair', 'Repair step (if used)'], ['restart', 'Restart the app'], ['finish_work', 'Finish remaining work']] as const
const range = (s: Spread, d = 1) => `${num(s.median, d)} (${num(s.q1, d)} to ${num(s.q3, d)})`

export function Comparison() {
  const { data, error, loading, reload } = useApi<Results>('/results')
  const e4 = data?.e4
  const longest = e4 && Math.max(...DEPS.map((d) => e4[d]?.seconds.recovery.median ?? 0))
  return (
    <>
      <h1>Public vs private</h1>
      <p className="lead">The same app, the same logs and the same backup plans on both deployments. All seconds were measured on one laptop. They say nothing about the speed of real AWS.</p>
      {loading && !data && <Loading what="experiment results" />}
      {error && (error.includes('make experiments') ? <Empty title="No results yet">{error}</Empty> : <ErrorBox message={error} retry={reload} />)}
      {data && !e4?.public && !e4?.private && <Empty title="Experiments E4 and E5 have not been run">They need both deployments: run make experiments.</Empty>}
      {e4 && (e4.public || e4.private) && <>
        <section className="panel">
          <h2>Do the engines agree?</h2>
          <table><thead><tr><th>Deployment</th><th className="n">Plans run on real stores</th><th className="n">Identical to the fast engine</th><th>Result</th></tr></thead>
            <tbody>{DEPS.map((d) => { const r = e4[d]; return r && <tr key={d}><td>{d}</td><td className="n">{r.runs}</td><td className="n">{r.agree}</td><td><Status ok={r.agree === r.runs}>{r.agree === r.runs ? 'Every record matches' : `${r.runs - r.agree} disagreements`}</Status></td></tr> })}</tbody></table>
        </section>
        <section className="panel">
          <h2>Recovery time on this machine</h2>
          <div className="two">{DEPS.map((d) => { const r = e4[d]; return r && <Bars key={d} unit=" s" digits={2} scale={longest} title={`${d} (median of ${r.runs})`} rows={STEPS.map(([k, name]) => ({ name, value: r.seconds[k].median, q1: r.seconds[k].q1, q3: r.seconds[k].q3, strong: k === 'recovery' }))} /> })}</div>
          <table><thead><tr><th>Step (seconds)</th>{DEPS.map((d) => <th key={d}>{d}, median (middle half)</th>)}</tr></thead>
            <tbody>{STEPS.map(([k, name]) => <tr key={k}><td>{name}</td>{DEPS.map((d) => <td key={d}>{e4[d] ? range(e4[d]!.seconds[k], 2) : 'not run'}</td>)}</tr>)}</tbody></table>
        </section>
      </>}
      {data?.live && (data.live.public || data.live.private) && <section className="panel">
        <h2>Backups under live traffic are not instant</h2>
        <p>The fast engine assumes that a backup is an instant copy. In live mode customers keep writing during the backup, so the result can differ from both the start and the end of the backup.</p>
        <div className="scroll"><table><thead><tr><th>Deployment</th><th className="n">Live runs</th><th className="n">Same problems as at the start</th><th className="n">Same as at the end</th><th>Records that differ from the start</th><th>Writes during the files backup</th></tr></thead>
          <tbody>{DEPS.map((d) => { const r = data.live![d]; return r && <tr key={d}><td>{d}</td><td className="n">{r.runs}</td><td className="n">{r.same_as_start}</td><td className="n">{r.same_as_end}</td><td>{range(r.differences_to_start)}</td><td>{range(r.writes_meanwhile.files)}</td></tr> })}</tbody></table></div>
      </section>}
    </>
  )
}
