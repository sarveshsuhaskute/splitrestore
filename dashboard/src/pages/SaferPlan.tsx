import { num, useApi, type Outcome, type Plan, type Spread } from '../api'
import type { Shared } from '../App'
import { Bars, LineChart } from '../chart'
import { DamageBar, Empty, ErrorBox, Loading, RunPicker, planTimes } from '../ui'

interface Row { name: string; details: string; broken: Spread; broken_count: Spread; no_prescription_count: Spread; total: Spread; torn: Spread; external: Spread; unfinished: Spread }
interface Curve { pause_s: number; repair: boolean; broken: Spread; torn: Spread; delayed_writes: Spread }
interface Results { e3?: { recommended: { name: string }; rows: Row[]; pause_curve: Curve[]; tuning_seeds: number; unseen_seeds: number; candidates: number; pause_curve_schedule: string } }
type Side = Outcome & { schedule: { name: string }; plan: Plan; delayed_writes: number }

export function SaferPlan({ run, setRun, setPlan, go }: Shared) {
  const { data, error, loading, reload } = useApi<Results>('/results')
  const { data: live, error: liveError } = useApi<{ before: Side; after: Side }>(data?.e3 ? '/safer' : null, run)
  const e3 = data?.e3
  const max = live ? Math.max(live.before.total, live.after.total) : 1
  const base = e3?.rows.filter((r) => !['Recommended', 'Best without repair', 'All at the same instant (ideal)'].includes(r.name))
  const rec = e3?.rows.find((r) => r.name === 'Recommended')
  const ref = base && base.reduce((a, b) => (a.broken.mean < b.broken.mean ? a : b))
  return (
    <>
      <h1>Safer plan</h1>
      {loading && !data && <Loading what="experiment results" />}
      {error && (error.includes('make experiments') ? <Empty title="No results yet">{error}</Empty> : <ErrorBox message={error} retry={reload} />)}
      {e3 && rec && ref && <>
        <p className="lead">Recommended: {e3.recommended.name}. It was chosen from {num(e3.candidates)} schedules on {e3.tuning_seeds} runs and then tested on {e3.unseen_seeds} runs it had never seen.</p>
        <section className="panel">
          <Bars title={`Damage from broken rules on ${e3.unseen_seeds} unseen runs (median score, lower is better)`}
            rows={e3.rows.map((r) => ({ name: r.name, note: r.details === r.name ? undefined : r.details, value: r.broken.median, q1: r.broken.q1, q3: r.broken.q3, strong: r.name === 'Recommended' }))} />
          <p>Compared with the best simple baseline ({ref.name.toLowerCase()}), the mean falls from {num(ref.broken.mean, 1)} to {num(rec.broken.mean, 1)}, which is {num((1 - rec.broken.mean / ref.broken.mean) * 100)}% less.
            What remains are mostly orders without a prescription file: {num(rec.no_prescription_count.median, 1)} per run (median), up to {num(rec.no_prescription_count.max)}. No repair can recreate a file that no backup contains. The plan is safer, not safe.</p>
          <div className="scroll"><table><thead><tr><th>Schedule</th><th className="n">Broken rules</th><th className="n">Torn</th><th className="n">External</th><th className="n">Unfinished</th><th className="n">Total with lost data</th></tr></thead>
            <tbody>{e3.rows.map((r) => <tr key={r.name}><td>{r.name}</td><td className="n">{num(r.broken_count.median, 1)}</td>{[r.torn, r.external, r.unfinished, r.total].map((v, i) => <td key={i} className="n">{num(v.median, 1)}</td>)}</tr>)}</tbody></table></div>
        </section>
        <section className="panel">
          <LineChart title="Damage against the length of the write pause" xLabel="Write pause (s)" yLabel="Mean damage score"
            series={[['Torn, no repair', false, 'torn', 'var(--torn)'], ['All broken rules, no repair', false, 'broken', 'var(--external)'], ['All broken rules, with repair', true, 'broken', 'var(--unfinished)']]
              .map(([name, rep, k, color]) => ({ name: name as string, color: color as string, points: e3.pause_curve.filter((c) => c.repair === rep).map((c) => [c.pause_s, c[k as 'torn'].mean] as [number, number]) }))} />
          <p>Schedule: {e3.pause_curve_schedule}. A pause has to last until the last backup has started. It then removes torn damage, but it moves the backup point earlier, so more payments lose their order. The pause alone is therefore not the answer.</p>
        </section>
        <h2>Before and after on one run</h2>
        <div className="row toolbar"><RunPicker run={run} onChange={setRun} /></div>
        {liveError && <ErrorBox message={liveError} />}
        {!live && !liveError && <Loading what="both plans" />}
        {live && <div className="two">{(['before', 'after'] as const).map((k) => <section key={k} className="panel">
          <h2>{k === 'before' ? 'Before' : 'After'}: {live[k].broken_rules} broken rules</h2>
          <p className="dim">{live[k].schedule.name}. {planTimes(live[k].plan)}.</p>
          <DamageBar scores={live[k].scores} counts={live[k].counts} max={max} />
          <button onClick={() => { setPlan(live[k].plan); go('timeline') }}>Open in the timeline</button>
        </section>)}</div>}
      </>}
      {data && !e3 && <Empty title="Experiment E3 has not been run">Run make experiments.</Empty>}
    </>
  )
}
