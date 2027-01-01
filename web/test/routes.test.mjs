import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import test from 'node:test'
import { height, paths, width } from '../src/routes.ts'

// Use the actual lesson catalogue so changes to the server's layout are covered.
const topics = JSON.parse(
  execFileSync('python', ['-c', 'import course,json;print(json.dumps(course.catalog()))'], {
    cwd: new URL('../../', import.meta.url),
    encoding: 'utf8',
  }),
)

function onBorder([x, y], node) {
  const dx = Math.abs(x - node.x - width / 2),
    dy = Math.abs(y - node.y - height / 2)
  return dx <= width / 2 && dy <= height / 2 && (dx === width / 2 || dy === height / 2)
}

// For the orthogonal course routes this bounds each straight segment exactly
// and conservatively reserves the whole square containing each rounded bend.
function bounds(d) {
  let start
  const boxes = []
  for (const command of d.split(/ (?=[MLQ])/)) {
    const coords = command
      .slice(1)
      .split(' ')
      .map((pair) => pair.split(',').map(Number))
    if (start) {
      const xs = [start[0], ...coords.map((p) => p[0])]
      const ys = [start[1], ...coords.map((p) => p[1])]
      boxes.push([Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)])
    }
    start = coords.at(-1)
  }
  return { boxes, end: start }
}

const apart = (a, b, gap) =>
  a[0] > b[2] + gap || a[1] > b[3] + gap || b[0] > a[2] + gap || b[1] > a[3] + gap

for (const step of topics.flatMap((t) => t.steps)) {
  for (const version of ['before', 'after']) {
    test(step.id + ' ' + version, () => {
      const plan = step[version]
      const routes = paths(plan)
      const previous = []
      for (const id of plan.edges) {
        const [from, to] = id.split('-')
        const { d, start, label, compact } = routes[id]
        const { boxes, end } = bounds(d)
        assert.ok(onBorder([start.x, start.y], plan.positions[from]), id + ' source')
        assert.ok(onBorder(end, plan.positions[to]), id + ' target')
        for (const node of plan.nodes) {
          if (node === from || node === to) continue
          const { x, y } = plan.positions[node]
          assert.ok(
            boxes.every((b) => apart(b, [x, y, x + width, y + height], 5)),
            id + ' through ' + node,
          )
        }
        assert.ok(label, id + ' missing rate')
        const w = compact ? 22 : 34
        boxes.push([label.x - w, label.y - 11, label.x + w, label.y + 11])
        for (const other of previous) {
          assert.ok(
            boxes.every((a) => other.boxes.every((b) => apart(a, b, 2))),
            id + ' crosses ' + other.id,
          )
        }
        previous.push({ id, boxes })
      }
    })
  }
}

import { overview } from '../src/overview.ts'

test('overview keeps every allowed call exactly once across all 34 lesson views', () => {
  for (const step of topics.flatMap((t) => t.steps)) {
    for (const p of [step.before, step.after]) {
      const map = overview(p)
      assert.deepEqual(Object.keys(map.nodes).sort(), [...p.nodes].sort())
      assert.deepEqual(map.lines.flatMap((l) => l.edges).sort(), [...p.edges].sort())
      assert.equal(map.lines.filter((l) => l.copy).length, map.rows.flatMap((row) => row.readers).length)
      for (const n of Object.values(map.nodes)) {
        assert.ok(n.x >= 0 && n.x + n.w <= map.width && n.y >= 0 && n.y + n.h <= map.height)
      }
    }
  }
})

test('custom shards follow parent settings, even with reordered IDs and unequal calls', () => {
  const nodes = ['api', 'api2', 'shard', 'db', 'db5', 'db4', 'db3', 'replica2', 'replica', 'replica3']
  const edges = ['api-db', 'api2-db', 'api-replica', 'api2-replica3']
  const parents = { replica2: 'db3', replica3: 'db3' }
  for (const focus of [true, false]) {
    const layout = overview({ nodes, edges, parents }, focus)
    assert.equal(layout.rows.length, 5)
    const cards = layout.nodes
    for (const [i, { id, readers }] of layout.rows.entries()) {
      if (i) assert.ok(cards[id].y > cards[layout.rows[i - 1].id].y)
      let last = cards[id]
      for (const r of readers) {
        assert.ok(cards[r].x > last.x + last.w)
        assert.equal(cards[r].y + cards[r].h / 2, cards[id].y + cards[id].h / 2)
        last = cards[r]
      }
    }
    assert.deepEqual(layout.rows[2].readers, ['replica2', 'replica3'])
    assert.deepEqual(layout.rows[0].readers, ['replica'])
    assert.deepEqual(layout.lines.flatMap((l) => l.edges).sort(), [...edges].sort())
    assert.deepEqual(layout.lines.find((l) => l.edges.includes('api-replica')).edges, ['api-replica'])
  }
  assert.deepEqual(overview({ nodes, edges, parents: { ...parents, replica: 'shard' } }).rows[1].readers, [
    'replica',
  ])
  assert.deepEqual(overview({ nodes: ['replica'], edges: [] }).orphans, ['replica'])
})
import { experiment, successor, mix } from '../src/sharding.ts'

test('guided expansion matches Java routing and wraps clockwise', () => {
  assert.equal(mix(1), 246745853)
  const run = experiment(100, 2, 3, 128)
  assert.equal(run.modulo, 67)
  assert.equal(run.moved, 36)
  assert.equal(run.rows.filter(r => r.old.shard === 1).length, 52)
  assert.equal(successor(run.before, 2147483647), run.before[0])
  assert.equal(successor(run.before, run.before[3].hash), run.before[3])
})

test('adding one shard only moves ring keys to that shard', () => {
  for (const n of [2, 3, 4, 9, 99]) {
    for (const copies of [1, 8, 32, 128]) {
      const run = experiment(1000, n, n + 1, copies)
      assert.ok(run.rows.every(r => r.old.shard === r.next.shard || r.next.shard === n + 1))
    }
  }
})

import { frame } from '../src/migration.ts'

test('migration frames only credit committed rows across partial group boundaries', () => {
  const run = {
    groups: [[1,1,2,100],[2,1,2,100],[3,1,1,100]],
    batches: [{count:133,parts:[[1,100],[2,33]]},{count:67,parts:[[2,67]]}]
  }
  assert.equal(frame(run,0).moved,0)
  const mid=frame(run,1)
  assert.deepEqual(mid.rows.map(r=>r.done),[100,33,0])
  assert.deepEqual(mid.flows[0],{src:1,dst:2,count:200,done:133})
  assert.equal(frame(run,2).moved,200)
  assert.equal(frame(run,2).flows[1].done,0)
})
