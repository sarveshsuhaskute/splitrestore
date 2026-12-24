import { useEffect, useState } from 'react'
import { api, num, type ByCategory, type Plan } from '../api'
import type { Shared } from '../App'
import { LineChart } from '../chart'
import { DamageBar, Empty, ErrorBox, Loading, RunPicker, planTimes } from '../ui'

interface Method { score: number; evaluations: number; seconds: number; history: number[]; plan: Plan; gap_s: number; counts: ByCategory; scores: ByCategory }
interface Job { id: string; status: 'running' | 'done' | 'failed'; error: string | null; waiting: string[]; objective: string; budget: number; seed: number; profile: string; methods: Record<string, Method> }
const NAME: Record<string, string> = { exhaustive: 'Exhaustive (every plan)', random: 'Random', guided: 'Guided local search', ai: 'AI-guided' }
const COLOR: Record<string, string> = { random: 'var(--lost)', guided: 'var(--torn)', ai: 'var(--external)' }

export function WorstCase({ run, setRun, setPlan, go }: Shared) {
  const [objective, setObjective] = useState('torn')
  const [budget, setBudget] = useState(200)
  const [job, setJob] = useState<Job | null>(null)
  const [error, setError] = useState<string | null>(null)
  const start = async () => {
    setError(null); setJob(null)
    try {
      const { id } = await api<{ id: string }>('/search', { ...run, objective, budget })
      setJob(await api<Job>(`/search/${id}`))
    } catch (e) { setError((e as Error).message) }
  }
  useEffect(() => {
    if (job?.status !== 'running') return
    const t = setTimeout(() => api<Job>(`/search/${job.id}`).then(setJob, (e) => { setError(e.message); setJob(null) }), 250)
    return () => clearTimeout(t)
  }, [job])
  const best = job && Object.entries(job.methods).sort((a, b) => b[1].score - a[1].score)[0]
  return (
    <>
      <h1>Worst case</h1>
      <p className="lead">Which backup times cause the most damage? Every method may test the same number of plans. With small traffic, all plans are tested as well, which gives the correct answer.</p>
      <div className="row toolbar">
        <RunPicker run={run} onChange={(r) => { setRun(r); setJob(null) }} />
        <label>Look for the most<select value={objective} onChange={(e) => setObjective(e.target.value)}><option value="torn">torn damage (timing gaps)</option><option value="total">total damage</option></select></label>
        <label>Tests per method<input type="number" min={10} max={1000} step={10} value={budget} onChange={(e) => setBudget(Math.trunc(+e.target.value))} /></label>
        <button className="primary" onClick={start} disabled={job?.status === 'running' || budget < 10 || budget > 1000}>Search</button>
      </div>
      {error && <ErrorBox message={error} retry={start} />}
      {job?.error && <ErrorBox message={job.error} retry={start} />}
      {!job && !error && <Empty title="No search yet">Choose a run and press Search.</Empty>}
      {job && <>
        {job.status === 'running' && <Loading what={`search results: ${job.waiting.map((m) => NAME[m]).join(', ')}`} />}
        {best && <section className="panel">
          <h2>Worst plan found so far</h2>
          <p><span className="total">{num(best[1].score)}</span> <span className="dim">{job.objective} damage score, found by {NAME[best[0]].toLowerCase()}. {planTimes(best[1].plan)} ({num(best[1].gap_s)} s apart).</span></p>
          {job.objective === 'total' && <p>Total damage is usually highest when everything is backed up as early as possible, because an older backup loses more data. Search for torn damage to see the effect of timing gaps alone.</p>}
          <DamageBar scores={best[1].scores} counts={best[1].counts} />
          <button onClick={() => { setPlan(best[1].plan); go('timeline') }}>Open in the timeline</button>
        </section>}
        {Object.keys(job.methods).length > 0 && <section className="panel">
          <LineChart title="Worst damage found after each test" xLabel="Plans tested" yLabel="Best score so far" tableStep={10}
            series={Object.entries(job.methods).filter(([, m]) => m.history.length).map(([n, m]) => ({ name: NAME[n], color: COLOR[n], points: m.history.map((v, i) => [i + 1, v] as [number, number]) }))} />
          <table><thead><tr><th>Method</th><th className="n">Worst score</th><th className="n">Plans tested</th><th className="n">Seconds</th></tr></thead>
            <tbody>{Object.entries(job.methods).map(([n, m]) => <tr key={n}><td>{NAME[n]}</td><td className="n">{num(m.score)}</td><td className="n">{num(m.evaluations)}</td><td className="n">{num(m.seconds, 2)}</td></tr>)}</tbody></table>
        </section>}
      </>}
    </>
  )
}
