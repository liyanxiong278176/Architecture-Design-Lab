export type Graph = { nodes: string[]; edges: string[]; parents?: Record<string, string> }
export const kind = (id: string) => (id === 'shard' ? 'db' : id.replace(/\d+$/, ''))
const number = (id: string) => (id === 'shard' ? 2 : Number(id.match(/\d+$/)?.[0] || 1))
export const colors = ['#62d9bc', '#80bdff', '#bd99ff', '#ef9bcf', '#ffb567']
export function partitions(p: Graph) {
  const ids = (k: string) => p.nodes.filter((n) => kind(n) === k).sort((a, b) => number(a) - number(b))
  const writers = ids('db'),
    readers = ids('replica')
  const rows = writers.map((id, i) => ({
    id,
    readers: readers.filter((r) => (p.parents?.[r] || writers[0]) === id),
    color: colors[i % colors.length],
  }))
  const orphans = readers.filter((r) => !writers.includes(p.parents?.[r] || writers[0]))
  return { rows, orphans }
}

export function overview(plan: Graph, focus = false) {
  const allowed = new Set(['api', 'db', 'replica'])
  const p = focus
    ? {
        ...plan,
        nodes: plan.nodes.filter((n) => allowed.has(kind(n))),
        edges: plan.edges.filter((e) => e.split('-').every((n) => allowed.has(kind(n)))),
      }
    : plan
  const { rows, orphans } = partitions(p)
  const ids = (...types: string[]) => types.flatMap((t) => p.nodes.filter((n) => kind(n) === t))
  const apps = ids('api'),
    top = ids('menu', 'store', 'redis'),
    queues = ids('queue'),
    workers = ids('worker')
  const nodes: Record<string, { x: number; y: number; w: number; h: number; color: string }> = {}
  const frames: { x: number; y: number; w: number; h: number; color: string; title: string }[] = []
  const labels: { x: number; y: number; text: string; color: string }[] = []
  const lines: { d: string; color: string; edges: string[]; copy: boolean }[] = []
  const blue = '#7dbaff',
    purple = '#bd9cff',
    light = '#c6d9ef',
    orange = '#ffab73',
    gold = '#ffd06c'
  const place = (id: string, x: number, y: number, w: number, h: number, color: string) =>
    (nodes[id] = { x, y, w, h, color })
  const link = (d: string, color: string, edges: string[], copy = false) =>
    lines.push({ d, color, edges, copy })
  const apiH = apps.length * 105 + 68
  const dbH = rows.length * 178 + 46
  const middle = Math.max(290, apiH, dbH, ids('load').length * 166, ids('lb').length * 166)
  const y0 = top.length ? 176 : 12,
    cy = y0 + middle / 2
  const ax = ids('lb').length ? 426 : ids('load').length ? 250 : 10,
    aw = 248
  const dx = ax + aw + 190,
    dw = 225 + Math.max(0, ...rows.map((r) => r.readers.length)) * 158
  const dbY = cy - dbH / 2,
    appY = cy - apiH / 2
  const bottom = y0 + middle + 60
  const totalWidth = Math.max(dx + dw + 56, top.length * 238 + 20, ax + 500)
  for (const [col, k] of ['load', 'lb'].entries()) {
    const list = ids(k)
    list.forEach((id, i) =>
      place(id, 10 + col * 202, cy + (i - (list.length - 1) / 2) * 166 - 70, 148, 140, col ? purple : blue),
    )
  }
  if (apps.length)
    frames.push({
      x: ax,
      y: appY,
      w: aw,
      h: apiH,
      color: light,
      title: apps.length > 1 ? '投票服务集群' : '投票服务',
    })
  apps.forEach((id, i) => place(id, ax + 12, appY + 41 + 105 * i, aw - 24, 91, light))
  top.forEach((id, i) =>
    place(
      id,
      Math.min(Math.max(10, ax + aw / 2 - top.length * 119), totalWidth - top.length * 238) + 238 * i,
      8,
      222,
      100,
      kind(id) === 'redis' ? gold : light,
    ),
  )
  if (rows.length)
    frames.push({
      x: dx,
      y: dbY,
      w: dw,
      h: dbH,
      color: light,
      title: rows.length > 1 ? '数据库分片集群' : '数据库',
    })
  rows.forEach(({ id, readers, color }, i) => {
    const y = dbY + 46 + i * 178
    frames.push({ x: dx + 10, y, w: dw - 20, h: 148, color, title: '' })
    const start = dx + 78
    if (rows.length > 1) labels.push({ x: dx + 48, y: y + 58, text: '分片 ' + (i + 1), color })
    if (!readers.length && dw > 225) labels.push({ x: start + 219, y: y + 85, text: '无读副本', color })
    place(id, start, y + 26, 124, 114, color)
    readers.forEach((r, j) => {
      const x = start + 162 + j * 158
      place(r, x, y + 34, 115, 98, color)
      const bus = y + 141
      const d =
        j === 0
          ? `M${start + 124} ${y + 85}H${x}`
          : `M${start + 124} ${y + 85}h12V${bus}H${x + 57}V${y + 132}`
      link(d, color, [], true)
    })
  })
  const extras = [queues, workers, orphans]
  extras.forEach((list, col) =>
    list.forEach((id, i) =>
      place(id, ax + col * 266, bottom + i * 122, 212, 94, col === 2 ? light : orange),
    ),
  )
  const edges = new Set(p.edges)
  // Only collapse calls when every application can reach this destination.
  const calls = (target: string) => apps.map((a) => a + '-' + target).filter((e) => edges.has(e))
  for (const id of p.edges) {
    const [a, b] = id.split('-'),
      s = nodes[a],
      t = nodes[b]
    if (!s || !t) continue
    const x = s.x + s.w,
      y = s.y + s.h / 2,
      ty = t.y + t.h / 2
    if (kind(a) === 'api') continue
    if (kind(a) === 'worker') {
      const right = totalWidth - 18
      const entry = t.x + t.w / 2
      link(`M${x} ${y}H${right}V${t.y + t.h + 20}H${entry}V${t.y + t.h}`, t.color, [id])
    } else {
      const m = (x + t.x) / 2
      link(`M${x} ${y}C${m} ${y} ${m} ${ty} ${t.x} ${ty}`, s.color, [id])
    }
  }

  // Sources with asymmetric dependencies leave from their own card.
  for (const target of p.nodes) {
    const matches = calls(target),
      t = nodes[target]
    if (!matches.length) continue
    const common = matches.length === apps.length
    for (const group of common ? [matches] : matches.map((edge) => [edge])) {
      const s = nodes[group[0].split('-')[0]]
      const x = common ? ax + aw : s.x + s.w
      const y = common ? cy : s.y + s.h / 2
      const tx = t.x + t.w / 2
      let d: string
      if (top.includes(target) || queues.includes(target) || orphans.includes(target)) {
        const up = top.includes(target)
        const port = up ? (top.indexOf(target) + 1) / (top.length + 1) : 0.5
        const sx = common ? ax + aw * port : ax + aw + 10
        const sy = up ? appY : appY + apiH
        const end = up ? t.y + t.h : t.y
        const bend = (sy + end) / 2
        const start = common ? `M${sx} ${sy}` : `M${x} ${y}H${sx}V${sy}`
        d = `${start}C${sx} ${bend} ${tx} ${bend} ${tx} ${end}`
      } else {
        const row = rows.find((r) => r.id === target || r.readers.includes(target))!
        const master = nodes[row.id],
          ry = master.y + 57
        const start = common ? dx - 88 : x
        d = `M${x} ${y}H${start}C${start + 50} ${y} ${dx - 38} ${ry} ${dx + 12} ${ry}`
        // Reads branch before the writer. Replication is never counted as an application call.
        if (target !== row.id) {
          d += `H${dx + 19}V${master.y - 12}H${tx}V${t.y}`
        } else d += `H${master.x}`
      }
      link(d, t.color, group)
    }
  }
  if (workers.length === 1 && queues.length === 1 && edges.has(queues[0] + '-' + workers[0])) {
    labels.push({ x: ax + 239, y: bottom + 33, text: '消费', color: orange })
  }
  if (workers.length === 1 && rows.length && edges.has(workers[0] + '-' + rows[0].id))
    labels.push({ x: (ax + 478 + totalWidth - 18) / 2, y: bottom + 31, text: '写入收件箱', color: light })
  if (rows.some((row) => calls(row.id).length))
    labels.push({ x: dx - 132, y: cy - 15, text: rows.length > 1 ? '按组路由' : '访问数据', color: light })
  return {
    nodes,
    frames,
    labels,
    lines,
    rows,
    orphans,
    width:
      Math.max(
        ...Object.values(nodes).map((n) => n.x + n.w),
        ...frames.map((f) => f.x + f.w),
        workers.length ? totalWidth : 0,
        1,
      ) + 10,
    height:
      Math.max(...Object.values(nodes).map((n) => n.y + n.h), ...frames.map((f) => f.y + f.h), 1) + 10,
  }
}
