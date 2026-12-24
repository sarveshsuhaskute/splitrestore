import { useState } from 'react'
import { useApi, type ByCategory, type Category, type Sla } from '../api'
import type { Shared } from '../App'
import { DamageBar, Empty, ErrorBox, Loading, SlaBox, Status, cap } from '../ui'

interface Report {
  title: string; result: 'PASS' | 'FAIL'; summary: string; counts: ByCategory; scores: ByCategory; sla: Sla; note: string
  timeline: { time: string; text: string }[]; causes: { text: string; problems: number }[]; actions: string[]; repairs: string[]
  affected: { customer: string; order_id: string; problems: { category: Category; severity: number; what: string; why: string }[] }[]
}

export function Incident({ run, plan, go }: Shared) {
  const [source, setSource] = useState<'timeline' | 'private' | 'public'>(plan ? 'timeline' : 'private')
  const body = source === 'timeline' ? { ...run, plan } : undefined
  const path = source === 'timeline' ? (plan ? '/incident' : null) : `/incident/demo/${source}`
  const { data: r, error, loading, reload } = useApi<Report>(path, body)
  const [failed, setFailed] = useState<string | null>(null)
  const save = async () => {
    setFailed(null)
    try {
      const res = await fetch(`/api${path}?format=md`, body ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : undefined)
      if (!res.ok) throw new Error(`Export failed (${res.status})`)
      const a = document.createElement('a')
      a.href = URL.createObjectURL(await res.blob())
      a.download = `incident-report-${source}.md`
      a.click()
      URL.revokeObjectURL(a.href)
    } catch (e) { setFailed((e as Error).message) }
  }
  const missing = error?.includes('Finish the disaster demo')
  return (
    <>
      <div className="row toolbar noprint">
        <label>Report for<select value={source} onChange={(e) => setSource(e.target.value as 'timeline')}>
          <option value="private">last demo, private</option><option value="public">last demo, public</option><option value="timeline">plan from the timeline</option></select></label>
        <button onClick={save} disabled={!r || !!error}>Save as Markdown</button><button onClick={() => print()} disabled={!r || !!error}>Print or save as PDF</button>
      </div>
      {failed && <ErrorBox message={failed} />}
      {path === null && <Empty title="No plan chosen"><button onClick={() => go('timeline')}>Choose backup times in the timeline</button></Empty>}
      {missing && <Empty title="No finished demo on this deployment"><button onClick={() => go('demo')}>Go to the disaster demo</button></Empty>}
      {error && !missing && <ErrorBox message={error} retry={reload} />}
      {loading && !r && <Loading what="the report" />}
      {r && !error && path && <article className="panel">
        <h1>Incident report</h1>
        <p className="lead">{r.title}</p>
        <p className="verdict"><Status ok={r.result === 'PASS'}>{r.result}</Status></p>
        <p>{r.summary}</p>
        <SlaBox sla={r.sla} />
        <h2>Timeline</h2><table><tbody>{r.timeline.map((t, i) => <tr key={i}><td style={{ width: '6rem' }}>{t.time}</td><td>{t.text}</td></tr>)}</tbody></table>
        <br /><h2>Impact</h2><DamageBar scores={r.scores} counts={r.counts} />
        <h2>Recommended action</h2><ol>{r.actions.map((a) => <li key={a}>{a}</li>)}</ol>
        <br /><h2>Cause</h2>{r.causes.length ? <ul className="plain">{r.causes.map((c) => <li key={c.text}>{c.text} <span className="dim">({c.problems} problems)</span></li>)}</ul> : <p>No broken rule was found.</p>}
        {r.repairs.length > 0 && <><br /><h2>Repairs made</h2><ul className="plain">{r.repairs.map((x) => <li key={x}>{x}</li>)}</ul></>}
        {r.affected.length > 0 && <><br /><h2>Affected customers ({r.affected.length} orders)</h2>
          <table><tbody>{r.affected.map((a) => <tr key={a.order_id}><td style={{ width: '11rem' }}><b>{a.customer}</b><br /><small>{a.order_id}</small></td>
            <td>{a.problems.map((p, i) => <p key={i}>{p.what} <span className="dim">{cap(p.category)}, severity {p.severity}. {p.why}</span></p>)}</td></tr>)}</tbody></table></>}
        <p className="dim"><br />{r.note}</p>
      </article>}
    </>
  )
}
