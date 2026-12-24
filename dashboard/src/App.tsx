import { useEffect, useState } from 'react'
import type { Plan, Run } from './api'
import { Comparison } from './pages/Comparison'
import { Demo } from './pages/Demo'
import { Fixes } from './pages/Fixes'
import { Incident } from './pages/Incident'
import { Overview } from './pages/Overview'
import { SaferPlan } from './pages/SaferPlan'
import { Timeline } from './pages/Timeline'
import { WorstCase } from './pages/WorstCase'

export interface Shared { run: Run; setRun: (r: Run) => void; plan: Plan | null; setPlan: (p: Plan | null) => void; go: (page: string) => void }

const PAGES = {
  overview: ['Overview', Overview], demo: ['Disaster demo', Demo], timeline: ['Timeline', Timeline], worst: ['Worst case', WorstCase],
  safer: ['Safer plan', SaferPlan], fixes: ['Fixes and scaling', Fixes], compare: ['Public vs private', Comparison], incident: ['Incident report', Incident],
} as const
type Page = keyof typeof PAGES
const current = (): Page => { const h = location.hash.slice(2); return h in PAGES ? h as Page : 'overview' }

export function App() {
  const [page, setPage] = useState<Page>(current)
  const [run, setRunOnly] = useState<Run>({ seed: 7, profile: 'normal' })
  const [plan, setPlan] = useState<Plan | null>(null)
  useEffect(() => {
    const f = () => { setPage(current()); scrollTo(0, 0) }
    addEventListener('hashchange', f)
    return () => removeEventListener('hashchange', f)
  }, [])
  const View = PAGES[page][1]
  const shared: Shared = {
    run, plan, setPlan, setRun: (r) => { setRunOnly(r); setPlan(null) }, go: (p) => { location.hash = '/' + p },
  }
  return (
    <div className="app">
      <nav aria-label="Pages">
        <div className="brand">Split<span>Restore</span></div>
        {(Object.keys(PAGES) as Page[]).map((p) => <a key={p} href={`#/${p}`} aria-current={p === page ? 'page' : undefined}>{PAGES[p][0]}</a>)}
      </nav>
      <main key={page}><View {...shared} /></main>
    </div>
  )
}
