import { useState, type ReactNode } from 'react'
import { clock, num, type ByCategory, type Category, type Outcome, type Problem, type Protection, type Run, type Sla } from './api'

export const CATEGORIES: Category[] = ['torn', 'external', 'unfinished', 'lost']
export const MEANING: Record<Category, string> = {
  torn: 'Restored stores contradict each other',
  external: 'The app disagrees with the payment company',
  unfinished: 'Work is stuck because its queue message is gone',
  lost: 'Data written after the backup is missing',
}
export const cap = (s: string) => s[0].toUpperCase() + s.slice(1)

export function Loading({ what }: { what: string }) {
  return <p className="state" role="status"><span className="spinner" aria-hidden />Loading {what}</p>
}
export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return <div className="state empty"><strong>{title}</strong>{children && <p>{children}</p>}</div>
}
export function ErrorBox({ message, retry }: { message: string; retry?: () => void }) {
  return (
    <div className="state error" role="alert">
      <strong>✕ {message}</strong>
      {retry && <button onClick={retry}>Try again</button>}
    </div>
  )
}

export function Status({ ok, children }: { ok: boolean | null; children: ReactNode }) {
  const c = ok === null ? 'none' : ok ? 'good' : 'bad'
  return <span className={`status ${c}`}><i aria-hidden>{ok === null ? '–' : ok ? '✓' : '✕'}</i>{children}</span>
}

export function RunPicker({ run, onChange, profiles = ['small', 'low', 'normal', 'high'] }:
  { run: Run; onChange: (r: Run) => void; profiles?: string[] }) {
  return (
    <>
      <label>Traffic
        <select value={run.profile} onChange={(e) => onChange({ ...run, profile: e.target.value })}>
          {profiles.map((p) => <option key={p}>{p}</option>)}
        </select>
      </label>
      <label>Seed
        <input type="number" min={0} max={99999} value={run.seed}
          onChange={(e) => onChange({ ...run, seed: Math.min(99999, Math.max(0, Math.trunc(+e.target.value) || 0)) })} />
      </label>
    </>
  )
}

export function Protections({ value, onChange, disabled }: { value: Protection[]; onChange: (v: Protection[]) => void; disabled?: boolean }) {
  const names: [Protection, string][] = [['idempotency', 'Idempotency key'], ['outbox', 'Outbox']]
  return <>{names.map(([p, name]) => <label key={p}><input type="checkbox" checked={value.includes(p)} disabled={disabled}
    onChange={(e) => onChange(e.target.checked ? [...value, p].sort() : value.filter((x) => x !== p))} />{name}</label>)}</>
}

/** Stacked bar of damage scores with a legend that also carries score and raw count. */
export function DamageBar({ scores, counts, max }: { scores: ByCategory; counts: ByCategory; max?: number }) {
  const total = CATEGORIES.reduce((a, c) => a + scores[c], 0)
  const scale = Math.max(max ?? total, 1)
  return (
    <div>
      <div className="stack" role="img" aria-label={CATEGORIES.map((c) => `${c} ${num(scores[c])}`).join(', ')}>
        {CATEGORIES.filter((c) => scores[c] > 0).map((c) => (
          <span key={c} className={`fill-${c}`} style={{ width: `${(scores[c] / scale) * 100}%` }}
            title={`${cap(c)}: score ${num(scores[c], 1)}, ${num(counts[c], 1)} problems`} />
        ))}
        {total === 0 && <em>No damage</em>}
      </div>
      <table className="legend">
        <thead><tr><th>Category</th><th className="n">Problems</th><th className="n">Score</th><th>Meaning</th></tr></thead>
        <tbody>
          {CATEGORIES.map((c) => (
            <tr key={c}>
              <td><i className={`key fill-${c}`} aria-hidden />{cap(c)}</td>
              <td className="n">{num(counts[c], Number.isInteger(counts[c]) ? 0 : 1)}</td>
              <td className="n">{num(scores[c], Number.isInteger(scores[c]) ? 0 : 1)}</td>
              <td className="dim">{MEANING[c]}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

export function ProblemCard({ p, open = false }: { p: Problem; open?: boolean }) {
  return (
    <details className={`problem edge-${p.category}`} open={open}>
      <summary>
        <span className="who">{p.customer || 'No customer'}<small>{p.order_id}</small></span>
        <span className="what">{p.what}</span>
        <span className="tag">{cap(p.category)}, severity {p.severity}</span>
      </summary>
      <p>{p.why}</p>
      <table className="evidence">
        <caption>What happened, oldest first</caption>
        <thead><tr><th>Time</th><th>Event</th><th>Record</th><th>In the backup?</th></tr></thead>
        <tbody>
          {p.evidence.map((e) => (
            <tr key={e.seq}>
              <td>{e.time}</td><td>{cap(e.event)}</td><td><code>{e.key}</code></td>
              <td>{e.in_backup === null ? <span className="dim">Payment company, not wiped</span>
                : <Status ok={e.in_backup}>{e.in_backup ? 'Yes' : 'No'}</Status>}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </details>
  )
}

export function Problems({ outcome, firstOpen = false }: { outcome: Outcome; firstOpen?: boolean }) {
  const [all, setAll] = useState(false)
  const [filter, setFilter] = useState<Category | 'any'>('any')
  const list = outcome.problems.filter((p) => filter === 'any' || p.category === filter)
  const shown = all ? list : list.slice(0, 8)
  if (!outcome.problems.length)
    return <Empty title="No rule is broken">{outcome.lost_records > 0
      ? `${outcome.lost_records} records written after the backups are missing, but the remaining data agrees.`
      : 'All records agree and nothing is missing.'}</Empty>
  return (
    <section>
      <div className="row between">
        <h2>{outcome.problems.length} broken rules, {outcome.customers.length} customers affected</h2>
        <label>Show
          <select value={filter} onChange={(e) => { setFilter(e.target.value as Category | 'any'); setAll(false) }}>
            <option value="any">all categories</option>
            {CATEGORIES.map((c) => <option key={c} value={c}>{c}</option>)}
          </select>
        </label>
      </div>
      {shown.map((p, i) => <ProblemCard key={p.rule + p.order_id + p.what} p={p} open={firstOpen && i === 0} />)}
      {!list.length && <Empty title={`No ${filter} problem in this run`} />}
      {list.length > shown.length && <button onClick={() => setAll(true)}>Show all {list.length}</button>}
      {outcome.lost.length > 0 && <p className="dim">In addition, {outcome.lost.length} records are simply gone because they were written after a backup.</p>}
    </section>
  )
}

export function SlaBox({ sla }: { sla: Sla }) {
  return (
    <div className="sla">
      <div><span>Data loss (RPO)</span><b>{num(sla.rpo.measured_s / 60, 1)} min</b>
        <Status ok={sla.rpo.pass}>{sla.rpo.pass ? 'Within' : 'Over'} the {num(sla.rpo.target_s / 60)} min target</Status></div>
      <div><span>Recovery time (RTO)</span><b>{sla.rto.measured_s === null ? 'Not measured' : `${num(sla.rto.measured_s, 1)} s`}</b>
        <Status ok={sla.rto.pass}>{sla.rto.pass === null ? 'Only a real recovery can be timed' : `${sla.rto.pass ? 'Within' : 'Over'} the ${num(sla.rto.target_s)} s target`}</Status></div>
    </div>
  )
}

export const planTimes = (p: { orders: number; files: number; sensors: number }) =>
  (['orders', 'files', 'sensors'] as const).map((s) => [s, p[s]] as const).sort((a, b) => a[1] - b[1])
    .map(([s, t]) => `${cap(s)} ${clock(t)}`).join(', ')
