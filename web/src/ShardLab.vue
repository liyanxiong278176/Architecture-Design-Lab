<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { experiment } from './sharding'

const props = defineProps<{ size: number; groups: number; copies: number }>()
const from = computed(() => props.size),
  count = computed(() => props.groups),
  copies = computed(() => props.copies)
const expanded = ref(true),
  group = ref(1),
  ticks = ref(true)
const run = computed(() => experiment(count.value, from.value, from.value + 1, copies.value))
const nodes = computed(() => (expanded.value ? run.value.after : run.value.before))
const selected = computed(() => run.value.rows[group.value - 1])
const destination = computed(() => (expanded.value ? selected.value.next : selected.value.old))
const moved = (row: typeof selected.value) => row.old.shard !== row.next.shard
const loads = computed(() => {
  const bins = Array(from.value + Number(expanded.value)).fill(0)
  for (const r of run.value.rows) bins[(expanded.value ? r.next : r.old).shard - 1]++
  return bins
})
watch(count, () => (group.value = 1), { flush: 'sync' })
const angle = (hash: number) => (hash / 4294967296 + 0.5) * 360
const color = (id: number) =>
  id === from.value + 1 ? '#ffc569' : ['#62d9bd', '#89baff', '#c3a0ff', '#f494b4'][id - 1] || '#96abc9'
function arc(start: number, end: number, radius: number) {
  const point = (a: number) => [
    radius * Math.sin((a * Math.PI) / 180),
    -radius * Math.cos((a * Math.PI) / 180),
  ]
  return (
    'M' +
    point(start) +
    ' A' +
    radius +
    ' ' +
    radius +
    ' 0 ' +
    (end - start > 180 ? 1 : 0) +
    ' 1 ' +
    point(end)
  )
}
const sectors = computed(() =>
  nodes.value.map((n, i, all) => {
    const start = i ? angle(all[i - 1].hash) : angle(all[all.length - 1].hash) - 360
    return { ...n, path: arc(start, angle(n.hash), 117) }
  }),
)
const route = computed(() => {
  const a = angle(selected.value.hash),
    b = angle(destination.value.hash)
  return arc(a, b < a ? b + 360 : b, 99)
})
</script>

<template>
  <div class="simulation">
    <div class="controls">
      <b>一致性哈希 · 路由原理</b>
      <button @click="expanded = !expanded">{{ expanded ? '查看扩容前' : '查看扩容后' }}</button>
      <small>仅展示分片归属，实测行数请看「数据迁移」。</small>
    </div>
    <div class="display">
      <svg viewBox="-148 -148 296 296" aria-label="顺时针哈希环">
        <circle r="117" fill="none" stroke="#33445c" stroke-width="9" />
        <path
          v-for="s in sectors"
          :key="s.hash"
          :d="s.path"
          fill="none"
          :stroke="color(s.shard)"
          :stroke-width="s.shard > from ? 13 : 8"
          :class="{ added: s.shard > from }"
        />
        <g v-if="ticks" stroke="#d6e4ff" :stroke-width="nodes.length > 500 ? 0.35 : 1">
          <line
            v-for="n in nodes"
            :key="n.hash"
            :transform="'rotate(' + angle(n.hash) + ')'"
            y1="-111"
            y2="-106"
          />
        </g>
        <g v-for="r in run.rows" :key="r.group" :transform="'rotate(' + angle(r.hash) + ')'">
          <circle
            cy="-133"
            :r="r.group === group ? 5 : count > 100 ? 1.5 : 3"
            :fill="r.group === group ? 'white' : expanded && moved(r) ? '#ffc569' : '#839bb7'"
            class="dot"
            @click="group = r.group"
          >
            <title>小组 {{ r.group }}</title>
          </circle>
          <circle v-if="expanded && moved(r)" cy="-133" r="2.5" fill="#ffc569" class="travel" />
        </g>
        <path
          :key="route"
          :d="route"
          stroke="white"
          stroke-width="4"
          fill="none"
          pathLength="1"
          class="seek"
        />
        <path :transform="'rotate(' + angle(destination.hash) + ')'" d="M0 -114 L-6 -94 H6Z" fill="white" />
        <g text-anchor="middle" fill="#a8bad3" font-size="12">
          <text y="-26">小组 {{ group }} · 顺时针 ↻</text>
          <text y="6" :fill="color(destination.shard)" font-size="23" font-weight="bold">
            分片 {{ destination.shard }}
          </text>
          <text y="32">主库 + 只读副本</text>
        </g>
      </svg>
      <div>
        <div class="controls">
          <label
            >定位小组
            <select v-model="group">
              <option v-for="g in count" :value="g">{{ g }}</option>
            </select></label
          >
          <label><input type="checkbox" v-model="ticks" />显示节点刻度</label>
        </div>
        <p>点击外圈小组，沿白线顺时针找到第一个节点。金色表示新增分片接管的区间和迁移的小组。</p>
        <b
          >小组 {{ group }} · 分片 {{ selected.old.shard }}
          {{ expanded ? '→ 分片 ' + selected.next.shard : '（扩容前）' }}</b
        >
        <p>每片拥有多个虚拟节点时，可分散接管不同区间。试着切换 1 和 128，比较各片组数。</p>
        <div class="loads">
          <span v-for="(n, i) in loads" :style="{ color: color(i + 1) }">分片 {{ i + 1 }} · {{ n }} 组</span>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.simulation {
  padding: 16px;
  font-size: 14px;
  background: #101722;
  line-height: 1.6;
}
.controls,
.loads {
  display: flex;
  align-items: center;
  gap: 8px 14px;
  flex-wrap: wrap;
}
select {
  background: var(--surface);
  border: 1px solid var(--line);
  padding: 6px;
  border-radius: 6px;
}
.display {
  display: grid;
  grid-template-columns: minmax(260px, 44%) 1fr;
  align-items: center;
  gap: 16px;
  margin: 12px 0;
}
.display svg {
  width: 100%;
  height: auto;
  max-height: 370px;
}
.loads {
  max-height: 90px;
  overflow: auto;
}
p {
  color: #b0bfd4;
  margin: 12px 0;
}
.dot {
  cursor: pointer;
}
.dot:hover {
  fill: white;
  r: 5;
}
.travel {
  pointer-events: none;
  animation: move 1.2s ease-in-out forwards;
}
.added {
  animation: appear 0.65s;
}
@keyframes appear {
  from {
    opacity: 0;
  }
}
.seek {
  stroke-dasharray: 1;
  animation: seek 0.8s ease-out;
}
@keyframes move {
  to {
    transform: translateY(16px);
    opacity: 0;
  }
}
@keyframes grow {
  from {
    opacity: 0;
    transform: scaleX(0);
  }
}
@keyframes seek {
  from {
    stroke-dashoffset: 1;
  }
}
@media (max-width: 1050px) {
  .display {
    grid-template-columns: 1fr;
  }
}
@media (prefers-reduced-motion: reduce) {
  .simulation * {
    animation: none !important;
  }
  .travel {
    display: none;
  }
}
</style>
