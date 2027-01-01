<script setup lang="ts">
import { ref, computed, onMounted, nextTick, watch, onUnmounted } from 'vue'
import { VueFlow, Handle, Position, MarkerType, useVueFlow } from '@vue-flow/core'
import { Background } from '@vue-flow/background'
import {
  Layers,
  BookOpen,
  Workflow,
  History,
  Box,
  Users,
  Server,
  Database,
  Network,
  Mail,
  ChefHat,
  HardDrive,
  Play,
  Settings2,
  ArrowRight,
  Trash2,
  Maximize,
  Plus,
  Save,
  Activity,
  X,
  Square,
} from 'lucide-vue-next'
import * as echarts from 'echarts/core'
import { LineChart } from 'echarts/charts'
import { GridComponent, TooltipComponent, LegendComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
echarts.use([LineChart, GridComponent, TooltipComponent, LegendComponent, CanvasRenderer])

type Plan = {
  nodes: string[]
  edges: string[]
  options: string[]
  positions: Record<string, { x: number; y: number }>
}
const names: Record<string, string> = {
  load: '压测用户',
  api: '投票服务 A',
  api2: '投票服务 B',
  lb: '负载均衡',
  db: '主数据库',
  replica: '只读副本',
  shard: '分片二',
  redis: 'Redis',
  store: '对象存储',
  queue: '消息队列',
  worker: '通知消费者',
  menu: '餐厅服务',
}
const icons: any = {
  load: Users,
  api: Server,
  api2: Server,
  lb: Network,
  db: Database,
  replica: Database,
  shard: Database,
  redis: Layers,
  store: HardDrive,
  queue: Mail,
  worker: Box,
  menu: ChefHat,
}
const tech: any = {
  load: 'k6',
  api: 'Spring Boot',
  api2: 'Spring Boot',
  lb: 'Nginx',
  db: 'PostgreSQL',
  replica: 'PostgreSQL',
  shard: 'PostgreSQL',
  redis: 'Redis 7',
  store: 'MinIO',
  queue: 'RabbitMQ',
  worker: 'Spring Boot',
  menu: 'Spring Boot',
}
const options: Record<string, string[]> = {
  scale: ['纵向扩容', '应用 CPU 上限从 0.5 调到 1.5 核。'],
  index: ['小组索引', '为投票表的组号建立 B 树索引。'],
  cache: ['结果缓存', '票数缓存 5 秒，投票后失效。需要 Redis。'],
  shared: ['共享会话', '两个实例从 Redis 读写用户访问次数。'],
  fresh: ['写后读主库', 'Redis 标记最近写入，5 秒内绕过副本。'],
  hash: ['一致性哈希', '按组号在两个分片的虚拟节点间分配数据。'],
  thumb: ['预览图', '菜单图片缩小为 320 × 200。'],
  edge: ['图片代理缓存', 'Nginx 缓存图片 10 秒。'],
  dedup: ['投票去重', '每轮每人一票，允许改票，重发返回原结果。'],
  limit: ['按用户限流', 'Redis 令牌桶，容量 10，每秒补充 1。'],
  breaker: ['超时与熔断', '餐厅调用超时 1 秒，连续失败 5 次后熔断 30 秒。'],
}
const scenarios: any = {
  results: '查看票数 · 热点小组',
  mixed: '分组读写 · 100 个小组',
  session: '连续访问 · 会话',
  vote: '投票写入',
  photo: '下载菜单图片',
  close: '关票 · 通知全组',
  repeat: '重发投票 · 验证去重',
  burst: '热点用户 · 限流',
  menu: '查询菜单 · 中断餐厅服务',
}
const fields: any = {
  rps: '吞吐量 / 秒',
  p95: 'P95 延迟 (ms)',
  p99: 'P99 延迟 (ms)',
  errors: '错误率 %（含 429）',
  requests: '完成请求',
  covered: '覆盖用户',
  reads: '主库调用次数',
  hits: '缓存命中',
  db: '分片一主库调用',
  replica: '副本调用',
  shard: '分片二调用',
  duplicates: '多计票数 · 第 6 组',
  normal: '普通用户 P95 (ms)',
  rejected: 'HTTP 429',
  bytes: '响应体总字节¹',
  avgBytes: '平均图片字节¹',
  edgeHits: '图片代理命中',
  delivered: '站内通知送达数',
  consumed: '消费消息',
  fallback: '降级次数',
  retry: '重试次数',
  seconds: '实测秒数',
}
const empty = (): Plan => ({ nodes: [], edges: [], options: [], positions: {} })
const clone = (p: any) => JSON.parse(JSON.stringify(p))
const steps = ref<any[]>([]),
  step = ref(2),
  edit = ref(false),
  after = ref(true),
  draft = ref<Plan>(empty()),
  base = ref<Plan>(),
  selected = ref(''),
  adding = ref(''),
  opt = ref('')
const cfg = ref({ users: 1000, concurrency: 20, seconds: 30, scenario: 'results' }),
  reset = ref(true),
  level = ref(1)
const current = computed(() => steps.value[step.value])
const state = ref<any>({ phase: '正在连接', events: [], faults: {}, results: [] }),
  tab = ref(0),
  popup = ref(''),
  message = ref(''),
  history = ref<any[]>([]),
  review = ref<any[]>([]),
  chosen = ref<number[]>([]),
  showDraft = ref(false)
const reports = computed(() => {
  if (review.value.length) return review.value
  const results = [...state.value.results, ...(state.value.live ? [state.value.live] : [])]
  if (edit.value || state.value.busy) return results
  return results.some((r) => same(r.plan, current.value?.before) || same(r.plan, current.value?.after))
    ? results : []
})
const report = computed(() => reports.value.at(-1))
function normalize(r: any) {
  if (r.stats && r.points?.length && !r.meanEdges) {
    r.meanEdges = {}
    for (const id of r.plan.edges) {
      const [src, target] = id.split('-')
      const total =
        src === 'load'
          ? r.stats.requests
          : r.plan.nodes.includes('api2') || r.plan.nodes.includes('worker')
            ? undefined
            : ['db', 'shard', 'replica'].includes(target)
              ? r.stats[target]
              : undefined
      if (total != null && r.stats.seconds > 0)
        r.meanEdges[id] = Number((total / r.stats.seconds).toFixed(1))
    }
  }
  if (
    r.config?.scenario === 'photo' &&
    r.stats?.avgBytes == null &&
    r.stats?.requests &&
    r.stats.bytes &&
    r.stats.errors === 0
  )
    r.stats.avgBytes = Number((r.stats.bytes / r.stats.requests).toFixed(1))
  return r
}
const prev = computed(() => (reports.value.length > 1 ? reports.value[0] : null))
const focus = computed(() =>
  report.value?.config.scenario === 'photo'
    ? 'avgBytes'
    : report.value?.config.goal ||
      steps.value.find((s) => s.scenario === report.value?.config.scenario)?.goal ||
      'rps',
)
const plan = computed<Plan>(() =>
  edit.value ? draft.value : current.value?.[after.value ? 'after' : 'before'] || empty(),
)
const running = computed(() => state.value.busy && !showDraft.value)
const shown = computed<Plan>(() => (running.value ? state.value.active || plan.value : plan.value))
const canEdit = computed(() => edit.value && !running.value)
const same = (a: Plan, b: Plan) =>
  a &&
  b &&
  ['nodes', 'edges', 'options'].every(
    (k) => [...(a as any)[k]].sort().join() === [...(b as any)[k]].sort().join(),
  )
const dataForGraph = computed(() => reports.value.findLast((x: any) => same(x.plan, shown.value)))
const { fitView, screenToFlowCoordinate } = useVueFlow()
let timer: any, poller: any, chart: echarts.ECharts | undefined
function tip(msg: string) {
  message.value = msg
  clearTimeout(timer)
  timer = setTimeout(() => (message.value = ''), 4800)
}
async function api(op: string, body?: any) {
  const res = await fetch(
    '/api/' + op,
    body === undefined
      ? {}
      : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) },
  )
  const value = await res.json()
  if (!res.ok) {
    tip(value.error)
    throw Error(value.error)
  }
  return op === 'open' ? normalize(value) : value
}
function arrange(p: Plan, id: string) {
  const cols = [
    ['load'],
    ['lb'],
    ['api', 'api2'],
    ['redis', 'db', 'replica', 'shard', 'menu', 'store', 'queue'],
    ['worker'],
  ]
    .map((c) => c.filter((k) => p.nodes.includes(k)))
    .filter((c) => c.length)
  const x = cols.findIndex((c) => c.includes(id)),
    col = cols[x] || []
  return { x: x * 250, y: (col.indexOf(id) - (col.length - 1) / 2) * 156 }
}
const nodes = computed<any[]>(() =>
  shown.value.nodes.map((id) => ({
    id,
    type: 'part',
    position: shown.value.positions[id] || arrange(shown.value, id),
    data: { id },
  })),
)
const edges = computed<any[]>(() =>
  shown.value.edges.map((id) => {
    const [source, target] = id.split('-'),
      row = dataForGraph.value?.points?.at(-1)
    const rate = dataForGraph.value?.meanEdges ? dataForGraph.value.meanEdges[id] : row?.edges[id],
      color = target === 'redis' ? '#00977e' : target === 'db' ? '#ce8425' : '#3773e3'
    return {
      id,
      source,
      target,
      type: 'default',
      class: shown.value.nodes.includes('api2') ? 'path-' + id : '',
      label:
        rate == null
          ? ''
          : (source.startsWith('api') && shown.value.nodes.includes('api2')
              ? source === 'api'
                ? 'A '
                : 'B '
              : '') +
            rate +
            ' /s',
      animated: !!(state.value.live && rate > 0 && !showDraft.value),
      pathOptions: { offset: 18 },
      style: { stroke: rate === 0 ? '#bccada' : color, strokeWidth: selected.value === id ? 4 : 2.3 },
      markerEnd: { type: MarkerType.ArrowClosed, color },
      labelStyle: { fill: color, fontWeight: 600, fontSize: 14 },
      labelBgPadding: [6, 4],
    }
  }),
)
function fit() {
  nextTick(() => setTimeout(() => fitView({ padding: 0.12, maxZoom: 1.28 }), 80))
}
watch(() => shown.value.nodes.join() + edit.value, () => { if (!canEdit.value) fit() })
function lesson(i: number) {
  step.value = i
  edit.value = false
  after.value = true
  cfg.value.scenario = current.value.scenario
  review.value = []
  tab.value = 0
  fit()
}
function free(p?: Plan) {
  draft.value = clone(p || plan.value)
  base.value = clone(draft.value)
  edit.value = true
  adding.value = selected.value = ''
  fit()
}
function place(ev: MouseEvent) {
  if (!canEdit.value || !adding.value) return
  const id = adding.value
  const pos = screenToFlowCoordinate({ x: ev.clientX, y: ev.clientY })
  draft.value.positions[id] = { x: pos.x - 69, y: pos.y - 50 }
  draft.value.nodes.push(id)
  adding.value = ''
  selected.value = id
}
function connect({ source, target }: any) {
  if (!canEdit.value) return
  let key = source + '-' + target
  if (source !== target && !draft.value.edges.includes(key)) draft.value.edges.push(key)
}
function remove() {
  let p = draft.value,
    id = selected.value
  if (!id) return tip('先选中一个节点或连线')
  p.nodes = p.nodes.filter((i) => i !== id)
  p.edges = p.edges.filter((i) => i !== id && !i.split('-').includes(id))
  delete p.positions[id]
  selected.value = ''
}
function preset(i: number) {
  level.value = i
  const [users, concurrency, seconds] = [
    [100, 4, 10],
    [1000, 20, 30],
    [10000, 100, 60],
  ][i]
  Object.assign(cfg.value, { users, concurrency, seconds })
}
async function poll() {
  try {
    state.value = await api('state')
    state.value.results.forEach(normalize)
  } catch {
    state.value.phase = '控制程序未连接'
  }
}
async function run(kind: string) {
  if (state.value.busy) return
  const before = edit.value ? base.value : current.value.before
  const p = kind === 'compare' && !edit.value ? current.value.after : plan.value
  if (kind === 'compare' && (!before?.nodes.length || same(before, p)))
    return tip('请先将一个不同的有效方案设为对照起点')
  if (
    state.value.active &&
    (kind === 'compare' || !same(state.value.active, p) || (kind === 'single' && reset.value)) &&
    !confirm('将重建本项目的业务数据。已保存的方案和历史记录会保留。继续吗？')
  )
    return
  const goal =
    edit.value || cfg.value.scenario !== current.value.scenario
      ? steps.value.find((s) => s.scenario === cfg.value.scenario)?.goal || 'rps'
      : current.value.goal
  await api('run', {
    kind,
    plan: p,
    before,
    config: { ...cfg.value, goal },
    reset: kind === 'single' && reset.value,
  })
  if (kind === 'compare') after.value = true
  showDraft.value = false
  review.value = []
  tab.value = 0
  await poll()
}
async function save() {
  let title = prompt('保存方案名称')
  if (title) {
    await api('save', { title, plan: plan.value })
    tip('已保存到本机')
  }
}
async function list() {
  history.value = await api('list', {})
  popup.value = 'history'
  chosen.value = []
}
async function restore(id: number) {
  const r = await api('open', { id })
  free(r.plan)
  if (r.config) {
    cfg.value = clone(r.config)
    review.value = [r]
  } else review.value = []
  popup.value = ''
}
async function compare() {
  review.value = await Promise.all(chosen.value.map((id) => api('open', { id })))
  free(review.value[1].plan)
  cfg.value = clone(review.value[1].config)
  popup.value = ''
  tab.value = 0
}
const value = (x: any) =>
  x == null ? '—' : Number(x).toLocaleString('zh-CN', { maximumFractionDigits: 2 })
const delta = (key: string) => {
  const a = prev.value?.stats[key],
    b = report.value?.stats[key]
  if (a == null || b == null) return '—'
  if (a === b) return '持平'
  return (
    (b > a ? '↑ ' : '↓ ') + (a === 0 ? value(Math.abs(b - a)) : value(Math.abs(((b - a) / a) * 100)) + '%')
  )
}
function verdict(key: string) {
  const a = prev.value?.stats[key],
    b = report.value?.stats[key]
  if (
    a == null ||
    b == null ||
    a === b ||
    !['p95', 'p99', 'rps', 'duplicates', 'errors', 'normal', 'avgBytes', 'reads', 'db'].includes(key)
  )
    return ''
  return (key === 'rps' ? b > a : b < a) ? 'good' : 'bad'
}
const table = computed(() =>
  [
    ...new Set([
      focus.value,
      'rps',
      'p95',
      'p99',
      'errors',
      'covered',
      'requests',
      'seconds',
      'reads',
      'hits',
      'replica',
      'shard',
      'duplicates',
      'rejected',
      'normal',
      'bytes',
      'edgeHits',
      'delivered',
      'consumed',
      'fallback',
      'retry',
    ]),
  ].filter(
    (k) =>
      [focus.value, 'p95', 'p99', 'rps', 'errors', 'covered', 'requests', 'seconds'].includes(k) ||
      reports.value.some((r: any) => r.stats[k] > 0),
  ),
)
const chartEl = ref<HTMLElement>()
function draw() {
  if (!chartEl.value || !report.value) return
  if (!chart || chart.getDom() !== chartEl.value) {
    chart?.dispose()
    chart = echarts.init(chartEl.value)
  }
  const rows = report.value.points
  chart.setOption({
    color: ['#245ee8', '#00876d'],
    tooltip: { trigger: 'axis' },
    grid: { left: 55, right: 60, top: 38, bottom: 33 },
    legend: { data: ['完成 / 秒', 'P95 毫秒'] },
    xAxis: { type: 'category', data: rows.map((x: any) => x.t + 's') },
    yAxis: [{ type: 'value' }, { type: 'value' }],
    series: ['rate', 'p95'].map((k, i) => ({
      type: 'line',
      yAxisIndex: i,
      showSymbol: false,
      name: i ? 'P95 毫秒' : '完成 / 秒',
      data: rows.map((x: any) => x[k]),
    })),
  })
}
watch([chartEl, report, tab], () => nextTick(draw))
function configure(i: number) {
  free(steps.value[i].after)
  cfg.value.scenario = steps.value[i].scenario
  step.value = i
}
const manual = ref({ uid: 1, g: 6, choice: 1, members: 100, token: crypto.randomUUID() })
const reply = ref(''),
  photo = ref(''),
  faultNode = ref('api')
async function send(path: string, fresh = false, image?: string) {
  if (fresh) manual.value.token = crypto.randomUUID()
  let r = await api('manual', { ...manual.value, path, image })
  if (path === 'photo' && !image) photo.value = r
  else if (path === 'audit') {
    const a = JSON.parse(r)
    reply.value =
      '第 ' +
      manual.value.g +
      ' 组 · ' +
      a.primary +
      ' · ' +
      (a.closed ? '已关票' : '投票中') +
      '\n总票数 ' +
      a.votes +
      ' · 我的票 ' +
      a.mine +
      ' · 多计 ' +
      a.duplicates +
      '\n已送达 ' +
      a.delivered +
      ' · 我的通知 ' +
      a.notices +
      (a.last_notice ? '\n最近收到关票通知 ' + a.last_notice : '')
  } else reply.value = path === 'vote' ? '已记录选择 ' + r : r
}
function upload(ev: any) {
  let f = ev.target.files[0]
  if (!f || f.size > 6000000) return tip('请选择 6 MB 以内的 JPEG')
  let reader = new FileReader()
  reader.onload = () => send('photo', false, String(reader.result).split(',')[1])
  reader.readAsDataURL(f)
}
async function fault(action: string) {
  await api('fault', { node: faultNode.value, action })
  await poll()
  tip('故障状态已更新')
}
async function clean() {
  if (confirm('清理实验容器及业务数据？历史记录将保留。')) {
    await api('clean', {})
    await poll()
  }
}
onMounted(async () => {
  steps.value = await api('catalog')
  await poll()
  const last = state.value.results.at(-1)
  if (last) {
    const i = steps.value.findIndex((s) => same(s.after, last.plan))
    if (i >= 0) step.value = i
    else free(last.plan)
    cfg.value = clone(last.config)
    level.value = -1
  }
  fit()
  poller = setInterval(poll, 1000)
})
onUnmounted(() => {
  clearInterval(poller)
  chart?.dispose()
})
</script>
<template>
  <header>
    <div class="brand"><Layers color="#245ee8" :size="31" stroke-width="2.6" />架构设计实验室</div>
    <nav>
      <button :class="{ active: !edit }" @click="lesson(step)"><BookOpen />引导演进</button>
      <button :class="{ active: edit }" @click="!edit && free()"><Workflow />自由组合</button>
    </nav>
    <span class="spacer"></span><button @click="list"><History />实验记录</button
    ><button :disabled="state.busy" @click="clean">清理环境</button>
  </header>
  <div v-if="current" class="layout">
    <aside>
      <template v-if="!edit">
        <div class="course">
          <div class="row"><Box color="#245ee8" /><strong>午餐投票系统</strong></div>
          <small>本机实验 · 9 个演进主题</small>
        </div>
        <h3>演进路线</h3>
        <button
          v-for="(s, i) in steps"
          :key="i"
          :class="{ active: i === step }"
          :disabled="state.busy"
          @click="lesson(i)"
        >
          <i>0{{ i + 1 }}</i
          >{{ s.label }}
        </button>
        <div class="foot">
          <small>本步观察重点</small>
          <h4>{{ fields[current.goal] }}</h4>
          <p>{{ current.after.options.map((k: string) => options[k][0]).join(' · ') }}</p>
        </div>
      </template>
      <div v-else class="lib">
        <strong>组件库</strong><button @click="free(empty())">从空白开始</button>
        <select
          aria-label="从演进阶段开始"
          @change="configure(Number(($event.target as HTMLSelectElement).value))"
        >
          <option selected disabled>从演进阶段开始</option>
          <option v-for="(s, i) in steps" :value="i">{{ s.label }}</option>
        </select>
        <h3>点击添加，再放到画布</h3>
        <button
          v-for="(name, k) in names"
          :disabled="draft.nodes.includes(String(k)) || !canEdit"
          :class="{ active: k === adding }"
          @click="adding = String(k)"
        >
          <component :is="icons[k]" />{{ name }}<span class="spacer" /><Plus />
        </button>
        <h3>非组件优化</h3>
        <label v-for="(v, k) in options" :title="v[1]"
          ><input
            type="checkbox"
            v-model="draft.options"
            :value="k"
            :disabled="!canEdit"
            @change="opt = String(k)"
          />{{ v[0] }}<small v-if="opt === k">{{ v[1] }}</small></label
        >
      </div>
    </aside>
    <main>
      <div class="between intro">
        <div>
          <h1>{{ edit ? '自由组合' : current.title }}</h1>
          <p>{{ edit ? '从节点右侧拖到另一节点左侧即可连线。选中节点或连线后可删除。' : current.desc }}</p>
        </div>
        <button v-if="!edit" @click="free()">在自由组合中打开 <ArrowRight /></button>
        <button v-else @click="save"><Save />保存草稿</button>
      </div>
      <div class="grid">
        <section class="panel graph">
          <div class="bar between">
            <div class="row">
              <h2>{{ running ? '运行架构' : edit ? '架构草稿' : '请求流向' }}</h2>
              <span class="tag">{{
                adding && canEdit ? '放置' + names[adding] : scenarios[cfg.scenario].split(' · ')[0]
              }}</span>
            </div>
            <div class="row">
              <button v-if="edit && state.busy" @click="showDraft = !showDraft">
                {{ running ? '编辑草稿' : '看运行图' }}
              </button>
              <div v-if="canEdit" class="tools">
                <button @click="remove"><Trash2 />删除</button
                ><button
                  @click="
                    base = clone(draft);
                    tip('已设为对照起点')
                  "
                >
                  设为起点
                </button>
              </div>
              <div v-if="!edit && !running" class="seg">
                <button
                  :class="{ active: !after }"
                  @click="
                    after = false;
                    fit()
                  "
                >
                  优化前</button
                ><button
                  :class="{ active: after }"
                  @click="
                    after = true;
                    fit()
                  "
                >
                  优化后
                </button>
              </div>
              <button title="适应画布" @click="fit"><Maximize /></button>
            </div>
          </div>
          <div class="canvas" :class="{ placing: adding && canEdit }">
            <VueFlow
              :nodes="nodes"
              :edges="edges"
              :nodes-draggable="canEdit"
              :nodes-connectable="canEdit"
              :delete-key-code="null"
              :min-zoom="0.15"
              fit-view-on-init
              @connect="connect"
              @pane-click="place"
              @edge-click="selected = $event.edge.id"
              @node-click="selected = $event.node.id"
              @node-drag-stop="draft.positions[$event.node.id] = { ...$event.node.position }"
            >
              <Background pattern-color="#d2deed" :gap="18" />
              <template #node-part="{ id }">
                <div
                  class="part"
                  :class="[id, { picked: edit && id === selected, broken: state.faults[id] }]"
                >
                  <Handle type="target" :position="Position.Left" /><component
                    :is="icons[id]"
                    :size="30"
                  /><b>{{ names[id] }}</b
                  ><span>{{ tech[id] }}</span> <em v-if="state.faults[id]">故障中</em
                  ><em v-else-if="!edit && after && !current.before.nodes.includes(id)">新增</em>
                  <Handle type="source" :position="Position.Right" />
                </div>
              </template>
            </VueFlow>
          </div>
          <div class="legend">
            <span><b style="background: #3773e3" />业务请求</span
            ><span><b style="background: #00977e" />Redis 调用</span
            ><span><b style="background: #ce8425" />主库调用</span><span class="spacer" />{{
              dataForGraph?.points?.length
                ? dataForGraph?.meanEdges
                  ? '全程均值'
                  : state.live
                    ? '实时采样'
                    : '末次采样'
                : '暂无采样'
            }}
          </div>
        </section>
        <section class="panel settings">
          <h2><Settings2 />压测参数</h2>
          <div class="preset">
            <button
              v-for="(s, i) in ['轻量', '常规', '高压']"
              :class="{ active: level === i }"
              @click="preset(i)"
            >
              {{ s }}
            </button>
          </div>
          <label class="field"
            >用户量<input
              v-model.number="cfg.users"
              type="number"
              min="1"
              max="1000000"
              @input="level = -1"
          /></label>
          <label class="field"
            >并发量<input
              v-model.number="cfg.concurrency"
              type="number"
              min="1"
              max="500"
              @input="level = -1"
          /></label>
          <label class="field"
            >时长（秒）<input
              v-model.number="cfg.seconds"
              type="number"
              min="1"
              max="300"
              @input="level = -1"
          /></label>
          <select aria-label="压测场景" v-model="cfg.scenario">
            <option v-for="(v, k) in scenarios" :value="k">{{ v }}</option>
          </select>
          <small v-if="cfg.scenario === 'close'">关票只发 1 次，通知最多 1 万人。</small>
          <button class="primary" :disabled="state.busy" @click="run('compare')">
            <Play />一键对照测试
          </button>
          <button :disabled="state.busy" @click="run('single')">只测当前方案</button>
          <label class="check"><input type="checkbox" v-model="reset" />单测前重置业务数据</label>
        </section>
      </div>
      <div class="operations row">
        <span class="light" :class="{ on: state.active, loading: state.busy }" /><strong>{{
          state.phase
        }}</strong>
        <span v-if="state.live"
          >覆盖 {{ state.live.stats.covered ?? 0 }} 人 · 在途 {{ state.live.stats.inflight ?? 0 }} ·
          {{ state.live.stats.rps ?? '—' }} 次/秒</span
        >
        <span v-else-if="state.active && !same(plan, state.active)" class="warn">草稿与当前环境不同</span>
        <span class="spacer" />
        <button v-if="state.busy" @click="api('stop', {})"><Square />停止</button>
        <button v-else @click="run('apply')">应用方案</button>
        <button :disabled="!state.active || state.busy" @click="popup = 'manual'">手动验证</button>
        <button :disabled="!state.active" @click="popup = 'fault'">故障与恢复</button>
      </div>
      <div v-if="state.error" class="error">{{ state.error }}</div>
      <section class="panel result">
        <div class="bar between">
          <div class="tabs">
            <button
              v-for="(t, i) in ['对照结果', '实时曲线', '请求链路', '资源消耗', '事件']"
              :class="{ active: tab === i }"
              @click="tab = i"
            >
              {{ t }}
            </button>
          </div>
          <small v-if="review.length">历史对比 <button @click="review = []">返回</button></small>
          <small v-else-if="report"
            >{{ scenarios[report.config.scenario] }} · {{ report.config.concurrency }} 并发</small
          >
        </div>
        <div v-if="!report && tab !== 4" class="empty">
          <Activity />运行后查看真实数据。对照测试会从相同数据起点依次运行两个方案。
        </div>
        <template v-else-if="tab === 0">
          <div class="configs" v-if="reports.length > 1">
            <small v-for="(r, i) in reports"
              >{{ i ? 'B' : 'A' }} · {{ scenarios[r.config.scenario] }} · {{ r.config.users }} 人 /
              {{ r.config.concurrency }} 并发 / {{ r.config.seconds }} 秒 ·
              {{ r.plan.nodes.map((k: string) => names[k]).join('、') }} ·
              {{ r.plan.options.map((k: string) => options[k][0]).join('、') }}</small
            >
            <strong class="warn" v-if="JSON.stringify(prev.config) !== JSON.stringify(report.config)"
              >负载或场景存在差异，请谨慎比较。</strong
            >
          </div>
          <div class="metricbody">
            <div>
              <div class="focus" :class="verdict(focus)">
                <strong>{{ fields[focus] }}</strong>
                <div class="big">{{ prev ? delta(focus) : value(report.stats[focus]) }}</div>
                <p>{{ prev ? value(prev.stats[focus]) + ' → ' : '' }}{{ value(report.stats[focus]) }}</p>
                <b v-if="prev">{{
                  verdict(focus) === 'bad'
                    ? '目标指标变差'
                    : verdict(focus) === 'good'
                      ? '目标指标改善'
                      : '暂无明确改善'
                }}</b>
              </div>
              <small v-if="report.stats.fallback">降级响应不含评分，请结合降级次数解读延迟。<br /></small
              ><small v-if="report.config.scenario === 'close'"
                >每轮仅 1 次关票请求，延迟对应这一次操作。<br /></small
              ><small>¹ 按响应头 Content-Length 计。主库调用以应用操作计，一次事务可能包含多条 SQL。</small>
            </div>
            <table>
              <thead>
                <tr>
                  <th>观测指标</th>
                  <th v-if="prev">A · {{ prev.label }}</th>
                  <th>{{ prev ? 'B · ' : '' }}{{ report.label }}</th>
                  <th v-if="prev">变化</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="key in table">
                  <td>{{ fields[key] }}</td>
                  <td v-if="prev">{{ value(prev.stats[key]) }}</td>
                  <td>{{ value(report.stats[key]) }}</td>
                  <td v-if="prev" :class="verdict(key)">{{ delta(key) }}</td>
                </tr>
              </tbody>
            </table>
          </div></template
        >
        <div v-else-if="tab === 1" ref="chartEl" style="height: 260px" />
        <div v-else-if="tab === 2" class="details">
          <p>应用入口起约 5% 抽样 · 本轮最近样本 · 仅显示操作、状态与耗时</p>
          <p v-if="!report.traces.length">尚无样本，短请求批次可能未被采样。</p>
          <details v-for="t in report.traces" :key="t.id">
            <summary>
              {{ names[t.node] }} · {{ t.spans[0]?.[0] }} · {{ t.spans[0]?.[1] }} ms ·
              {{ t.id.slice(0, 12) }}
            </summary>
            <div class="trace">
              <div v-for="s in t.spans">{{ s[0] }} · {{ s[1] }} ms · {{ s[2] }}</div>
            </div>
          </details>
        </div>
        <div v-else-if="tab === 3" class="details">
          <div v-for="r in reports">
            <h2>{{ r.label }} · Docker {{ state.live ? '最近值' : '采样峰值' }}</h2>
            <div class="trace">
              <div v-for="(v, k) in r.resources">
                {{ names[k] || k }} · CPU {{ (v as any)[0] }}% · {{ (v as any)[1] }} MiB
              </div>
              <small v-if="!Object.keys(r.resources).length">暂无采样</small>
            </div>
          </div>
        </div>
        <div v-else class="details">
          <p v-for="ev in review.length ? report.events : state.events">{{ ev }}</p>
        </div>
      </section>
    </main>
  </div>
  <div v-if="popup" class="veil" @click.self="popup = ''">
    <section class="panel modal">
      <div class="between">
        <h2>{{ ({ history: '本机实验记录', manual: '手动验证', fault: '故障与恢复' } as any)[popup] }}</h2>
        <button @click="popup = ''"><X /></button>
      </div>
      <template v-if="popup === 'history'"
        ><p>勾选两次实测记录，按选择顺序比较。</p>
        <button :disabled="chosen.length !== 2" @click="compare">比较所选记录</button>
        <div v-for="[id, kind, title, time] in history" class="item row">
          <input v-if="kind === 'run'" type="checkbox" v-model="chosen" :value="id" /><span>{{
            title
          }}</span
          ><small>{{ time }}</small
          ><span class="spacer" /> <button @click="restore(id)">打开复测</button
          ><button @click="api('delete', { id }).then(list)">删除</button>
        </div></template
      >
      <template v-if="popup === 'manual'">
        <p>操作当前已部署环境。每个小组预置 100 张历史票。</p>
        <div class="row wrap">
          <label>小组 <input v-model.number="manual.g" type="number" /></label
          ><label>用户 <input v-model.number="manual.uid" type="number" /></label>
          <select v-model="manual.choice">
            <option v-for="(food, i) in ['面馆', '火锅', '轻食']" :value="i + 1">{{ food }}</option>
          </select>
          <button @click="send('vote', true)">投票 / 改票</button><button @click="send('vote')">重发</button
          ><button @click="send('results')">查看票数</button>
          <button @click="send('session')">查看会话</button><button @click="send('menu')">餐厅菜单</button>
          <label>成员数 <input type="number" v-model.number="manual.members" /></label
          ><button @click="send('close')">关票并通知</button
          ><button @click="send('audit')">查票与收件箱</button>
          <button @click="send('photo')">读取菜单图</button
          ><label>上传 JPEG <input type="file" accept="image/jpeg" @change="upload" /></label>
        </div>
        <pre>{{ reply }}</pre>
        <img v-if="photo" :src="photo" width="300"
      /></template>
      <template v-if="popup === 'fault'">
        <p>操作只影响已运行的实验。测试结束时自动恢复，单独注入的故障可手动恢复。</p>
        <select v-model="faultNode">
          <option
            v-for="id in state.active?.nodes.filter((id: string) => !['load', 'lb'].includes(id))"
            :value="id"
          >
            {{ names[id] }}
          </option>
        </select>
        <div class="row wrap">
          <button @click="fault('pause')">暂停</button
          ><button v-if="['api', 'api2', 'menu', 'worker'].includes(faultNode)" @click="fault('stop')">
            停机
          </button>
          <button v-if="faultNode.startsWith('api')" @click="fault('cpu')">限制 CPU</button
          ><button class="primary" @click="fault('recover')">恢复</button>
        </div>
        <p v-for="(v, k) in state.faults">{{ names[k] }} · {{ v }}</p></template
      >
    </section>
  </div>
  <div v-if="message" class="toast">{{ message }}</div>
</template>
