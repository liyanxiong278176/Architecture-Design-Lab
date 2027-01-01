// Match Lunch.mix: first signed nextInt of Java SplittableRandom(seed).
export function mix(seed: number) {
  const word = (n: bigint) => BigInt.asUintN(64, n)
  let z = word(BigInt(seed) + 0x9e3779b97f4a7c15n)
  z = word((z ^ (z >> 33n)) * 0x62a9d9ed799705f5n)
  z = word((z ^ (z >> 28n)) * 0xcb24d0a5c88c35b3n)
  return Number(BigInt.asIntN(32, z >> 32n))
}

export type Point = { hash: number; shard: number }
export function ring(size: number, copies: number): Point[] {
  const nodes = new Map<number, number>()
  for (let shard = 1; shard <= size; shard++)
    for (let i = 0; i < copies; i++) nodes.set(mix((shard + 1) * 1000 + i), shard)
  return Array.from(nodes, ([hash, shard]) => ({ hash, shard })).sort((a, b) => a.hash - b.hash)
}

export function successor(nodes: Point[], hash: number) {
  let lo = 0, hi = nodes.length
  while (lo < hi) {
    const mid = (lo + hi) >>> 1
    if (nodes[mid].hash < hash) lo = mid + 1
    else hi = mid
  }
  return nodes[lo % nodes.length]
}

export function experiment(count: number, from: number, to: number, copies: number) {
  const before = ring(from, copies), after = ring(to, copies)
  const rows = Array.from({ length: count }, (_, i) => {
    const group = i + 1, hash = mix(group)
    const old = successor(before, hash), next = successor(after, hash)
    return { group, hash, old, next, a: group % from + 1, b: group % to + 1 }
  })
  return { before, after, rows,
    modulo: rows.filter(r => r.a !== r.b).length,
    moved: rows.filter(r => r.old.shard !== r.next.shard).length }
}
