export type Mode = 'mod' | 'hash'
export type Config = { size: number; copies: number; votes: number; groups: number; batch: number }
export type Batch = { src: number; dst: number; count: number; parts: [number, number][]; ms: number }
export type Run = {
  mode: Mode
  groups: [number, number, number, number][]
  batches: Batch[]
  total: number
  moved: number
  ready: number
  planned?: number
  checks: { primary: number; replica: number }[]
  complete: boolean
  ms?: number
}
export type RecordSet = {
  id?: string
  config?: Config
  busy: boolean
  runs: Run[]
  phase: string
  error: string
}
export const names = { mod: '普通取模', hash: '一致性哈希' }
export const fmt = (n: number) => n.toLocaleString('zh-CN')
export const pct = (n: number, total: number) => (total ? ((100 * n) / total).toFixed(1) + '%' : '—')

// Rebuild a frame only from confirmed DB commits, including partial groups.
export function frame(run: Run, index: number) {
  const sent = new Map<number, number>()
  let moved = 0
  for (const batch of run.batches.slice(0, index)) {
    moved += batch.count
    for (const [g, n] of batch.parts) sent.set(g, (sent.get(g) || 0) + n)
  }
  const paths = new Map<string, { src: number; dst: number; count: number; done: number }>()
  const rows = run.groups.map(([g, src, dst, count]) => {
    const key = src + '-' + dst,
      done = sent.get(g) || 0
    const flow = paths.get(key) || { src, dst, count: 0, done: 0 }
    flow.count += count
    flow.done += done
    paths.set(key, flow)
    return { g, src, dst, count, done, key }
  })
  return { rows, moved, flows: [...paths.values()] }
}
