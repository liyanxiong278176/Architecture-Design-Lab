type Point = { x: number; y: number }
type Plan = { nodes: string[]; edges: string[]; positions: Record<string, Point> }
export const width = 154,
  height = 116
const distance = (a: Point, b: Point) => Math.hypot(a.x - b.x, a.y - b.y)

// Clip the segment against the interior of a padded node rectangle.
function intersects(a: Point, b: Point, box: Point) {
  let from = 0,
    to = 1
  for (const axis of ['x', 'y'] as const) {
    const low = box[axis] - 11,
      high = box[axis] + (axis === 'x' ? width : height) + 11
    const delta = b[axis] - a[axis]
    if (!delta) {
      if (a[axis] <= low || a[axis] >= high) return false
      continue
    }
    const first = (low - a[axis]) / delta,
      last = (high - a[axis]) / delta
    from = Math.max(from, Math.min(first, last))
    to = Math.min(to, Math.max(first, last))
    if (from >= to) return false
  }
  return true
}

// Round the corners without cutting into the clearance around a node.
function line(points: Point[]) {
  let d = 'M' + points[0].x + ',' + points[0].y
  for (let i = 1; i < points.length - 1; i++) {
    const p = points[i]
    function toward(other: Point) {
      const ratio = Math.min(0.4, 10 / distance(p, other))
      return p.x + (other.x - p.x) * ratio + ',' + (p.y + (other.y - p.y) * ratio)
    }
    d += ' L' + toward(points[i - 1]) + ' Q' + p.x + ',' + p.y + ' ' + toward(points[i + 1])
  }
  const last = points[points.length - 1]
  return d + ' L' + last.x + ',' + last.y
}

// Find a short detour via visible corners only when a direct line is blocked.
function route(start: Point, end: Point, boxes: Point[]) {
  const clear = (a: Point, b: Point) => !boxes.some((box) => intersects(a, b, box))
  if (clear(start, end)) return [start, end]
  const points = [
    start,
    end,
    ...boxes.flatMap(({ x, y }) =>
      [x - 15, x + width + 15].flatMap((x) => [y - 15, y + height + 15].map((y) => ({ x, y }))),
    ),
  ]
  const costs = points.map(() => Infinity),
    prev: number[] = []
  const visited = new Set<number>()
  costs[0] = 0
  while (visited.size < points.length) {
    let i = -1
    costs.forEach((cost, j) => {
      if (!visited.has(j) && cost < (i < 0 ? Infinity : costs[i])) i = j
    })
    if (i < 0) return [start, end] // overlapping nodes during drag
    if (i === 1) break
    visited.add(i)
    points.forEach((p, j) => {
      const next = costs[i] + distance(points[i], p) + 10
      if (!visited.has(j) && next < costs[j] && clear(points[i], p)) {
        costs[j] = next
        prev[j] = i
      }
    })
  }
  const result = [end]
  for (let i = 1; i !== 0; i = prev[i]) result.unshift(points[prev[i]])
  return result
}

// Distances from each application's centre line, positive toward the outside.
// Keep the lane order in sync with the shared columns in topology.SLOTS.
const lanes: Record<string, { offset: number; left: boolean; above: boolean; gap: number }> = {
  store: { offset: -32, left: true, above: false, gap: 27 },
  menu: { offset: 2, left: true, above: true, gap: 18 },
  replica: { offset: -42, left: false, above: true, gap: 27 },
  shard: { offset: -14, left: false, above: false, gap: 32 },
  db: { offset: 14, left: false, above: true, gap: 32 },
  queue: { offset: 42, left: false, above: false, gap: 27 },
}

// The two application rows use the same order, from inside to outside.
// Each shared destination gets one arrow from above/below and one from
// the side. Keeping these lanes separate avoids merging independent calls.
function applicationPath(a: string, b: string, pos: Plan['positions']): Point[] | undefined {
  const center = (id: string) => ({ x: pos[id].x + width / 2, y: pos[id].y + height / 2 })
  const source = center(a),
    target = center(b)
  const input = (a === 'lb' || a === 'load') && (b === 'api' || b === 'api2')
  if (!input && a !== 'api' && a !== 'api2') return
  const app = input ? target : source
  const upper = (input ? b : a) === 'api'
  const sign = upper ? -1 : 1
  const half = width / 2,
    rise = height / 2
  if (input) {
    const y = app.y + sign * 36
    if (source.x + half + 24 > app.x || (y - source.y) * sign < rise + 20) return
    return [
      { x: source.x, y: source.y + sign * rise },
      { x: source.x, y },
      { x: app.x - half, y },
    ]
  }

  if (b === 'replica2' && target.x > app.x + width && (app.y - target.y) * sign > rise) {
    const y = app.y + sign * (rise + 32)
    return [{ x: app.x, y: app.y + sign * rise }, { x: app.x, y },
      { x: target.x, y }, { x: target.x, y: target.y + sign * rise }]
  }

  // A near destination turns in vertically. The other service uses a
  // parallel corridor beside that destination, clear of the nearer row.
  const lane = lanes[b]
  if (!lane) return
  const dir = lane.left ? -1 : 1
  if ((target.x - app.x) * dir < width + 44) return
  const y = app.y + sign * lane.offset
  if ((y - target.y) * sign < rise + 20) return
  const start = { x: app.x + dir * half, y }
  if (upper === lane.above) {
    return [start, { x: target.x, y }, { x: target.x, y: target.y + sign * rise }]
  }
  const outside = lane.above ? -1 : 1
  const x = target.x + outside * (half + lane.gap)
  if ((x - start.x) * dir < 16) return
  return [start, { x, y }, { x, y: target.y }, { x: target.x + outside * half, y: target.y }]
}

export function paths(plan: Plan) {
  const pos = plan.positions
  const groups = new Map<string, { point: Point; angle: number }[]>()
  function port(a: string, b: string) {
    const dx = pos[b].x - pos[a].x,
      dy = pos[b].y - pos[a].y
    const side = Math.abs(dx) >= Math.abs(dy) ? (dx >= 0 ? 'r' : 'l') : dy > 0 ? 'b' : 't'
    const vertical = side === 'l' || side === 'r'
    const key = a + ':' + side
    const point = { x: pos[a].x + (side === 'r' ? width : 0), y: pos[a].y + (side === 'b' ? height : 0) }
    const list = groups.get(key) || []
    list.push({ point, angle: vertical ? Math.atan2(dy, Math.abs(dx)) : Math.atan2(dx, Math.abs(dy)) })
    groups.set(key, list)
    return point
  }
  const lines = plan.edges.map((id) => {
    const [a, b] = id.split('-')
    return { id, a, b, start: port(a, b), end: port(b, a) }
  })
  for (const [key, list] of groups) {
    const vertical = /[lr]$/.test(key)
    const size = vertical ? height : width
    list
      .sort((a, b) => a.angle - b.angle)
      .forEach(({ point }, i) => {
        point[vertical ? 'y' : 'x'] +=
          size / 2 + (i - (list.length - 1) / 2) * Math.min(30, (size - 14) / list.length)
      })
  }
  const labels: Point[] = []
  return Object.fromEntries(
    lines.map(({ id, a, b, start, end }) => {
      const obstacles = plan.nodes.filter((n) => n !== a && n !== b).map((n) => pos[n])
      const lane = applicationPath(a, b, pos)
      // A manually moved or newly added instance can block a standard lane.
      const blocked = lane?.some(
        (point, i) => i > 0 && obstacles.some((box) => intersects(lane[i - 1], point, box)),
      )
      const points = lane && !blocked ? lane : route(start, end, obstacles)
      const segments = points.slice(1).map((p, i) => ({ p, q: points[i], len: distance(p, points[i]) }))
      // In a bank of parallel vertical lines a wide rate label can look
      // attached to the wrong edge. Prefer the horizontal run when it fits.
      const horizontal = (s: (typeof segments)[number]) => Number(s.p.y === s.q.y && s.len >= 100)
      segments.sort((a, b) => horizontal(b) - horizontal(a) || b.len - a.len)
      const candidates = segments.flatMap(({ p, q }) =>
        [0.5, 0.32, 0.68, 0.2, 0.8].map((t) => ({ x: q.x + t * (p.x - q.x), y: q.y + t * (p.y - q.y) })),
      )
      let label = candidates.find(
        (c) =>
          !labels.some((l) => Math.abs(c.x - l.x) < 72 && Math.abs(c.y - l.y) < 25) &&
          !plan.nodes.some(
            (n) =>
              Math.abs(c.x - pos[n].x - width / 2) < width / 2 + 34 &&
              Math.abs(c.y - pos[n].y - height / 2) < height / 2 + 12,
          ),
      )
      // In the short entrance and distribution gaps, keep the arrow itself visible.
      const compact = !label && points.length === 2 && Math.abs(end.x - start.x) >= 46
      if (compact) {
        const mid = candidates[0]
        const y = mid.y + (end.y > start.y ? 21 : -21)
        if (
          !labels.some((l) => Math.abs(l.x - mid.x) < 60 && Math.abs(l.y - y) < 25) &&
          !plan.nodes.some(
            (n) =>
              Math.abs(mid.x - pos[n].x - width / 2) < width / 2 + 22 &&
              Math.abs(y - pos[n].y - height / 2) < height / 2 + 12,
          )
        )
          label = { x: mid.x, y }
      }
      if (label) labels.push(label)
      return [id, { d: line(points), start: points[0], label, compact }]
    }),
  )
}

// Follow upstream and downstream independently so siblings do not light up.
export function trace(ids: string[], focus: string) {
  const marked = new Set<string>()
  if (!focus) return marked
  marked.add(focus)
  for (const direction of [0, 1]) {
    const queue = [focus.split('-')[direction ? 0 : 1] || focus]
    const seen = new Set(queue)
    for (const node of queue) {
      marked.add(node)
      for (const edge of ids) {
        const pair = edge.split('-')
        if (pair[direction] !== node) continue
        marked.add(edge)
        const next = pair[1 - direction]
        if (!seen.has(next)) {
          queue.push(next)
          seen.add(next)
        }
      }
    }
  }
  return marked
}
