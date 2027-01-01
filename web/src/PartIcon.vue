<script setup lang="ts">
defineProps<{ kind: string }>()
</script>
<template>
  <svg
    class="part-art"
    viewBox="0 0 88 54"
    fill="none"
    stroke="currentColor"
    stroke-width="1.8"
    stroke-linejoin="round"
    stroke-linecap="round"
    aria-hidden="true"
  >
    <g v-if="kind === 'load'">
      <g v-for="(row, r) in [3, 4, 5]" :key="r">
        <g
          v-for="i in row"
          :key="i"
          :transform="'translate(' + (44 + (i - (row + 1) / 2) * 16) + ' ' + (8 + r * 15) + ')'"
        >
          <circle r="3.6" />
          <path d="M-6 10a6 5 0 0 1 12 0" />
        </g>
      </g>
    </g>
    <g v-else-if="kind === 'lb'">
      <path d="M44 2 67 14V40L44 52 21 40V14Z" fill="currentColor" fill-opacity=".08" />
      <path
        d="M29 27H58m-5-4 5 4-5 4M36 27Q42 16 48 16H55l-4-4m4 4-4 4M36 27Q42 38 48 38H55l-4-4m4 4-4 4"
      />
    </g>
    <g v-else-if="['api', 'worker'].includes(kind)">
      <g
        v-for="i in kind === 'api' ? 1 : 2"
        :key="i"
        :transform="
          kind === 'api' ? 'translate(18 2)' : 'translate(' + (i === 1 ? 2 : 46) + ' 8) scale(.76)'
        "
      >
        <rect width="52" height="50" rx="5" />
        <g v-for="j in 3" :key="j" :transform="'translate(5 ' + (5 + (j - 1) * 14.5) + ')'">
          <rect width="42" height="11" rx="2" stroke-opacity=".65" />
          <path d="M6 5.5h9m15-1v2m5-2v2" />
          <circle cx="23" cy="5.5" r="1" stroke="#66e5b0" />
        </g>
      </g>
    </g>
    <g v-else-if="kind === 'queue'">
      <rect x="2" y="11" width="84" height="32" rx="6" />
      <g v-for="i in 3" :key="i" :transform="'translate(' + (8 + (i - 1) * 26) + ' 19)'">
        <rect width="20" height="16" rx="2" />
        <path d="m1 2 9 7 9-7" />
      </g>
    </g>
    <g v-else-if="kind === 'menu'">
      <rect x="9" y="6" width="70" height="42" rx="5" />
      <circle cx="31" cy="27" r="10" />
      <circle cx="31" cy="27" r="6" />
      <path d="M16 17v6h3v-6m-1.5 6v14M49 17h22M49 27h16M49 37h19" />
    </g>
    <g v-else-if="kind === 'store'">
      <path d="M27 7h47v32M20 12h48v32" />
      <rect x="13" y="17" width="49" height="32" rx="3" />
      <circle cx="26" cy="26" r="4" />
      <path d="m14 45 15-11 8 6 10-13 14 15" />
    </g>
    <g v-else>
      <ellipse cx="44" cy="10" rx="25" ry="7" />
      <path d="M19 10v33a25 7 0 0 0 50 0V10" />
      <path v-if="kind === 'redis'" d="M46 20 36 34h7l-2 9 11-15h-8Z" fill="currentColor" />
      <path v-else d="M19 21a25 7 0 0 0 50 0M19 32a25 7 0 0 0 50 0" />
    </g>
  </svg>
</template>
