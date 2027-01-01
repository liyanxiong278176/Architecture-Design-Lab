<script setup lang="ts">
import { ref, computed, onMounted, nextTick, watch, onUnmounted } from 'vue'
import MigrationLab from './MigrationLab.vue'
import Overview from './Overview.vue'
import { overview, kind as role } from './overview'
import PartIcon from './PartIcon.vue'
import { paths, trace, width, height } from './routes'
import { VueFlow, BaseEdge, Handle, Position, MarkerType, useVueFlow } from '@vue-flow/core'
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
  Scan,
  Minus,
  PanelLeft,
  PanelRight,
  Minimize,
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
  advanced?: boolean
  uses?: Record<string, string[]>
  parents?: Record<string, string>
  weights?: Record<string, number>
  groups?: Record<string, number[]>
  positions: Record<string, { x: number; y: number }>
}
const types: Record<string, string> = {
  load: '压测用户',
  api: '投票服务',
  lb: '负载均衡',
  db: '主数据库',
  replica: '只读副本',

  redis: 'Redis',
  store: '对象存储',
  queue: '消息队列',
  worker: '通知消费者',
  menu: '餐厅服务',
}

const nameOf = (id: string) =>
  types[role(id)] ? types[role(id)] + ' ' + (id === 'shard' ? 2 : id.match(/\d+$/)?.[0] || 1) : id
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
  shared: ['共享会话', '投票实例从 Redis 读写用户访问次数。'],
  fresh: ['写后读主库', 'Redis 标记最近写入，5 秒内绕过副本。'],
  hash: ['一致性哈希', '按组号在各分片的虚拟节点间分配数据。'],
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
  restaurants: '查询菜单 · 正常访问',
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
  step = ref(0),
  edit = ref(false),
  after = ref(false),
  draft = ref<Plan>(empty()),
  base = ref<Plan>(),
  selected = ref(''),
  inspector = ref('')
const cfg = ref({ users: 1000, concurrency: 20, seconds: 30, scenario: 'results' }),
  reset = ref(true),
  level = ref(1)
const outdated = ref(false)
const topics = ref<any[]>([])
const siblings = computed(() => steps.value.filter((x) => x.topic === current.value?.topic))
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
  return results.filter(
    (r) =>
      r.config.lesson === current.value?.id &&
      (same(r.plan, current.value?.before) || same(r.plan, current.value?.after)),
  )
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
const focus = computed(
  () =>
    report.value?.config.goal ||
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
  ) &&
  (['uses', 'parents', 'groups', 'weights'] as const).every(
    (k) =>
      JSON.stringify(Object.entries(a[k] || {}).sort()) ===
      JSON.stringify(Object.entries(b[k] || {}).sort()),
  )
const dataForGraph = computed(() => reports.value.findLast((x: any) => same(x.plan, shown.value)))
const { fitView, zoomIn, zoomOut } = useVueFlow()
const hideLeft = ref(false),
  hideRight = ref(false),
  full = ref(false)
const hover = ref(''),
  detail = ref('')
const traced = computed(() => trace(shown.value.edges, hover.value))
const faded = (id: string) => !!hover.value && !traced.value.has(id)
const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)')
function escape(e: KeyboardEvent) {
  if (e.key !== 'Escape' || e.defaultPrevented) return
  if (detail.value) detail.value = ''
  else if (inspector.value) inspector.value = ''
  else full.value = false
}
watch([hideLeft, hideRight, full], () => {
  fit()
  nextTick(() => chart?.resize())
})
watch(
  () => shown.value.nodes.join() + edit.value + running.value,
  () => {
    hover.value = detail.value = ''
  },
)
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
const positions = computed(() =>
  Object.fromEntries(
    shown.value.nodes.map((id, index) => [
      id,
      shown.value.positions?.[id] || { x: (index % 4) * 240, y: Math.floor(index / 4) * 180 },
    ]),
  ),
)
const nodes = computed<any[]>(() =>
  shown.value.nodes.map((id) => ({ id, type: 'part', position: positions.value[id], data: { id } })),
)
const routes = computed(() =>
  paths({ nodes: shown.value.nodes, edges: shown.value.edges, positions: positions.value }),
)
const shardView = ref(false)
const migration = ref(false)
const expansionStep = computed(() => !edit.value && !running.value && current.value?.id === '4.4')
watch(expansionStep, on => {
  migration.value = on
  if (on) shardView.value = false
  else fit()
})
const hasData = computed(() => shown.value.nodes.some((n) => role(n) === 'db'))
watch(hasData, (exists) => {
  if (!exists) shardView.value = false
})
const map = computed(() => overview(shown.value, shardView.value && hasData.value))
const grouped = computed(() => !!shown.value.nodes.length)
function switchView(view: 'all' | 'db' | 'migration') {
  migration.value = view === 'migration'
  shardView.value = view === 'db'
  selected.value = ''
  fit()
}
const mapNodes = computed(() => [
  {
    id: 'overview',
    type: 'overview',
    position: { x: 0, y: 0 },
    draggable: false,
    selectable: false,
    style: { width: map.value.width + 'px', height: map.value.height + 'px' },
    data: {},
  },
])
const sampled = computed(
  () => dataForGraph.value?.meanEdges || dataForGraph.value?.points?.at(-1)?.edges || {},
)
watch([grouped, () => (grouped.value ? [map.value.width, map.value.height].join() : '')], () => {
  hover.value = ''
  fit()
})
const palette = {
  业务请求: '#79baff',
  负载分流: '#b89afa',
  数据读写: '#53d5bb',
  缓存与会话: '#f5ca61',
  异步通知: '#ff9962',
  辅助依赖: '#a6b5c8',
  故障: '#ff687d',
}
function category(source: string, target: string) {
  if (state.value.faults[source] || state.value.faults[target]) return '故障'
  if (role(source) === 'lb') return '负载分流'
  if (['db', 'replica'].includes(role(target))) return '数据读写'
  if (role(target) === 'redis') return '缓存与会话'
  if (['queue', 'worker'].includes(role(target))) return '异步通知'
  if (['menu', 'store'].includes(role(target))) return '辅助依赖'
  return '业务请求'
}
const legend = computed(() => {
  const kinds = new Set(
    shown.value.edges.map((id) => {
      const [a, b] = id.split('-')
      return category(a, b)
    }),
  )
  return (Object.keys(palette) as (keyof typeof palette)[]).filter((k) => kinds.has(k))
})
const edges = computed<any[]>(() =>
  shown.value.edges.map((id) => {
    const [source, target] = id.split('-')
    const report = dataForGraph.value
    const rate = (report?.meanEdges || report?.points?.at(-1)?.edges)?.[id]
    const fresh = !edit.value && after.value && !running.value && !current.value.before.edges.includes(id)
    const kind = category(source, target),
      color = palette[kind]
    const active = traced.value.has(id) || selected.value === id
    return {
      id,
      source,
      target,
      type: 'wire',
      data: {
        ...routes.value[id],
        color,
        rate,
        kind,
        title: nameOf(source) + ' → ' + nameOf(target) + ' · ' + kind,
        live: !!(
          report &&
          report === state.value.live &&
          rate > 0 &&
          !showDraft.value &&
          !reducedMotion.matches
        ),
      },
      class: faded(id) ? 'dim' : '',
      style: {
        stroke: color,
        strokeWidth: active ? 3.5 : fresh ? 3 : 2.35,
        strokeDasharray: kind === '辅助依赖' ? '6 5' : undefined,
        opacity: active || fresh ? 1 : rate === 0 ? 0.35 : 0.83,
      },
      markerEnd: {
        type: MarkerType.ArrowClosed,
        color,
        width: 39,
        height: 39,
        markerUnits: 'userSpaceOnUse',
      },
    }
  }),
)
let fitTimer: number
const hoveredEdge = computed(() =>
  hover.value.includes('-') ? edges.value.find((e) => e.id === hover.value)?.data : undefined,
)
function fit() {
  clearTimeout(fitTimer)
  fitTimer = window.setTimeout(() => fitView({ padding: 0.07, maxZoom: 1.55 }), 80)
}
watch(
  () => shown.value.nodes.join() + edit.value,
  () => {
    if (!canEdit.value) fit()
  },
)
function lesson(i: number) {
  if (!steps.value[i]) return
  step.value = i
  edit.value = false
  inspector.value = selected.value = ''
  after.value = false
  cfg.value.scenario = current.value.scenario
  review.value = []
  tab.value = 0
  fit()
}
function reveal(on: boolean) {
  if (expansionStep.value) switchView('migration')
  after.value = on
  fit()
}
const changed = (id: string) =>
  !edit.value && after.value && !running.value && current.value?.changed.includes(id)
const addedOptions = computed<string[]>(() =>
  current.value.after.options.filter((o: string) => !current.value.before.options.includes(o)),
)
function enabledOn(id: string) {
  return (related[role(id)] || []).filter(
    (k) =>
      shown.value.options.includes(k) &&
      (role(id) !== 'redis' || (shown.value.uses?.[id] || useKeys).includes(k)),
  )
}
function nodeDetail(id: string) {
  const p = shown.value
  const labels: Record<string, string> = {
    shared: '共享会话',
    cache: '缓存票数',
    limit: '限流',
    fresh: '写入标记',
  }
  const responsibilities = role(id) === 'redis' ? enabledOn(id).map((k) => labels[k]) : []
  const duties: Record<string, string> = {
    load: '发起并发请求',
    lb: Object.keys(p.weights || {}).length ? '按权重分发请求' : '轮询分发请求',
    api: '处理投票与查询',
    db: p.nodes.filter((n) => role(n) === 'db').length > 1 ? '按组存储投票' : '保存投票记录',
    replica: '分担票数查询',
    redis:
      [responsibilities.slice(0, 2), responsibilities.slice(2)]
        .filter((row) => row.length)
        .map((row) => row.join('、'))
        .join('\n') || '待启用共享状态',
    store: '存储菜单图片',
    menu: '提供餐厅菜单',
    queue: '暂存关票通知',
    worker: '投递站内通知',
  }
  return duties[role(id)]
}
const useKeys = ['shared', 'cache', 'limit', 'fresh']
const related: Record<string, string[]> = {
  api: ['scale', 'shared', 'cache', 'fresh', 'thumb', 'dedup', 'limit', 'breaker'],
  db: ['index', 'hash', 'dedup'],
  redis: useKeys,
  replica: ['fresh'],
  menu: ['breaker'],
  lb: ['edge'],
  store: ['thumb'],
  worker: ['dedup'],
  queue: ['dedup'],
}
const optScope: Record<string, string> = {
  scale: '全部投票服务',
  index: '全部主库',
  cache: '全部投票服务',
  shared: '全部投票服务',
  fresh: '全部投票服务',
  hash: '全部主库',
  thumb: '全部投票服务',
  edge: '全部负载均衡',
  dedup: '全部主库与消费者',
  limit: '全部投票服务',
  breaker: '全部投票服务',
}
const inspection = computed(() => role(inspector.value))
const availableOpts = computed(() =>
  inspection.value === 'redis' ? uses.value : related[inspection.value] || [],
)
const uses = computed(() => draft.value.uses?.[inspector.value] || useKeys)
const disabled = ref<Record<string, string>>({})
const issue = ref('')
const capacity = ref<any>()
const footprint = computed(() =>
  !capacity.value || !draft.value.nodes.length
    ? 0
    : capacity.value.base + draft.value.nodes.reduce((s, n) => s + capacity.value.costs[role(n)], 0),
)
const percent = computed(() =>
  capacity.value?.budget == null ? 0 : (100 * footprint.value) / Math.max(1, capacity.value.budget),
)
const blocked = (t: string) =>
  capacity.value?.budget != null &&
  100 * ((footprint.value || capacity.value.base) + capacity.value.costs[t]) >= 95 * capacity.value.budget
const connections = computed(() => draft.value.edges.filter((e) => e.split('-').includes(inspector.value)))
const targets = computed(() => {
  const kinds: Record<string, string[]> = {
    load: draft.value.nodes.some((n) => role(n) === 'lb') ? ['lb'] : ['api'],
    lb: ['api'],
    api: ['db', 'redis', 'replica', 'menu', 'queue', 'store'],
    queue: ['worker'],
    worker: ['db'],
  }
  return draft.value.nodes.filter((n) => kinds[inspection.value]?.includes(role(n)))
})
const dbs = computed(() => draft.value.nodes.filter((n) => role(n) === 'db'))
async function refreshCapacity(force = false) {
  try {
    capacity.value = await api(force ? 'capacity?refresh=1' : 'capacity')
  } catch {
    capacity.value = undefined
  }
}
let resourceTimer: any
let version = 0
let pending = Promise.resolve()
const edits = ref(0)
function modify(action = '', node = '', value?: unknown) {
  const generation = version
  edits.value++
  pending = pending
    .then(async () => {
      if (!edit.value || generation !== version) return
      const response = await api('draft', { plan: draft.value, action, node, value })
      if (!edit.value || generation !== version) return
      for (const n of response.plan.nodes)
        if (action !== 'layout' && draft.value.positions[n])
          response.plan.positions[n] = draft.value.positions[n]
      draft.value = response.plan
      if (action === 'add' && !['db', 'api', 'replica'].includes(node)) shardView.value = false
      if (action === 'layout') fit()
      disabled.value = response.disabled
      issue.value = response.issue
      if (response.capacity) capacity.value = response.capacity
      if (action === 'add') {
        inspector.value = ''
        selected.value = response.selected
        if (percent.value >= 80) tip('内存预算已用约 ' + Math.round(percent.value) + '%，请留意剩余空间')
        fit()
      }
      if (action === 'remove') {
        if (node === inspector.value) inspector.value = ''
        selected.value = ''
      }
      if (response.removed.length)
        tip(
          (action === 'remove'
            ? node.includes('-')
              ? '已断开 ' + node.split('-').map(nameOf).join(' → ')
              : '已移除 ' + nameOf(node)
            : '用途已变更') +
            '，已取消' +
            response.removed.map((k: string) => options[k][0]).join('、'),
        )
    })
    .catch(() => {
      void refreshCapacity()
    })
    .finally(() => {
      edits.value--
    })
  return pending
}
function free(p?: Plan) {
  shardView.value = false
  version++
  if (p && !p.nodes.length) cfg.value.scenario = 'results'
  draft.value = clone(p || plan.value)
  draft.value.parents ??= {}
  base.value = clone(draft.value)
  edit.value = true
  inspector.value = selected.value = issue.value = ''
  disabled.value = {}
  modify()
  refreshCapacity()
  fit()
}
function connect({ source, target }: any) {
  if (canEdit.value) modify('connect', source, target)
}
function remove() {
  if (!selected.value) return tip('先选中一个节点或连线')
  modify('remove', selected.value)
}
function selectNode(id: string) {
  selected.value = id
  if (!canEdit.value) detail.value = id
}
function inspect(id: string) {
  if (!canEdit.value) return
  inspector.value = selected.value = id
}
function changeUse(key: string) {
  const next = uses.value.includes(key) ? uses.value.filter((k) => k !== key) : [...uses.value, key]
  modify('uses', inspector.value, next.length === useKeys.length ? null : next)
}
function pinGroups(raw: string) {
  const groups = raw.trim()
    ? raw
        .trim()
        .split(/[，,\s]+/)
        .map(Number)
    : null
  modify('groups', inspector.value, groups)
}
function toggleEdge(target: string) {
  const id = inspector.value + '-' + target
  if (draft.value.edges.includes(id)) modify('remove', id)
  else modify('connect', inspector.value, target)
}
function resetRoutes() {
  if (confirm('重新生成所有标准连线？手动调整过的连线将被替换。')) modify('rewire')
}
function chooseStep(id: string) {
  const i = steps.value.findIndex((s) => s.id === id)
  if (i >= 0) lesson(i)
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
  await pending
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
  try {
    await api('run', {
      kind,
      plan: p,
      before,
      config: { ...cfg.value, goal, lesson: edit.value ? undefined : current.value.id },
      reset: kind === 'single' && reset.value,
    })
  } catch {
    await refreshCapacity()
    return
  }
  if (kind === 'compare') after.value = true
  showDraft.value = false
  review.value = []
  tab.value = 0
  await poll()
}
async function save() {
  await pending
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
    chart = echarts.init(chartEl.value, 'dark')
  }
  const rows = report.value.points
  chart.setOption({
    backgroundColor: 'transparent',
    color: ['#79baff', '#53d5bb'],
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
watch(
  () => state.value.active,
  (p) => {
    if (p && !p.nodes.includes(faultNode.value))
      faultNode.value = p.nodes.find((id: string) => role(id) === 'api') || ''
  },
)
watch([chartEl, report, tab], () => nextTick(draw))
function importStep(ev: Event) {
  const el = ev.target as HTMLSelectElement
  configure(Number(el.value))
  el.value = ''
}
function setBase() {
  base.value = clone(draft.value)
  tip('已设为对照起点')
}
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
  window.addEventListener('keydown', escape)
  window.addEventListener('resize', fit)
  topics.value = await api('catalog')
  if (!topics.value[0]?.steps) {
    outdated.value = true
    return
  }
  steps.value = topics.value.flatMap((t) => t.steps)
  // A controller started before the second reader was added can still serve
  // the previous catalogue. Upgrade guided plans only, including run payloads.
  for (const lesson of steps.value) {
    for (const plan of [lesson.before, lesson.after] as Plan[]) {
      if (!plan.nodes.includes('shard') || plan.nodes.includes('replica2')) continue
      plan.nodes.push('replica2')
      plan.parents = { ...plan.parents, replica: 'db', replica2: 'shard' }
      plan.positions.replica2 = { x: 1340, y: 0 }
      for (const id of plan.nodes.filter(n => role(n) === 'api')) plan.edges.push(id + '-replica2')
      plan.edges.sort()
      if (lesson.id === '4.3') {
        lesson.changed.push('replica2')
        lesson.desc = '按组号取模选择分片。每个分片有独立的主库和只读副本，写入和写后回读走主库，普通查询未命中缓存时走本片副本。'
      }
    }
  }
  const expansion = steps.value.find(s => s.id === '4.4')
  if (expansion && expansion.why.includes('取模依赖')) {
    expansion.why = '普通取模的除数随分片数改变，旧分片之间也要搬迁数据。运行真实扩容，对比两种算法的迁移行数与比例。'
    expansion.desc = '一致性哈希只迁移新增节点接管的区间。在「数据迁移」中运行扩容实验，核对实际迁移量。'
  }
  resourceTimer = setInterval(() => {
    if (edit.value) refreshCapacity()
  }, 13000)
  await poll()
  const last = state.value.results.at(-1)
  if (last) {
    const i = steps.value.findIndex((s) => s.id === last.config.lesson)
    if (i >= 0) {
      step.value = i
      after.value = same(current.value.after, last.plan)
    } else free(last.plan)
    cfg.value = clone(last.config)
    level.value = -1
  }
  fit()
  poller = setInterval(poll, 1000)
})
onUnmounted(() => {
  window.removeEventListener('keydown', escape)
  window.removeEventListener('resize', fit)
  clearTimeout(fitTimer)
  clearInterval(poller)
  clearInterval(resourceTimer)
  chart?.dispose()
})
</script>
<template>
  <header>
    <button
      class="toggle-left"
      title="切换左侧导航"
      :aria-expanded="!hideLeft"
      @click="hideLeft = !hideLeft"
    >
      <PanelLeft />
    </button>
    <div class="brand"><Layers color="#80b3ff" :size="31" stroke-width="2.6" />架构设计实验室</div>
    <nav>
      <button :class="{ active: !edit }" @click="lesson(step)"><BookOpen />引导演进</button>
      <button :class="{ active: edit }" @click="!edit && free()"><Workflow />自由组合</button>
    </nav>
    <span class="spacer"></span><button @click="list"><History />实验记录</button
    ><button :disabled="state.busy" @click="clean">清理环境</button>
  </header>
  <main v-if="outdated">
    <h1>控制程序需要更新</h1>
    <p>当前页面连接的是旧版本。请关闭旧控制程序后重新运行 start.cmd。实验记录和方案会保留。</p>
  </main>
  <div v-if="current" class="layout" :class="{ single: hideLeft }">
    <aside v-show="!hideLeft">
      <template v-if="!edit">
        <div class="course">
          <div class="row"><Box color="#80b3ff" /><strong>午餐投票系统</strong></div>
          <small>本机实验 · 9 个演进主题</small>
        </div>
        <h3>演进路线</h3>
        <button
          v-for="t in topics"
          :key="t.topic"
          :class="{ active: t.topic === current.topic }"
          :disabled="state.busy"
          @click="chooseStep(t.steps[0].id)"
        >
          <i>{{ String(t.topic).padStart(2, '0') }}</i
          >{{ t.label }}
        </button>
        <div class="foot">
          <small>本步观察重点</small>
          <h4>{{ fields[current.goal] }}</h4>
          <small>已保留的优化</small>
          <p>
            {{ current.before.options.map((k: string) => options[k][0]).join(' · ') || '从单机架构开始' }}
          </p>
        </div>
      </template>
      <div v-else class="lib">
        <strong>组件库</strong>
        <h3>选择类型添加到草稿</h3>
        <button
          v-for="(name, k) in types"
          :key="k"
          :disabled="!canEdit || blocked(String(k))"
          :title="
            blocked(String(k))
              ? '添加后达到内存预算的 95%，请先释放内存'
              : '预计增加 ' + (capacity?.costs[k] ?? '—') + ' MiB'
          "
          @click="modify('add', String(k))"
        >
          <component :is="icons[k]" />{{ name }}<span class="spacer" /><span class="add"><Plus />添加</span>
        </button>
      </div>
    </aside>
    <main>
      <div v-if="!edit" class="between route">
        <div class="row wrap">
          <strong>主题 {{ current.topic }} · {{ current.label }}</strong>
          <button
            v-for="(s, i) in siblings"
            :class="{ here: s.id === current.id }"
            :disabled="state.busy"
            @click="chooseStep(s.id)"
          >
            {{ i + 1 }} · {{ s.title }}
          </button>
        </div>
        <div class="row">
          <button :disabled="!step || state.busy" @click="lesson(step - 1)">上一步</button>
          <small>{{ step + 1 }} / {{ steps.length }}</small>
          <button :disabled="step === steps.length - 1 || state.busy" @click="lesson(step + 1)">
            下一步 <ArrowRight />
          </button>
        </div>
      </div>
      <div class="between intro">
        <div>
          <div class="carry" v-if="!edit && step">
            上一步 · {{ steps[step - 1].title }}
            <ArrowRight :size="14" />
            {{ after ? '本步改进' : '接下来要解决的问题' }}
          </div>
          <h1>{{ edit ? '自由组合' : after ? current.title : current.problem }}</h1>
          <p v-if="!edit">{{ after ? current.desc : current.why }}</p>
          <p v-else>
            {{
              draft.advanced
                ? '高级模式下新增组件需手动连线。可指定上下游、分流权重和小组归属。'
                : '添加后自动摆放和连线。点组件设置用途。'
            }}
          </p>
        </div>
        <button v-if="!edit" @click="free()">在自由组合中打开 <ArrowRight /></button>
        <button v-else @click="save"><Save />保存草稿</button>
      </div>
      <div v-if="edit" class="draftbar row">
        <div class="seg">
          <button
            :class="{ active: !draft.advanced }"
            :disabled="!canEdit"
            @click="modify('advanced', '', false)"
          >
            自动分担
          </button>
          <button
            :class="{ active: draft.advanced }"
            :disabled="!canEdit"
            @click="modify('advanced', '', true)"
          >
            高级模式
          </button>
        </div>
        <button :disabled="!canEdit" @click="free(empty())">从空白开始</button>
        <select :disabled="!canEdit" aria-label="从演进阶段开始" @change="importStep">
          <option value="" selected disabled>从演进步骤导入</option>
          <option v-for="(s, i) in steps" :value="i">{{ s.id }} · {{ s.title }}</option>
        </select>
        <button :disabled="!canEdit" @click="resetRoutes">恢复标准连线</button>
      </div>
      <div v-if="edit" class="budget" :class="{ warn: percent >= 80 || capacity?.cpu >= 90 }">
        <template v-if="capacity">
          <b>预计内存 {{ footprint }} MiB</b> / 可用预算 {{ capacity.budget ?? '未知' }} MiB
          <progress max="100" :value="percent" v-if="capacity.budget != null" />
          <span v-if="percent >= 95">已达到 95%，请释放内存或移除实例</span>
          <span v-else-if="percent >= 80">已达到 80%，接近上限</span>
          <span v-if="capacity.cpu >= 90">CPU 繁忙 {{ capacity.cpu }}%</span>
          <details>
            <summary>估算依据</summary>
            电脑可用 {{ capacity.host ?? '未知' }} MiB，Docker 可用
            {{ capacity.docker ?? '未知' }} MiB。取较小值，加上重建时可释放的 {{ capacity.reclaim }} MiB。
            监控与压测预留 {{ capacity.base }} MiB，实例按采样峰值与预留量估算。达到 80% 提醒，达到 95%
            禁止添加，应用前复查。
            <span v-if="capacity.host == null || capacity.docker == null"
              >检测不完整，请留意实际占用。</span
            >
          </details>
        </template>
        <span v-else>正在检测本机和 Docker 可用内存…</span>
        <button @click="refreshCapacity(true)">刷新</button>
        <span class="warn" v-if="capacity && percent < 95 && Object.keys(types).some(blocked)">
          灰色组件添加后会达到内存预算的 95%
        </span>
      </div>
      <p v-if="edit && issue" class="issue">{{ issue }}</p>
      <div class="grid" :class="{ single: hideRight }">
        <section class="panel graph" :class="{ full }">
          <div class="bar between">
            <div class="row">
              <h2>{{ migration ? '分片扩容' : running ? '运行架构' : edit ? '架构草稿' : '请求流向' }}</h2>
              <div class="seg">
                <button :class="{ active: !shardView && !migration }" @click="switchView('all')">
                  架构总览
                </button>
                <button v-if="hasData" :class="{ active: shardView }" @click="switchView('db')">
                  分片详图
                </button>
                <button v-if="expansionStep" :class="{ active: migration }" @click="switchView('migration')">
                  数据迁移
                </button>
              </div>
              <span class="tag">{{
                edit || running
                  ? scenarios[cfg.scenario].split(' · ')[0]
                  : after
                    ? '改进后'
                    : step
                      ? '沿用上一步'
                      : '起始架构'
              }}</span>
            </div>
            <div class="row">
              <button v-if="edit && state.busy" @click="showDraft = !showDraft">
                {{ running ? '编辑草稿' : '看运行图' }}
              </button>
              <div v-if="canEdit" class="tools">
                <button @click="remove"><Trash2 />删除</button><button @click="setBase">设为起点</button>
              </div>
              <div v-if="!edit && !running" class="row">
                <button v-if="after" @click="reveal(false)">回看问题</button>
                <button v-else class="primary" @click="reveal(true)">查看改进 <ArrowRight /></button>
              </div>
              <button
                v-if="!full"
                title="切换压测参数"
                :aria-expanded="!hideRight"
                @click="hideRight = !hideRight"
              >
                <PanelRight />
              </button>
              <button :title="full ? '退出全屏' : '全屏画布'" @click="full = !full">
                <Minimize v-if="full" /><Maximize v-else />
              </button>
            </div>
          </div>
          <div v-if="!edit && after && !running" class="changes">
            <b>本步改动</b>
            <span
              v-for="n in current.after.nodes.filter((id: string) => !current.before.nodes.includes(id))"
              >新增 {{ nameOf(n) }}</span
            >
            <span v-for="k in addedOptions">启用 {{ options[k][0] }}</span>
            <span v-if="current.before.edges.some((e: string) => !current.after.edges.includes(e))"
              >入口改经负载均衡</span
            >
          </div>
          <MigrationLab v-if="expansionStep" :visible="migration" :improved="after"
            :full="full" @algorithm="after = $event" />
          <div v-if="!edit && current.id === '4.3' && after" class="changes">
            <b>取模示例</b>
            <span v-for="g in [1,2,3,4]">组 {{ g }} % 2 = {{ g % 2 }} → 分片 {{ g % 2 + 1 }}</span>
          </div>
          <div
            v-show="!migration"
            class="canvas"
            :class="{ dense: shown.nodes.length >= 5, editable: canEdit }"
            @mouseleave="hover = ''"
          >
            <div v-if="!shown.nodes.length" class="hint emptycanvas">从组件库添加组件，开始搭建架构</div>
            <div v-if="hoveredEdge" class="edge-info" :style="{ color: hoveredEdge.color }">
              {{ hoveredEdge.title }} {{ hoveredEdge.rate == null ? '' : ' · ' + hoveredEdge.rate + ' /s' }}
            </div>
            <div class="zoom">
              <button title="缩小" @click="zoomOut()"><Minus /></button>
              <button title="适应画布" @click="fit"><Scan /></button>
              <button title="放大" @click="zoomIn()"><Plus /></button>
            </div>
            <VueFlow
              :nodes="grouped ? mapNodes : nodes"
              :edges="grouped ? [] : edges"
              :nodes-draggable="canEdit && !grouped"
              :nodes-connectable="canEdit && !grouped"
              :delete-key-code="null"
              :min-zoom="0.15"
              fit-view-on-init
              @connect="connect"
              @pane-click="selected = ''"
              @edge-click="selected = $event.edge.id"
              @node-click="!grouped && selectNode($event.node.id)"
              @edge-mouse-enter="hover = $event.edge.id"
              @edge-mouse-leave="hover = ''"
              @node-drag="draft.positions[$event.node.id] = { ...$event.node.position }"
              @node-drag-stop="draft.positions[$event.node.id] = { ...$event.node.position }"
            >
              <Background pattern-color="#303948" :gap="24" />
              <template #node-overview>
                <Overview
                  :model="map"
                  :name="nameOf"
                  :duty="nodeDetail"
                  :changed="changed"
                  :faults="state.faults"
                  :selected="selected"
                  :editable="canEdit"
                  :rates="sampled"
                  :live="
                    !!state.live && dataForGraph === state.live && !showDraft && !reducedMotion.matches
                  "
                  @open="canEdit ? inspect($event) : selectNode($event)"
                />
              </template>
              <template #edge-wire="{ id, data, style, markerEnd }">
                <title>{{ data.title }}{{ data.rate == null ? '' : ' · ' + data.rate + ' /s' }}</title>
                <BaseEdge :id="id" :path="data.d" :style="style" :marker-end="markerEnd" />
                <g pointer-events="none">
                  <circle :cx="data.start.x" :cy="data.start.y" r="3.6" :fill="data.color" />
                  <circle v-if="data.live" r="4" :fill="data.color" stroke="#fff">
                    <animateMotion :path="data.d" dur="1.65s" repeatCount="indefinite" />
                  </circle>
                  <g
                    v-if="data.rate != null && data.label"
                    :transform="'translate(' + data.label.x + ',' + data.label.y + ')'"
                  >
                    <rect
                      :x="data.compact ? -22 : -34"
                      y="-11"
                      :width="data.compact ? 44 : 68"
                      height="22"
                      rx="5"
                      fill="#101722"
                    />
                    <text
                      text-anchor="middle"
                      y="5"
                      :fill="data.color"
                      font-size="13"
                      :textLength="data.compact ? 42 : undefined"
                      lengthAdjust="spacingAndGlyphs"
                      >{{ data.rate }} /s</text
                    >
                  </g>
                </g>
              </template>
              <template #node-part="{ id }">
                <div
                  class="part"
                  :style="{ width: width + 'px', height: height + 'px' }"
                  @mouseenter="hover = id"
                  @mouseleave="hover = ''"
                  :class="[
                    role(id),
                    {
                      dim: faded(id),
                      changed: changed(id),
                      picked: edit && id === selected,
                      broken: state.faults[id],
                    },
                  ]"
                >
                  <Handle type="target" :position="Position.Left" />
                  <button
                    class="nodeicon nodrag"
                    :title="tech[role(id)] + ' · ' + nodeDetail(id)"
                    :aria-label="(canEdit ? '配置' : '查看') + nameOf(id)"
                    @click.stop="canEdit ? inspect(id) : (detail = id)"
                  >
                    <PartIcon :kind="role(id)" />
                  </button>
                  <b>{{ nameOf(id) }}</b>
                  <span :title="nodeDetail(id)">{{ nodeDetail(id) }}</span>
                  <em v-if="state.faults[id]">故障中</em>
                  <em v-else-if="changed(id)">{{ current.before.nodes.includes(id) ? '变更' : '新增' }}</em>
                  <em v-else-if="edit && enabledOn(id).length"> {{ enabledOn(id).length }} 项优化 </em>
                  <Handle type="source" :position="Position.Right" />
                </div>
              </template>
            </VueFlow>
          </div>
          <div v-show="!migration" class="legend">
            <template v-if="grouped">
              <span><b style="background: #8dbffc" />应用调用</span>
              <span v-if="map.lines.some((l) => l.copy)"><b class="dashed" />主从复制</span>
              <span v-if="map.rows.length > 1">同色为同一分片</span>
              <span v-if="canEdit">点组件配置</span>
            </template>
            <template v-else
              ><span v-for="kind in legend" :key="kind"
                ><b :style="{ background: palette[kind] }" :class="{ dashed: kind === '辅助依赖' }" />{{
                  kind
                }}</span
              > </template
            ><span class="spacer" />{{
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
        <div v-show="migration && !hideRight" id="migration-controls" class="panel settings"></div>
        <section v-show="!hideRight && !migration" class="panel settings">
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
      <div v-show="!migration" class="operations row">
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
      <section v-show="!migration" class="panel result">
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
              {{ r.plan.nodes.map((k: string) => nameOf(String(k))).join('、') }} ·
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
              {{ nameOf(t.node) }} · {{ t.spans[0]?.[0] }} · {{ t.spans[0]?.[1] }} ms ·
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
                {{ nameOf(String(k)) }} · CPU {{ (v as any)[0] }}% · {{ (v as any)[1] }} MiB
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
  <div v-if="detail" class="veil" @click.self="detail = ''">
    <section class="panel modal inspector" role="dialog" aria-modal="true" :aria-label="nameOf(detail)">
      <div class="between">
        <h2>{{ nameOf(detail) }} · {{ tech[role(detail)] }}</h2>
        <button aria-label="关闭详情" @click="detail = ''"><X /></button>
      </div>
      <p>{{ nodeDetail(detail) }}</p>
      <p v-for="k in enabledOn(detail)" :key="k">
        <strong>{{ options[k][0] }}</strong> · {{ options[k][1] }}
      </p>
      <p v-if="shown.parents?.[detail]">跟随 {{ nameOf(shown.parents[detail]) }}</p>
      <p v-if="shown.weights?.[detail]">分流权重 {{ shown.weights[detail] }}</p>
      <p v-if="shown.groups?.[detail]">指定小组 {{ shown.groups[detail].join('、') }}</p>
      <h3>调用关系</h3>
      <p v-for="edge in shown.edges.filter((e) => e.split('-').includes(detail))" :key="edge">
        {{ edge.split('-').map(nameOf).join(' → ') }}
      </p>
    </section>
  </div>
  <div
    v-if="inspector && canEdit"
    class="veil"
    @click.self="inspector = ''"
    @keydown.esc.stop="inspector = ''"
  >
    <section class="panel modal inspector" role="dialog" aria-modal="true" :aria-label="nameOf(inspector)">
      <div class="between">
        <h2>{{ nameOf(inspector) }} · {{ tech[inspection] }}</h2>
        <button aria-label="关闭配置" @click="inspector = ''"><X /></button>
      </div>
      <div v-if="inspection === 'redis'" class="rolebox">
        <h3>本实例承担的用途</h3>
        <small>默认承担全部用途。同一用途的实例按数据键分担，勾选用途后仍需在下方启用优化。</small>
        <div class="row wrap">
          <label v-for="key in useKeys"
            ><input
              type="checkbox"
              :checked="uses.includes(key)"
              :disabled="edits > 0"
              @change="changeUse(key)"
            />{{ options[key][0] }}</label
          >
        </div>
      </div>
      <label v-if="inspection === 'replica'" class="rolebox"
        >跟随主库
        <select
          :value="draft.parents?.[inspector] || dbs[0]"
          @change="modify('parents', inspector, ($event.target as HTMLSelectElement).value)"
        >
          <option v-for="n in dbs" :value="n">{{ nameOf(n) }}</option>
        </select>
      </label>
      <template v-if="draft.advanced">
        <div class="rolebox">
          <h3>手动配置 · 当前实例</h3>
          <label v-if="inspection === 'api'"
            >负载均衡权重
            <input
              type="number"
              min="1"
              max="100"
              :value="draft.weights?.[inspector] || 1"
              @change="modify('weights', inspector, Number(($event.target as HTMLInputElement).value))"
            />
          </label>
          <label v-if="inspection === 'db'"
            >指定小组优先写入此库，其余按分片规则分配
            <input
              type="text"
              placeholder="组号用逗号分隔"
              :value="draft.groups?.[inspector]?.join(',')"
              @change="pinGroups(($event.target as HTMLInputElement).value)"
            />
          </label>
          <div v-if="targets.length" class="row wrap">
            <span>下游</span>
            <label v-for="n in targets"
              ><input
                type="checkbox"
                :disabled="edits > 0"
                :checked="draft.edges.includes(inspector + '-' + n)"
                @change="toggleEdge(n)"
              />{{ nameOf(n) }}</label
            >
          </div>
          <small>勾选或取消勾选下游即可调整连线。所有投票实例需要连接全部主库。</small>
        </div>
      </template>
      <h3>可用优化 <small>可多选 · 修改自动写入草稿</small></h3>
      <label class="optrow" v-for="k in availableOpts" :class="{ unavailable: disabled[k] }">
        <input
          type="checkbox"
          :disabled="edits > 0 || (!!disabled[k] && !draft.options.includes(k))"
          :checked="draft.options.includes(k)"
          @change="modify('option', k)"
        />
        <span
          ><strong>{{ options[k][0] }}</strong> <small>作用于{{ optScope[k] }}</small>
          <small>{{ options[k][1] }}</small
          ><small class="warn" v-if="disabled[k]">{{ disabled[k] }}</small></span
        >
      </label>
      <small v-if="!availableOpts.length">此组件没有可切换的优化。</small>
      <details>
        <summary>查看连接（{{ connections.length }}）</summary>
        <p v-for="e in connections">{{ e.split('-').map(nameOf).join(' → ') }}</p>
      </details>
      <div class="between">
        <small>{{ issue || '应用方案后生效' }}</small
        ><button class="primary" :disabled="edits > 0" @click="inspector = ''">完成</button>
      </div>
    </section>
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
            v-for="id in state.active?.nodes.filter((id: string) => !['load', 'lb'].includes(role(id)))"
            :value="id"
          >
            {{ nameOf(id) }}
          </option>
        </select>
        <div class="row wrap">
          <button @click="fault('pause')">暂停</button
          ><button v-if="['api', 'menu', 'worker'].includes(role(faultNode))" @click="fault('stop')">
            停机
          </button>
          <button v-if="faultNode.startsWith('api')" @click="fault('cpu')">限制 CPU</button
          ><button class="primary" @click="fault('recover')">恢复</button>
        </div>
        <p v-for="(v, k) in state.faults">{{ nameOf(String(k)) }} · {{ v }}</p></template
      >
    </section>
  </div>
  <div v-if="message" role="status" class="toast">{{ message }}</div>
</template>
