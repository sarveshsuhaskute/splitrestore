import { useCallback, useEffect, useRef, useState } from 'react'

export type Category = 'torn' | 'external' | 'unfinished' | 'lost'
export type Store = 'orders' | 'files' | 'sensors'
export type ByCategory = Record<Category, number>
export interface Plan { orders: number; files: number; sensors: number; queue: number | null; pause_ms: number; repair: boolean }
export interface Evidence { seq: number; time: string; store: string; key: string; event: string; in_backup: boolean | null }
export interface Problem {
  category: Category; rule: string; title: string; severity: number; customer: string; order_id: string
  what: string; why: string; gap_seconds: number | null; evidence: Evidence[]
}
export interface Sla {
  rpo: { target_s: number; measured_s: number; store: string; pass: boolean }
  rto: { target_s: number; measured_s: number | null; pass: boolean | null }
}
export interface Outcome {
  counts: ByCategory; scores: ByCategory; total: number; count: number; broken_rules: number; lost_records: number
  problems: Problem[]; lost: Problem[]; customers: string[]; repairs: string[]; times: Record<string, string>
  by_rule: Record<string, { count: number; severity: number }>
}
export interface Spread { median: number; q1: number; q3: number; mean: number; min: number; max: number; n: number }
export interface Health { ok: boolean; detail: string; technology: string }
export type Protection = 'idempotency' | 'outbox'
export type Run = { seed: number; profile: string; protections?: Protection[] }

export async function api<T>(path: string, body?: unknown): Promise<T> {
  let r: Response
  try {
    r = await fetch('/api' + path, body === undefined ? undefined : {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
    })
  } catch {
    throw new Error('The control service does not answer. Is it running? Try: make demo')
  }
  if (!r.ok) {
    const detail = await r.json().then((d) => d.detail, () => null)
    throw new Error(typeof detail === 'string' ? detail : `The request failed (${r.status})`)
  }
  return r.json()
}

/** Loads data and keeps the last good value while a newer one is on its way. */
export function useApi<T>(path: string | null, body?: unknown, pollMs?: number) {
  const [data, setData] = useState<T | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(path !== null)
  const turn = useRef(0)
  const key = JSON.stringify([path, body])
  const load = useCallback(async () => {
    if (path === null) return
    const mine = ++turn.current
    setLoading(true)
    try {
      const d = await api<T>(path, body)
      if (mine === turn.current) { setData(d); setError(null) }
    } catch (e) {
      if (mine === turn.current) { setError((e as Error).message) }
    } finally {
      if (mine === turn.current) setLoading(false)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key])
  useEffect(() => {
    load()
    if (!pollMs) return
    const t = setInterval(load, pollMs)
    return () => clearInterval(t)
  }, [load, pollMs])
  return { data, error, loading, reload: load }
}

export const clock = (ms: number, seconds = true) => {
  const s = Math.floor(ms / 1000) + 36000
  const p = (n: number) => String(n).padStart(2, '0')
  return `${p(Math.floor(s / 3600))}:${p(Math.floor(s / 60) % 60)}${seconds ? ':' + p(s % 60) : ''}`
}
export const num = (n: number, digits = 0) => n.toLocaleString('en-US', { maximumFractionDigits: digits, minimumFractionDigits: digits })
/** Seconds since 1970 as local wall-clock time. */
export const wall = (s: number) => new Date(s * 1000).toLocaleTimeString('en-GB')
