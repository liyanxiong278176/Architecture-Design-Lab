<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue'
import PartIcon from './PartIcon.vue'
import MigrationSankey from './MigrationSankey.vue'
import { frame, fmt, pct, type Config, type Run } from './migration'

const props = defineProps<{ run?: Run; config: Config; busy: boolean }>()
const cursor = ref(props.run?.batches.length || 0),
  playing = ref(false)
const tab = ref('迁移流向'),
  pathFilter = ref(''),
  group = ref(0)
const end = computed(() => props.run?.batches.length || 0)
const size = computed(() => props.config.size)
const view = computed(() => (props.run ? frame(props.run, cursor.value) : { flows: [], rows: [], moved: 0 }))
const flows = computed(() => view.value.flows.filter((f) => f.src !== f.dst))
const filtered = computed(() =>
  view.value.rows.filter((r) => !pathFilter.value || pathFilter.value === r.key),
)
const selected = computed(() => view.value.rows.find((r) => r.g === group.value))
const active = computed(() => (playing.value ? props.run?.batches[cursor.value] : null))
const cards = computed(() =>
  [false, true].map((right) =>
    Array.from({ length: size.value + Number(right) }, (_, j) => {
      const id = j + 1
      const rows = view.value.rows.filter((r) => (right ? r.dst : r.src) === id)
      const count = rows.reduce((sum, r) => sum + (right && r.src !== r.dst ? r.done : r.count), 0)
      return { id, rows, count, ready: (props.run?.ready || 0) >= id }
    }),
  ),
)
const h = computed(() => (size.value + 1) * 142)
function y(n: number, right = false) {
  return (n - 0.5) * 142 + (right ? 0 : 71)
}
function curve(a: number, b: number) {
  const start = y(a) + (b - (size.value + 2) / 2) * 15
  const end = y(b, true) + (a - (size.value + 1) / 2) * 18
  return 'M0 ' + start + ' C110 ' + start + ' 110 ' + end + ' 220 ' + end
}
function switchTab(name: string) {
  tab.value = name
  pathFilter.value = ''
}
function inspect(key: string) {
  pathFilter.value = key
  tab.value = '迁移明细'
}
let timer: number
function pause() {
  clearTimeout(timer)
  playing.value = false
}
function play(restart = false) {
  pause()
  if (restart) cursor.value = 0
  const step = () => {
    if (cursor.value >= end.value) {
      pause()
      return
    }
    playing.value = true
    timer = window.setTimeout(
      () => {
        cursor.value = Math.min(end.value, cursor.value + Math.ceil(end.value / 80))
        step()
      },
      Math.min(650, Math.max(110, 8000 / end.value)),
    )
  }
  step()
}
watch(end, (n, prev) => {
  if (n > prev && !playing.value && props.busy) play()
})
onUnmounted(pause)
</script>

<template>
  <div class="flow">
    <div class="head">
      <b>扩容前 · {{ size }} 片</b
      ><small>{{ run?.total ? fmt(run.total) + ' 行投票' : '等待 PostgreSQL 数据' }}</small
      ><b>扩容后 · {{ size + 1 }} 片</b>
    </div>
    <div class="drawing" :style="{ gridTemplateRows: h + 'px' }">
      <template v-for="(side, s) in cards">
        <div class="column" :style="{ gridColumn: s ? 3 : 1 }">
          <div v-for="card in side" class="database" :class="{ added: card.id > size, ready: card.ready }">
            <div class="head">
              <b>{{ card.id > size ? '新增 ' : '' }}分片 {{ card.id }}</b
              ><span>{{ card.ready ? fmt(card.count) + ' 行' : busy && run ? '准备中' : '待就绪' }}</span>
            </div>
            <div class="icons">
              <PartIcon kind="db" /><span>主库</span><i>⇢</i><PartIcon kind="replica" /><span>读库</span>
            </div>
            <div
              class="blocks"
              :style="{
                '--cols': Math.max(10, Math.ceil(card.rows.length / (card.rows.length > 200 ? 10 : 5))),
                '--lines': card.rows.length > 200 ? 10 : 5,
              }"
            >
              <div
                v-for="r in card.rows"
                :key="r.g"
                class="tile"
                :class="{
                  stay: r.src === r.dst,
                  out: !s && r.src !== r.dst,
                  marked: r.g === group,
                  transit: active?.parts.some((p) => p[0] === r.g),
                }"
                :title="'小组 ' + r.g + ' · 分片 ' + r.src + ' → ' + r.dst + ' · ' + r.count + ' 行'"
                @click="group = r.g"
              >
                <div v-if="s && r.done" :style="{ width: pct(r.done, r.count) }" />
              </div>
            </div>
          </div>
        </div>
      </template>
      <svg class="arrows" :viewBox="'0 0 220 ' + h" preserveAspectRatio="none">
        <defs>
          <marker
            id="migration-tip"
            markerUnits="userSpaceOnUse"
            markerWidth="12"
            markerHeight="14"
            refX="11"
            refY="7"
            orient="auto"
          >
            <path d="M0 0L12 7 0 14Z" fill="#8abaff" />
          </marker>
        </defs>
        <g v-for="f in flows" @click="inspect(f.src + '-' + f.dst)">
          <path
            :d="curve(f.src, f.dst)"
            fill="none"
            :stroke="f.dst <= size ? '#fa8182' : '#84baff'"
            :stroke-width="2 + (26 * f.count) / (run?.total || 1)"
            opacity=".7"
            marker-end="url(#migration-tip)"
          >
            <title>分片 {{ f.src }} → {{ f.dst }} · {{ f.done }} / {{ f.count }} 行</title>
          </path>
        </g>
        <rect v-if="active" :key="cursor" x="-6" y="-6" width="12" height="12" fill="#ffce71" rx="2">
          <animateMotion
            :path="curve(active.src, active.dst)"
            :dur="Math.min(650, Math.max(110, 8000 / end)) + 'ms'"
            fill="freeze"
          />
        </rect>
      </svg>
    </div>
    <div class="key">
      <span v-for="(c, i) in ['#53d3b4', '#fa8182', '#ffce71', '#81b5ff', '#354459']"
        ><i :style="{ background: c }" />{{ ['原片保留', '迁出', '批次回放', '已迁入', '待迁入'][i] }}</span
      >
      <small>每格一组 · {{ config.votes }} 行</small>
    </div>
    <p v-if="selected">
      小组 {{ selected.g }} · 分片 {{ selected.src }} → {{ selected.dst }} ·
      {{ selected.src === selected.dst ? '原片保留' : selected.done + ' / ' + selected.count + ' 行已迁移' }}
    </p>
    <div v-if="run" class="player">
      <div class="head">
        <b>已提交 {{ fmt(run.moved) }} / {{ run.planned === undefined ? '—' : fmt(run.planned) }} 行</b>
        <span>占总量 {{ pct(run.moved, run.total) }}</span>
      </div>
      <small v-if="end">按真实提交顺序回放 · 拖动进度条查看各批次</small>
      <div v-if="end" class="playline">
        <button @click="playing ? pause() : play(cursor >= end)">
          {{ playing ? '暂停回放' : cursor === end ? '回放迁移' : '继续回放' }}
        </button>
        <input aria-label="迁移批次" type="range" min="0" :max="end" v-model.number="cursor" @input="pause" />
        <small>批次 {{ cursor }}/{{ end }} · {{ fmt(view.moved) }} 行</small>
      </div>
      <div class="directions">
        <button v-for="f in flows" @click="inspect(f.src + '-' + f.dst)">
          {{ f.src }} → {{ f.dst }}　{{ fmt(f.done) }}/{{ fmt(f.count) }} 行 · {{ pct(f.done, f.count) }}
        </button>
      </div>
    </div>
    <p v-else>
      执行扩容后，左侧标出源库中需要搬迁的小组，右侧按数据库提交记录填充。每条箭头的宽度表示该路径的迁移行数。
    </p>
    <slot />
    <template v-if="run?.groups.length">
      <div class="switch">
        <button
          v-for="t in ['迁移流向', '分片分布', '迁移明细', '数据校验']"
          :class="{ on: tab === t }"
          @click="switchTab(t)"
        >
          {{ t }}
        </button>
      </div>
      <MigrationSankey v-if="tab === '迁移流向'" :flows="view.flows" @inspect="inspect" />
      <div class="scroll" v-else-if="tab === '迁移明细'">
        <button v-if="pathFilter" @click="pathFilter = ''">
          分片 {{ pathFilter.replace('-', ' → ') }} · 显示全部
        </button>
        <table>
          <thead>
            <tr>
              <th>小组</th>
              <th>原片</th>
              <th>目标片</th>
              <th>投票行数</th>
              <th>回放进度</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="r in filtered" @click="group = r.g">
              <td>{{ r.g }}</td>
              <td>{{ r.src }}</td>
              <td>{{ r.dst }}</td>
              <td>{{ r.count }}</td>
              <td>{{ r.src === r.dst ? '保留' : pct(r.done, r.count) }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <div v-else-if="tab === '分片分布'" class="dist">
        <div v-for="c in cards[1]">
          分片 {{ c.id }} · 扩容前 {{ cards[0][c.id - 1]?.count || 0 }} 行 → 当前帧 {{ c.count }} 行
          <div :style="{ width: pct(cards[0][c.id - 1]?.count || 0, run.total) }" />
          <div :style="{ width: pct(c.count, run.total) }" />
        </div>
      </div>
      <div v-else class="checks">
        <p v-for="(check, i) in run.checks">
          ✓ 分片 {{ i + 1 }}　主库 {{ fmt(check.primary) }} 行 · 只读副本 {{ fmt(check.replica) }} 行
        </p>
        <p>
          {{
            run.complete
              ? '✓ 无丢失、无重复，用户与投票选项一致。投票服务已逐组验证目标主库和票数。'
              : '等待主从与业务路由校验通过'
          }}
        </p>
      </div>
    </template>
  </div>
</template>

<style scoped>
.head,
.icons,
.key,
.key span,
.playline,
.directions,
.switch {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.head {
  justify-content: space-between;
  font-size: 13px;
}
.drawing {
  display: grid;
  grid-template-columns: minmax(155px, 1fr) minmax(45px, 1.1fr) minmax(155px, 1fr);
  align-items: center;
}
.column,
.arrows {
  grid-row: 1;
}
.column {
  display: grid;
  gap: 12px;
  padding: 6px 0;
}
.arrows {
  grid-column: 2;
  width: 100%;
  height: 100%;
  min-height: 0;
  cursor: pointer;
  overflow: visible;
  align-self: stretch;
}
.database {
  border: 1px solid #34455a;
  border-radius: 10px;
  background: #182231;
  padding: 9px 12px;
  height: 130px;
  overflow: hidden;
}
.database.added {
  border-style: dashed;
  color: #ffc56d;
}
.database.added.ready {
  border: 1px solid #81b5ff;
  color: #81b5ff;
}
.icons {
  color: #82b9ff;
  font-size: 12px;
  gap: 3px;
  flex-wrap: nowrap;
  justify-content: center;
  margin: 4px 0;
}
.icons svg {
  width: 48px;
  height: 35px;
}
.icons i {
  font-size: 20px;
  font-style: normal;
  margin: 0 4px;
  color: #62d9bd;
}
.blocks {
  display: grid;
  grid-template-columns: repeat(var(--cols), minmax(0, 1fr));
  grid-template-rows: repeat(var(--lines), 1fr);
  height: 42px;
  gap: 1px;
}
.blocks:empty {
  background: repeating-linear-gradient(90deg, #283749 0 8%, transparent 8% 10%);
  opacity: 0.5;
}
.tile {
  background: #354459;
  border-radius: 1px;
  cursor: pointer;
}
.tile div {
  background: #81b5ff;
  height: 100%;
}
.tile.stay {
  background: #53d3b4;
}
.tile.out {
  background: #fa8182;
}
.tile.transit {
  background: #ffce71;
}
.tile.marked,
.tile:hover {
  outline: 2px solid white;
}
.key {
  gap: 12px;
  color: var(--grey);
  padding: 8px 0;
  font-size: 12px;
}
.key i {
  height: 10px;
  width: 10px;
  border-radius: 2px;
}
.key span {
  gap: 5px;
}
.player {
  padding: 12px;
  background: #1a2432;
  border-radius: 9px;
}
.playline {
  margin: 8px 0;
}
.playline input {
  flex: 1;
  min-width: 90px;
  padding: 0;
  accent-color: #83bbff;
}
button {
  padding: 5px 9px;
  font-size: 12px;
}
.directions button {
  color: #b6cce9;
}
.switch {
  margin: 14px 0 6px;
}
.on {
  color: #8ebcff;
  border-color: #517ab4;
}
p,
small {
  color: var(--grey);
  line-height: 1.65;
}
.scroll {
  max-height: 235px;
  overflow: auto;
}
table {
  width: 100%;
  margin: 0;
}
th,
td {
  padding: 6px;
  text-align: left;
}
.dist > div {
  padding: 6px;
}
.dist > div > div {
  height: 7px;
  background: #8e9fb7;
  margin-top: 4px;
}
.dist > div > div:last-child {
  background: #81b5ff;
}
.checks p {
  color: var(--green);
}
@media (max-width: 650px) {
  .drawing {
    grid-template-columns: 1fr 34px 1fr;
  }
  .database {
    padding: 6px 4px;
  }
  .icons svg {
    width: 28px;
  }
  .icons i {
    margin: 0;
  }
  .head {
    font-size: 11px;
    gap: 2px;
  }
  .blocks {
    gap: 1px;
  }
}
</style>
