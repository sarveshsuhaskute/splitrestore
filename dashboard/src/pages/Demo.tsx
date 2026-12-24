import { useState } from 'react'
import { api, num, useApi, wall, type Health, type Outcome, type Protection, type Sla } from '../api'
import type { Shared } from '../App'
import { DamageBar, Empty, ErrorBox, Loading, Problems, Protections, SlaBox, Status, cap } from '../ui'

interface State {
  stage: string; busy: string | null; error: string | null; messages: { at: number; text: string }[]
  sent?: number; requests?: number; traffic_running?: boolean; request_errors?: number; clock?: string | null
  result: (Outcome & { sla: Sla; control_run_problems: number; comparison: { same_findings_as_start: boolean; same_findings_as_end: boolean; backups: Record<string, { seconds: number; writes_meanwhile: number }> } }) | null
}
const STEPS = [['start', 'Start traffic', 'traffic'], ['backup', 'Back up', 'backed_up'], ['wipe', 'Wipe', 'wiped'], ['restore', 'Restore', 'restored'], ['reveal', 'Reveal damage', 'revealed']] as const
const STAGES = ['idle', 'traffic', 'backed_up', 'wiped', 'restored', 'revealed']
const WORKING: Record<string, string> = { start: 'Starting', backup: 'Backing up', wipe: 'Wiping', restore: 'Restoring', reveal: 'Checking' }

export function Demo({ go }: Shared) {
  const [dep, setDep] = useState<'public' | 'private'>('private')
  const [repair, setRepair] = useState(false)
  const [protections, setProtections] = useState<Protection[]>([])
  const [failed, setFailed] = useState<string | null>(null)
  const { data: s, error, reload } = useApi<State>(`/demo/${dep}`, undefined, 700)
  const { data: all, error: blind } = useApi<Record<string, Record<string, Health>>>('/overview', undefined, 3000)
  const at = s ? STAGES.indexOf(s.stage) : -1
  const step = async (name: string) => {
    setFailed(null)
    try { await api(`/demo/${dep}/${name}`, { repair, protections }) } catch (e) { setFailed((e as Error).message) }
    reload()
  }
  const health = blind ? undefined : all?.[dep] // never show an old green light
  const up = health && Object.values(health).every((h) => h.ok)
  return (
    <>
      <h1>Disaster demo</h1>
      <p className="lead">Real traffic, real backups, a real wipe and a real restore. The three stores are backed up one virtual minute apart while customers keep ordering.</p>
      <div className="row toolbar">
        <label>Deployment<select value={dep} disabled={!!s?.busy} onChange={(e) => setDep(e.target.value as 'public')}><option value="private">private (self-hosted)</option><option value="public">public (AWS emulator)</option></select></label>
        <label><input type="checkbox" checked={repair} onChange={(e) => setRepair(e.target.checked)} disabled={at >= 4 && at < 5} />Run the repair step after the restore</label>
        <Protections value={protections} onChange={setProtections} disabled={at > 0 && at < 5} />
        {s && s.stage !== 'idle' && <button onClick={() => step('start')} disabled={!!s.busy}>Start over</button>}
      </div>
      {(error || failed || s?.error) && <ErrorBox message={(error || failed || s?.error)!} retry={s?.error ? () => step('start') : reload} />}
      {!s && !error && <Loading what="the demo" />}
      {s && <>
        <div className="steps">
          {STEPS.map(([id, label, stage], i) => {
            const done = at >= STAGES.indexOf(stage)
            const next = at === i || (s.stage === 'failed' && i === 0)
            return <button key={id} className={done ? 'done' : next ? 'primary' : ''} disabled={!!s.busy || !next} onClick={() => step(id)}>
              {s.busy === id ? <><span className="spinner" aria-hidden />{WORKING[id]}</> : `${done ? '✓ ' : ''}${label}`}</button>
          })}
        </div>
        <div className="two">
          <section className="panel">
            <h2>What is happening</h2>
            {s.requests !== undefined && <p>{num(s.sent!)} of {num(s.requests)} requests served{s.clock && `, app clock ${s.clock}`}{s.request_errors ? `, ${s.request_errors} failed` : ''}</p>}
            {s.stage === 'traffic' && !s.busy && s.sent! < 150 && <p className="dim">Let about 150 requests pass before the backup, so that there is something to lose.</p>}
            {s.stage === 'backed_up' && !s.busy && <p className="dim">Traffic continues after the backup. Wait a few seconds, then wipe.</p>}
            {s.messages.length ? <ul className="log">{[...s.messages].reverse().map((m, i) => <li key={s.messages.length - i}><time>{wall(m.at)}</time>{m.text}</li>)}</ul>
              : <Empty title="Nothing has happened yet">Press "Start traffic".</Empty>}
          </section>
          <section className="panel">
            <div className="row between"><h2>Service status</h2>{health && <Status ok={!!up}>{up ? 'All services green' : 'Services down'}</Status>}</div>
            {health ? <table className="stores"><tbody>{Object.entries(health).map(([n, h]) => <tr key={n}><td>{cap(n)}</td><td><Status ok={h.ok}>{h.ok ? 'Up' : 'Down'}</Status></td><td className="dim">{h.ok ? h.detail : 'Store is gone'}</td></tr>)}</tbody></table>
              : blind ? <Empty title="Status unknown">The control service does not answer.</Empty> : <Loading what="service status" />}
            {s.stage === 'restored' && up && <p><b>Every service reports success.</b> Is the data correct? Press "Reveal damage".</p>}
          </section>
        </div>
        {s.result && <>
          <section className="panel">
            <div className="row between"><h2>Damage behind the green lights</h2><button onClick={() => go('incident')}>Open the incident report</button></div>
            <p><span className="total">{num(s.result.total)}</span> <span className="dim">severity-weighted damage from {num(s.result.count)} problems. The same check without a disaster finds {s.result.control_run_problems}.</span></p>
            <DamageBar scores={s.result.scores} counts={s.result.counts} />
            <SlaBox sla={s.result.sla} />
          </section>
          <Problems outcome={s.result} firstOpen />
        </>}
      </>}
    </>
  )
}
