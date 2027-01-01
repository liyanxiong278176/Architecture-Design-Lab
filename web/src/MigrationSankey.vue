<script setup lang="ts">
import { ref, onMounted, onUnmounted, watch } from 'vue'
import { init, use, type ECharts } from 'echarts/core'
import { SankeyChart } from 'echarts/charts'
import { TooltipComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
use([SankeyChart, TooltipComponent, CanvasRenderer])
const props = defineProps<{ flows: { src: number; dst: number; count: number; done: number }[] }>()
const emit = defineEmits<{ inspect: [key: string] }>()
const el = ref<HTMLDivElement>()
let chart: ECharts | undefined
const observer = new ResizeObserver(() => chart?.resize())
function draw() {
  const links = props.flows.map((f) => ({
    source: '原片 ' + f.src,
    target: '目标片 ' + f.dst,
    value: f.count,
    key: f.src + '-' + f.dst,
    lineStyle: { color: f.src === f.dst ? '#53d3b4' : '#fa8182', opacity: 0.55 },
  }))
  const nodes = [...new Set(links.flatMap((l) => [l.source, l.target]))].sort().map((name) => ({
    name,
    label: { position: name.startsWith('原') ? 'left' : 'right' },
    itemStyle: { color: '#89baff' },
  }))
  chart?.setOption({
    animation: false,
    tooltip: { trigger: 'item', renderMode: 'richText' },
    series: [
      {
        type: 'sankey',
        left: 62,
        right: 80,
        top: 8,
        bottom: 10,
        nodeWidth: 12,
        nodeGap: 13,
        draggable: false,
        layoutIterations: 0,
        emphasis: { focus: 'adjacency' },
        label: { color: '#dae8fc' },
        data: nodes,
        links,
      },
    ],
  })
}
onMounted(() => {
  chart = init(el.value!)
  chart.on('click', (p) => {
    if (p.dataType === 'edge') emit('inspect', (p.data as { key: string }).key)
  })
  observer.observe(el.value!)
  draw()
})
watch(() => props.flows, draw)
onUnmounted(() => {
  observer.disconnect()
  chart?.dispose()
})
</script>
<template>
  <small>按目标归属展示全部投票 · 绿色保留，红色迁移 · 点击流向查看小组</small>
  <div ref="el" style="height: 190px" />
</template>
