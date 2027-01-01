<script setup lang="ts">
import { computed, onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import { Play, RotateCcw, SlidersHorizontal } from 'lucide-vue-next'
import MigrationFlow from './MigrationFlow.vue'
import { fmt, names, pct, type Mode, type RecordSet } from './migration'

const props = defineProps<{ visible: boolean; improved: boolean; full: boolean }>()
const emit = defineEmits<{ algorithm: [improved: boolean] }>()
const defaults = { groups: 100, votes: 100, size: 2, copies: 128, batch: 500 }
const config = reactive({ ...defaults })
const state = ref<RecordSet>({ busy: false, runs: [], phase: '正在连接', error: '' })
const history = ref<string[]>([]),
  archive = ref(''),
  warning = ref(''),
  pending = ref(false)
const mode = computed<Mode>(() => (props.improved ? 'hash' : 'mod'))
const run = computed(() => state.value.runs.find((r) => r.mode === mode.value))
const bounded = computed(() => ({
  groups: Math.max(10, Math.min(1000, Math.floor(config.groups) || 10)),
  size: Math.max(2, Math.min(4, Math.floor(config.size) || 2)),
  copies: Math.max(1, Math.min(256, Math.floor(config.copies) || 1)),
  votes: config.votes,
  batch: config.batch,
}))
const cfg = computed(() => state.value.config || bounded.value)
const busy = computed(() => pending.value || state.value.busy)
const pair = computed(() => state.value.runs.filter((r) => r.complete))
const delta = computed(() => (pair.value.length === 2 ? pair.value[0].moved - pair.value[1].moved : 0))
const stages = [
  '检查资源',
  '准备独立数据库',
  '写入并核对初始数据',
  '新增主库和只读副本',
  '分批迁移投票',
  '核对主库与只读副本',
  '切换投票服务并逐组验证路由',
  '实验完成',
]
const fields = [
  ['groups', '小组数量', 10, 1000],
  ['votes', '每组投票数', 1, 500],
  ['size', '初始分片数', 2, 4],
  ['copies', '每片虚拟节点', 1, 256],
  ['batch', '每批行数上限', 100, 5000],
] as const
async function request(op: string, body: object = {}) {
  const res = await fetch('http://127.0.0.1:18766/' + op, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
  const data = await res.json()
  if (!res.ok) throw Error(data.error)
  return data
}
let timer: number,
  mounted = true
async function load(op = 'state', body: object = {}) {
  clearTimeout(timer)
  pending.value = true
  try {
    const next: RecordSet = await request(op, body)
    const prev = state.value
    state.value = next
    warning.value = ''
    if (next.config && (prev.id !== next.id || op === 'open'))
      for (const [key] of fields) config[key] = next.config[key]
    if (next.runs.length && (next.id !== prev.id || next.runs.length !== prev.runs.length || op === 'open')) {
      emit('algorithm', next.runs[next.runs.length - 1].mode === 'hash')
    }
    if (!next.busy) {
      history.value = await request('history')
      if (prev.phase === '正在连接' && next.phase === '等待实验' && history.value.length) {
        archive.value = history.value[0]
        await load('open', { id: archive.value })
      }
    }
  } catch (e) {
    warning.value = e instanceof TypeError ? '扩容服务未连接，请检查本机 18766 端口及启动环境。' : String(e)
  } finally {
    pending.value = false
    if (mounted && (state.value.busy || (warning.value && state.value.phase === '正在连接')))
      timer = window.setTimeout(() => load(), 500)
  }
}
function start(which: Mode | 'both') {
  archive.value = ''
  void load('run', { ...config, mode: which })
}
function reset() {
  if (!confirm('清理独立扩容实验的数据库和投票服务？已完成的记录将保留。')) return
  archive.value = ''
  void load('reset')
}
function preset(i: number) {
  Object.assign(
    config,
    defaults,
    [{ groups: 30, votes: 20 }, {}, { groups: 500, votes: 200, batch: 2000 }][i],
  )
}
onMounted(() => load())
onUnmounted(() => {
  mounted = false
  clearTimeout(timer)
})
watch(
  () => props.visible,
  (visible) => {
    if (visible && !archive.value && !busy.value) void load()
  },
)
</script>

<template>
  <div v-show="visible" class="lab-body">
    <Teleport defer to="#migration-controls" :disabled="full">
      <div v-show="visible" class="params">
        <h2><SlidersHorizontal />扩容实验参数</h2>
        <form @submit.prevent="start('both')">
          <fieldset :disabled="busy">
            <div class="profiles">
              <button type="button" v-for="(label, i) in ['轻量', '常规', '高压']" @click="preset(i)">
                {{ label }}
              </button>
            </div>
            <label v-for="[key, title, min, max] in fields"
              >{{ title }}<input type="number" v-model.number="config[key]" :min="min" :max="max" required
            /></label>
            <p>
              {{ config.size }} → {{ Number(config.size) + 1 }} 片 · 每片一主一从<br />共
              {{ fmt(config.groups * config.votes) }} 行投票
            </p>
            <button class="primary"><Play :size="16" />一键扩容对照测试</button>
            <button type="button" @click="start(mode)">只执行{{ names[mode] }}</button>
            <button type="button" @click="reset"><RotateCcw :size="15" />重置扩容环境</button>
          </fieldset>
        </form>
        <small>独立 PostgreSQL 环境，运行时暂停写入。每次执行会重建扩容库，原压测环境保留。</small>
        <h4>
          执行进度
          <span v-if="state.busy && state.runs.length"
            >· {{ names[state.runs[state.runs.length - 1].mode] }}</span
          >
        </h4>
        <div v-for="(s, i) in stages" class="stage" :class="{ current: state.phase === s }">
          {{
            stages.indexOf(state.phase) > i || state.phase === '实验完成'
              ? '✓'
              : state.phase === s
                ? '●'
                : '○'
          }}
          {{ s }}
        </div>
        <h4>扩容实验记录</h4>
        <select
          v-model="archive"
          :disabled="busy"
          @change="load(archive ? 'open' : 'state', { id: archive })"
        >
          <option value="">当前实验</option>
          <option v-for="id in history" :value="id">
            {{ id.slice(4, 12) }} · {{ id.slice(13, 15) }}:{{ id.slice(15, 17) }}:{{ id.slice(17, 19) }}
          </option>
        </select>
      </div>
    </Teleport>
    <div
      v-if="state.config && !busy && fields.some(([key]) => state.config?.[key] !== config[key])"
      class="notice"
    >
      下方仍是上次实测结果。新参数将在下次执行时生效。
    </div>
    <div class="notice" v-if="warning || state.error">{{ warning || state.error }}</div>
    <div class="line">
      <div class="seg">
        <button
          v-for="m in ['mod', 'hash'] as const"
          :class="{ active: mode === m }"
          @click="emit('algorithm', m === 'hash')"
        >
          {{ names[m] }}
        </button>
      </div>
      <span :class="{ pulse: state.busy }">{{ archive ? '历史记录 · ' : '' }}{{ state.phase }}</span>
    </div>
    <MigrationFlow :key="(state.id || '') + mode" :run="run" :config="cfg" :busy="state.busy">
      <h3>迁移量对比 <small>按主库投票行数统计，耗时仅含数据迁移，不含建库和副本追平</small></h3>
      <div class="compare">
        <button
          v-for="m in ['mod', 'hash'] as const"
          :class="{ selected: m === mode }"
          @click="emit('algorithm', m === 'hash')"
        >
          <b>{{ names[m] }}</b>
          <template v-for="r in [state.runs.find((x) => x.mode === m)]">
            <template v-if="r?.complete">
              <div class="numbers">
                <div
                  class="donut"
                  :style="{ background: 'conic-gradient(#fa8182 ' + pct(r.moved, r.total) + ',#53d3b4 0)' }"
                >
                  <strong>{{ pct(r.moved, r.total) }}</strong>
                </div>
                <div>
                  <span class="red">迁移 {{ fmt(r.moved) }} 行</span><br />
                  <span class="green"
                    >保留 {{ fmt(r.total - r.moved) }} 行 · {{ pct(r.total - r.moved, r.total) }}</span
                  >
                </div>
              </div>
              <div class="barline"><div :style="{ width: pct(r.moved, r.total) }" /></div>
              <small
                >旧片互迁
                {{ fmt(r.batches.filter((b) => b.dst <= cfg.size).reduce((n, b) => n + b.count, 0)) }} 行 ·
                迁移 {{ r.ms }} ms</small
              >
              <small>✓ {{ r.checks.length }} 对主从一致 · {{ r.groups.length }} 组路由通过</small>
            </template>
            <small v-else>{{ r ? '已提交 ' + fmt(r.moved) + ' 行，等待校验' : '待执行' }}</small>
          </template>
        </button>
      </div>
      <div v-if="pair.length === 2" class="saving">
        一致性哈希{{ delta >= 0 ? '少' : '多' }}迁移 {{ fmt(Math.abs(delta)) }} 行 · 相对普通取模{{
          delta >= 0 ? '降低' : '增加'
        }}
        {{ pct(Math.abs(delta), pair[0].moved) }}
      </div>
    </MigrationFlow>
  </div>
</template>

<style scoped>
.lab-body {
  background: #101722;
  padding: 16px;
  flex: 1;
  font-size: 14px;
  font-variant-numeric: tabular-nums;
}
.params {
  font-size: 14px;
}
.lab-body > .params {
  max-width: 460px;
  margin: auto;
}
fieldset {
  border: none;
  margin: 0;
  padding: 0;
}
.params label,
.line,
.numbers,
.profiles {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.params label {
  margin: 10px 0;
}
.params input {
  width: 90px;
  padding: 7px;
}
.params select,
fieldset > button {
  width: 100%;
  margin-bottom: 9px;
}
.params select {
  padding: 7px;
  font-size: 13px;
}
.params p,
small {
  color: var(--grey);
  line-height: 1.65;
}
.params h4 {
  margin: 18px 0 6px;
}
.profiles button {
  flex: 1;
  padding: 6px;
}
.stage {
  line-height: 1.9;
  color: var(--grey);
}
.current,
.saving,
.green {
  color: var(--green);
}
.notice,
.red {
  color: #fa8182;
}
.line {
  color: var(--blue);
  margin-bottom: 12px;
}
h3 {
  margin: 20px 0 10px;
  font-size: 16px;
  color: inherit;
}
h3 small {
  font-weight: 400;
  font-size: 12px;
}
.compare {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(270px, 100%), 1fr));
  gap: 12px;
}
.compare button {
  align-items: stretch;
  flex-direction: column;
  text-align: left;
  padding: 15px;
  white-space: normal;
  justify-content: flex-start;
}
.compare .selected {
  border-color: #648cca;
}
.numbers {
  justify-content: flex-start;
  gap: 16px;
  line-height: 1.9;
}
.donut,
.donut strong {
  height: 88px;
  width: 88px;
  border-radius: 50%;
  display: grid;
  place-items: center;
}
.donut strong {
  width: 68px;
  height: 68px;
  background: #101722;
  color: white;
  font-size: 16px;
}
.barline {
  background: #53d3b4;
  height: 9px;
  border-radius: 5px;
  overflow: hidden;
}
.barline div {
  height: 100%;
  background: #fa8182;
}
.saving {
  margin-top: 10px;
  text-align: center;
  background: #15312f;
  padding: 12px;
  border-radius: 8px;
  font-weight: 600;
}
</style>
