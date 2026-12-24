import { useApi, wall, type Health } from '../api'
import { ErrorBox, Loading, Status, cap } from '../ui'

type Data = Record<'public' | 'private', Record<string, Health>> & { checked_at: number }

function Architecture() {
  const box = (x: number, y: number, w: number, t: string, s: string, c = '') => (
    <g key={t}><rect x={x} y={y} width={w} height={54} rx={6} className={c} /><text x={x + 12} y={y + 23}>{t}</text><text x={x + 12} y={y + 42} className="s">{s}</text></g>)
  return (
    <svg className="arch" viewBox="0 0 980 296" role="img" aria-label="Customers and sensors call the app. The app writes to orders, files, sensors and queue. The payment company and the backups are outside the disaster zone.">
      <defs><marker id="a" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto"><path d="M0 0 8 4 0 8" /></marker></defs>
      <rect x={190} y={8} width={520} height={284} rx={8} className="zone" /><text x={204} y={284} className="s">Destroyed by the disaster</text>
      {box(8, 60, 150, 'Customers', 'upload, pay')}{box(8, 170, 150, 'Box sensors', 'temperatures')}
      {box(210, 60, 170, 'App API', 'Lambda / container')}{box(210, 190, 170, 'Order worker', 'Lambda / containers')}
      {box(500, 20, 196, 'Orders', 'DynamoDB / PostgreSQL')}{box(500, 86, 196, 'Files', 'S3 / SeaweedFS')}
      {box(500, 152, 196, 'Sensors', 'DynamoDB / PostgreSQL')}{box(500, 218, 196, 'Queue', 'SQS / RabbitMQ, no backup')}
      {box(760, 30, 210, 'Payment company', 'external, never wiped', 'out')}{box(760, 112, 210, 'Backups', 'one time per store')}
      {box(760, 194, 210, 'SplitRestore', 'records, restores, checks', 'obs')}
      {['M158 87H206', 'M158 197C185 197 180 100 206 96', 'M380 80C440 80 440 47 496 47', 'M380 87C440 87 440 113 496 113', 'M380 94C440 94 440 179 496 179', 'M380 100C430 100 430 236 496 238',
        'M496 252C440 252 430 226 384 222', 'M696 113C730 113 720 138 756 138', 'M295 60V34C295 14 470 12 500 12H730C745 12 745 50 756 54'].map((d) => <path key={d} d={d} markerEnd="url(#a)" />)}
    </svg>
  )
}

function Stores({ name, stores }: { name: string; stores: Record<string, Health> }) {
  const down = Object.values(stores).filter((s) => !s.ok).length
  return (
    <section className="panel">
      <div className="row between"><h2>{cap(name)} style</h2><Status ok={!down}>{down ? `${down} ${down === 1 ? 'store' : 'stores'} down` : 'All stores up'}</Status></div>
      <table className="stores"><thead><tr><th>Store</th><th>Technology</th><th>Status</th><th>Content</th></tr></thead>
        <tbody>{Object.entries(stores).map(([s, h]) => (
          <tr key={s}><td>{cap(s)}</td><td>{h.technology}</td><td><Status ok={h.ok}>{h.ok ? 'Up' : 'Down'}</Status></td><td className="dim">{h.detail}</td></tr>))}</tbody></table>
    </section>
  )
}

export function Overview() {
  const { data, error, loading, reload } = useApi<Data>('/overview', undefined, 5000)
  return (
    <>
      <h1>Is the app still correct after a restore?</h1>
      <p className="lead">MedRoute delivers medicine. It keeps its data in four stores, and each store is backed up at a slightly different time. After a disaster every service can report success while the data contradicts itself.</p>
      <section className="panel scroll"><Architecture /></section>
      {error && <ErrorBox message={error} retry={reload} />}
      {!data && loading && <Loading what="the status of both deployments" />}
      {error && data && <p>The status of the stores is unknown. It was last seen at {wall(data.checked_at)}.</p>}
      {data && !error && <><div className="two"><Stores name="public" stores={data.public} /><Stores name="private" stores={data.private} /></div>
        <p className="dim">Checked at {wall(data.checked_at)}. "Up" only means that a store answers. It says nothing about whether its data is correct.</p></>}
    </>
  )
}
