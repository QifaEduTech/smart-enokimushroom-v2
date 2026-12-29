<template><image class="app-icon" :src="source" :style="{ width: size + 'px', height: size + 'px' }" mode="aspectFit" aria-hidden="true" /></template>
<script setup>
import { computed } from 'vue'
const props = defineProps({ name: String, size: { type: Number, default: 20 }, color: { type: String, default: '#496056' } })
const paths = {
  grid:'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z',
  lock:'M5 10h14v11H5z M8 10V6a4 4 0 0 1 8 0v4 M12 14v3',
  eye:'M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12Z M15 12a3 3 0 1 1-6 0 3 3 0 0 1 6 0Z',
  'eye-off':'m3 3 18 18 M10 5a12 12 0 0 1 12 7 17 17 0 0 1-4 5 M6 6a19 19 0 0 0-4 6s4 7 10 7a12 12 0 0 0 4-1 M10 10a3 3 0 0 0 4 4',
  'arrow-right':'M4 12h16 M14 6l6 6-6 6',
  leaf:'M20 3C9 2 3 7 5 14c2 7 13 6 15-11Z M5 20 16 9 M10 14v-4',
  layers:'m12 3 10 5-10 5L2 8l10-5Z M2 12l10 5 10-5 M2 16l10 5 10-5',
  sliders:'M5 3v7m0 4v7M12 3v12m0 4v2M19 3v3m0 4v11 M2 10h6m1 5h6m1-9h6',
  scan:'M8 3H3v5m13-5h5v5M3 16v5h5m13-5v5h-5 M7 12h10 M12 7v10',
  book:'M12 5v16 M12 5C8 2 4 3 2 4v15c4-1 7-1 10 2 3-3 6-3 10-2V4c-4-1-7-1-10 1Z',
  chart:'M4 3v17h17 M8 15l4-5 4 2 5-7',
  user:'M16 7a4 4 0 1 1-8 0 4 4 0 0 1 8 0Z M4 21v-2a8 8 0 0 1 16 0v2',
  chevron:'m9 5 7 7-7 7', plus:'M12 5v14 M5 12h14', 'arrow-left':'m12 5-7 7 7 7 M5 12h15',
  refresh:'M20 8a8 8 0 1 0 0 8 M20 3v5h-5', close:'m6 6 12 12 M6 18 18 6', check:'m5 12 4 4L19 6',
  alert:'m12 3 10 18H2L12 3Z M12 9v5 M12 17h.01', clock:'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0Z M12 7v5l3 2',
  thermometer:'M9 14V5a3 3 0 0 1 6 0v9a5 5 0 1 1-6 0Z M12 8v9',
  droplet:'M12 2s-7 8-7 13a7 7 0 0 0 14 0c0-5-7-13-7-13Z M8 15a4 4 0 0 0 4 4',
  wind:'M3 8h12a3 3 0 1 0-3-3 M2 12h17a3 3 0 1 1-3 3 M4 16h5a3 3 0 1 1-3 3',
  sun:'M16 12a4 4 0 1 1-8 0 4 4 0 0 1 8 0Z M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1 1m12 12 1 1M5 19l1-1M18 6l1-1',
  file:'M14 2H5v20h14V7l-5-5Z M14 2v6h5 M8 12h8 M8 16h6',
  settings:'m9 3-1 3-3 1-2 4 2 2v4l4 3 3-1 3 1 4-3v-4l2-2-2-4-3-1-1-3H9Z M16 12a4 4 0 1 1-8 0 4 4 0 0 1 8 0Z',
  upload:'M12 16V3m-5 5 5-5 5 5 M4 16v5h16v-5', camera:'M8 5l2-3h4l2 3h5v16H3V5h5Z M16 12a4 4 0 1 1-8 0 4 4 0 0 1 8 0Z',
  play:'m8 4 12 8-12 8V4Z', search:'M17 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0Z m-2 5 6 6',
  more:'M5 12h.01M12 12h.01M19 12h.01',logout:'M9 3H3v18h6 M14 7l5 5-5 5 M8 12h12',server:'M3 3h18v7H3z M3 14h18v7H3z M7 6h.01M7 17h.01',
  download:'M12 3v13m-5-5 5 5 5-5 M4 17v4h16v-4',send:'m22 2-7 20-4-9-9-4L22 2Z M11 13 22 2'
}
const source = computed(() => 'data:image/svg+xml;charset=UTF-8,' + encodeURIComponent(`<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="${props.color}" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="${paths[props.name] || paths.grid}"/></svg>`))
</script>
<style scoped>.app-icon{display:inline-block;flex-shrink:0;vertical-align:middle}</style>
