<script setup lang="ts">
import PartIcon from './PartIcon.vue'
import { kind, type overview } from './overview'
const props = defineProps<{
  model: ReturnType<typeof overview>
  name: (id: string) => string
  duty: (id: string) => string
  changed: (id: string) => boolean
  faults: Record<string, unknown>
  selected: string
  editable: boolean
  rates: Record<string, number | null>
  live: boolean
}>()
defineEmits<{ open: [id: string] }>()
function status(ids: string[]) {
  const broken = ids.some((e) => e.split('-').some((n) => props.faults[n]))
  const active = props.live && ids.some((e) => (props.rates[e] ?? 0) > 0)
  return { broken, active }
}
function subtitle(id: string) {
  if (kind(id) === 'replica') return props.model.orphans.includes(id) ? '待指定主库' : '只读查询'
  if (kind(id) === 'db')
    return props.model.rows.find((row) => row.id === id)?.readers.length ? '写入与回读' : '承担读写'
  return props.duty(id)
}
</script>
<template>
  <div class="overview" :style="{ width: model.width + 'px', height: model.height + 'px' }">
    <svg :width="model.width" :height="model.height">
      <g v-for="(f, i) in model.frames" :key="i">
        <rect
          :x="f.x"
          :y="f.y"
          :width="f.w"
          :height="f.h"
          rx="15"
          :fill="f.color"
          fill-opacity=".035"
          :stroke="f.color"
          stroke-opacity=".35"
        />
        <text
          v-if="f.title"
          :x="f.x + f.w / 2"
          :y="f.y + 30"
          fill="#ebf2fc"
          font-size="21"
          font-weight="600"
        >
          {{ f.title }}
        </text>
      </g>
      <g
        v-for="(l, i) in model.lines"
        :key="i"
        :style="{ color: status(l.edges).broken ? '#ff7684' : l.color }"
      >
        <defs>
          <marker
            :id="'tip' + i"
            markerUnits="userSpaceOnUse"
            markerWidth="14"
            markerHeight="14"
            refX="13"
            refY="7"
            orient="auto"
          >
            <path d="M0 0L14 7L0 14Z" :fill="status(l.edges).broken ? '#ff7684' : l.color" />
          </marker>
        </defs>
        <path
          :d="l.d"
          fill="none"
          stroke="currentColor"
          :stroke-dasharray="l.copy ? '6 5' : undefined"
          :stroke-width="l.copy ? 2 : 3"
          :marker-end="'url(#tip' + i + ')'"
          stroke-linejoin="round"
          :class="l.copy ? 'copy' : 'call'"
        >
          <title>
            {{
              l.copy
                ? '主库复制到只读副本'
                : l.edges.map((e) => e.split('-').map(name).join(' → ')).join('\n')
            }}
          </title>
        </path>
        <circle v-if="status(l.edges).active" r="5" fill="currentColor" stroke="white">
          <animateMotion :path="l.d" dur="1.8s" repeatCount="indefinite" />
        </circle>
      </g>
      <text
        v-for="l in model.labels"
        :x="l.x"
        :y="l.y"
        :fill="l.color"
        font-size="17"
        font-weight="600"
        stroke="#141c25"
        stroke-width="7"
        paint-order="stroke"
      >
        {{ l.text }}
      </text>
    </svg>
    <button
      v-for="(n, id) in model.nodes"
      :key="id"
      :class="[
        'unit',
        'nodrag',
        kind(id),
        { fault: faults[id], fresh: changed(id), picked: editable && id === selected },
      ]"
      :style="{
        left: n.x + 'px',
        top: n.y + 'px',
        width: n.w + 'px',
        height: n.h + 'px',
        '--tone': n.color,
      }"
      :aria-label="(editable ? '配置' : '查看') + name(id)"
      @click.stop="$emit('open', id)"
    >
      <PartIcon :kind="kind(id)" /><span
        ><b>{{ name(id).replace('主数据库', '主库') }}</b
        ><small>{{ subtitle(id) }}</small></span
      >
      <em v-if="faults[id] || changed(id)">{{ faults[id] ? '故障' : '改动' }}</em>
    </button>
  </div>
</template>
<style scoped>
.overview {
  position: relative;
  cursor: grab;
}
.overview text {
  text-anchor: middle;
}
.unit {
  position: absolute;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 7px;
  background: color-mix(in srgb, var(--tone) 6%, #121a24);
  border: 1.5px solid color-mix(in srgb, var(--tone) 48%, #121a24);
  border-radius: 13px;
  padding: 4px;
  color: #eff5ff;
}
.unit:hover,
.unit.picked {
  border-color: var(--tone);
  background: #223041;
}
.unit .part-art {
  height: 54px;
  width: 72px;
  color: var(--tone);
}
.unit b,
.unit small {
  display: block;
}
.unit b {
  font-size: 19px;
}
.unit small {
  font-size: 16px;
  line-height: 1.2;
  margin-top: 5px;
  color: #c4d2e2;
  white-space: pre-line;
}
.unit.load,
.unit.lb,
.unit.db,
.unit.replica {
  flex-direction: column;
  gap: 1px;
}
.unit.load .part-art,
.unit.lb .part-art {
  width: 104px;
  height: 73px;
}
.unit.db,
.unit.replica {
  background: transparent;
  border: 0;
  color: var(--tone);
}
.unit.db:hover,
.unit.replica:hover,
.unit.picked {
  box-shadow: inset 0 0 0 2px var(--tone);
}
.unit.replica .part-art {
  height: 44px;
}
.unit.redis .part-art {
  width: 54px;
}
.unit.redis small {
  font-size: 15px;
}
.unit.db .part-art {
  height: 61px;
  width: 95px;
}
.unit em {
  position: absolute;
  top: -8px;
  right: 0;
  font: 600 14px 'Microsoft YaHei';
  background: #146c58;
  color: white;
  padding: 2px 6px;
  border-radius: 5px;
}
.unit.fresh {
  box-shadow: inset 0 0 0 2px #5ad9ae;
}
.unit.fault {
  box-shadow: inset 0 0 0 2px #fa7182;
}
.unit.fault em {
  background: #bd384c;
}
</style>
