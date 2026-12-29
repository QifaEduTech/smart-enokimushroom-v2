<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { request } from '../services/api.js'
import { metric, sourceLabel, timeLabel } from '../utils/format.mjs'
import AppIcon from './AppIcon.vue'
import SectionTabs from './SectionTabs.vue'

const props = defineProps({ batchId: [Number, String], initialSection: String })
const emit = defineEmits(['unauthorized', 'select-batch'])
const section = ref(props.initialSection || 'overview')
const sections = [{ value: 'overview', label: '总览' }, { value: 'environment', label: '环境' }, { value: 'disease', label: '病害' }, { value: 'devices', label: '设备' }, { value: 'growth', label: '生长' }]
const loading = ref(false), error = ref('')
const summary = ref(null), environment = ref(null), disease = ref(null), devices = ref(null), growth = ref(null)
const onlyBatch = ref(true), metricKey = ref('co2'), page = ref(1)
const start = ref(''), end = ref('')
const metrics = [{ key: 'temperature', label: '温度', unit: '℃' }, { key: 'humidity', label: '湿度', unit: '%RH' }, { key: 'co2', label: 'CO₂', unit: 'ppm' }, { key: 'lux', label: '光照', unit: 'Lux' }]
const diseaseRows = computed(() => Object.entries(disease.value?.by_disease || {}).map(([name, value]) => ({ name, value })))
const riskRows = computed(() => Object.entries(disease.value?.by_risk || {}).map(([name, value]) => ({ name, value })))
const stageRows = computed(() => Object.entries(growth.value?.by_stage || {}).map(([stage, value]) => ({ stage, ...value })))
const dayRows = computed(() => environment.value?.days || [])
const dayPageCount = computed(() => Math.max(1, Math.ceil(dayRows.value.length / 3)))
const visibleDays = computed(() => dayRows.value.slice((Math.min(page.value, dayPageCount.value) - 1) * 3, Math.min(page.value, dayPageCount.value) * 3))
const trend = computed(() => dayRows.value.map(day => ({ date: day.date, value: day[metricKey.value]?.avg })))
const trendMax = computed(() => Math.max(1, ...trend.value.map(item => Number(item.value) || 0)))
function fail(e) { if (e?.status === 401) emit('unauthorized'); else error.value = e?.message || '读取失败' }
function query(withBatch = false) {
  const params = new URLSearchParams()
  if (start.value) params.set('start', start.value)
  if (end.value) params.set('end', end.value)
  if (withBatch && onlyBatch.value && props.batchId) params.set('batch_id', String(props.batchId))
  return params.toString()
}
async function load() {
  if (loading.value) return
  loading.value = true; error.value = ''
  try {
    if (section.value === 'overview') summary.value = await request('/api/stats/summary')
    else if (section.value === 'environment') environment.value = await request(`/api/stats/environment?${query(true)}`)
    else if (section.value === 'disease') disease.value = await request(`/api/stats/disease?${query(true)}`)
    else if (section.value === 'devices') devices.value = await request(`/api/stats/devices?${query(false)}`)
    else growth.value = await request(`/api/stats/growth?${query(false)}`)
  } catch (e) { fail(e) } finally { loading.value = false }
}
watch(section, () => { page.value = 1; load() })
watch(() => props.initialSection, value => { if (sections.some(item => item.value === value)) section.value = value })
onMounted(load)
</script>

<template>
  <view class="panel insights">
    <SectionTabs v-model="section" :items="sections" />
    <view class="toolbar"><text class="muted small">{{ loading ? '正在读取统计…' : '统计来自业务记录，演示来源单独标记' }}</text><button class="secondary compact" :disabled="loading" @click="load">刷新</button></view>
    <text v-if="error" class="notice error">{{ error }}</text>

    <template v-if="section === 'overview'">
      <view class="metric-grid">
        <view v-for="item in [{label:'进行中批次',value:summary?.batches?.active,total:summary?.batches?.total},{label:'在线设备',value:summary?.devices?.online,total:summary?.devices?.total},{label:'待处理告警',value:summary?.alarms_open},{label:'24h病害事件',value:summary?.disease_today?.total}]" :key="item.label" class="metric-card"><text class="muted small">{{ item.label }}</text><text class="metric-value">{{ item.value ?? '—' }}<text v-if="item.total != null" class="metric-unit"> / {{ item.total }}</text></text></view>
      </view>
      <view class="card stack"><view class="section-head"><text class="section-title">各菌房最近采样</text><text class="pill">大屏数据</text></view><text v-if="!summary?.latest?.length" class="empty">暂无有效批次采样</text><button v-for="row in summary.latest" :key="row.batch_id" class="latest-room" @click="emit('select-batch', row.batch_id)"><view><text class="list-title">{{ row.room }} · {{ row.batch }}</text><text class="muted small">{{ timeLabel(row.at) }} · {{ row.quality }}</text></view><view class="reading-grid"><text>温 {{ metric(row.reading.temperature) }}℃</text><text>湿 {{ metric(row.reading.humidity) }}%</text><text>CO₂ {{ metric(row.reading.co2) }}</text><text>光 {{ metric(row.reading.lux) }}</text></view></button></view>
      <view class="card stack"><text class="section-title">风险与来源</text><text class="muted small">待处理告警 {{ summary?.alarms_open ?? '—' }} 条；24小时病害事件 {{ summary?.disease_today?.total ?? '—' }} 条，其中演示 {{ summary?.disease_today?.demo ?? '—' }} 条。</text><text class="muted small">设备在线 {{ summary?.devices?.online ?? '—' }}/{{ summary?.devices?.total ?? '—' }}。数据均为平台记录，不替代实物验收。</text></view>
    </template>

    <template v-else>
      <view class="card stack filter-card">
        <view class="form-grid"><view class="field"><text class="field-label">开始日期</text><input v-model="start" class="input" type="date" /></view><view class="field"><text class="field-label">结束日期</text><input v-model="end" class="input" type="date" /></view></view>
        <view v-if="['environment','disease'].includes(section)" class="row"><text class="small muted">仅当前批次</text><button :class="onlyBatch?'primary':'secondary'" @click="onlyBatch=!onlyBatch">{{ onlyBatch?'是':'否'}}</button></view>
        <button class="primary" :disabled="loading" @click="load">查询统计</button>
      </view>

      <template v-if="section === 'environment'">
        <view class="card stack"><view class="section-head"><text class="section-title">环境日均趋势</text><text class="muted small">有效样本 {{ environment?.valid_samples ?? '—' }}</text></view><view class="metric-switch"><button v-for="m in metrics" :key="m.key" :class="{active:metricKey===m.key}" @click="metricKey=m.key">{{ m.label }}</button></view><view class="trend-bars"><view v-for="item in trend" :key="item.date" class="trend-col"><view class="trend-bar" :style="{height:`${Math.max(4, Number(item.value||0)/trendMax*72)}px`}" /><text>{{ item.date.slice(5) }}</text></view></view></view>
        <view v-for="day in visibleDays" :key="day.date" class="card stack"><text class="section-title">{{ day.date }}</text><view class="reading-grid"><text v-for="m in metrics" :key="m.key">{{ m.label }} {{ metric(day[m.key]?.min) }}~{{ metric(day[m.key]?.max) }} {{ m.unit }} · 均 {{ metric(day[m.key]?.avg) }}</text></view></view>
        <view v-if="dayPageCount>1" class="pagination"><button class="secondary" :disabled="page<=1" @click="page--">上一页</button><text>{{ Math.min(page,dayPageCount) }}/{{ dayPageCount }}</text><button class="secondary" :disabled="page>=dayPageCount" @click="page++">下一页</button></view>
      </template>

      <template v-else-if="section === 'disease'">
        <view class="metric-grid"><view class="metric-card"><text class="muted small">事件总数</text><text class="metric-value">{{ disease?.total ?? '—' }}</text></view><view class="metric-card"><text class="muted small">演示来源</text><text class="metric-value">{{ disease?.demo_count ?? 0 }}</text></view></view>
        <view class="card stack"><text class="section-title">类别分布</text><text v-if="!diseaseRows.length" class="empty">暂无病害事件</text><view v-for="row in diseaseRows" :key="row.name" class="bar-row"><text>{{ row.name }}</text><view class="bar-track"><view class="bar-fill" :style="{width:`${row.value/Math.max(1,...diseaseRows.map(x=>x.value))*100}%`}" /></view><text>{{ row.value }}</text></view></view>
        <view class="card stack"><text class="section-title">风险分布</text><view class="chips"><text v-for="row in riskRows" :key="row.name" class="pill">{{ row.name }} {{ row.value }}</text></view><text class="muted small">最近 {{ disease?.recent?.length||0 }} 条事件已在巡检页提供详情与复核。</text></view>
      </template>

      <template v-else-if="section === 'devices'">
        <view class="card stack"><text class="section-title">设备使用</text><text class="muted small">在线 {{ devices?.devices_online ?? '—' }}/{{ devices?.devices_total ?? '—' }} · 软件链路耗时不等于硬件实际运行时间。</text><view v-for="row in devices?.devices||[]" :key="row.device" class="device-stat"><view class="row"><text class="list-title">{{ row.device }}</text><text class="pill">{{ row.command_count }} 次</text></view><view class="bar-track"><view class="bar-fill" :style="{width:`${row.command_count/Math.max(1,...(devices?.devices||[]).map(x=>x.command_count))*100}%`}" /></view><text class="muted small">成功 {{ row.succeeded }} · 失败 {{ row.failed }} · 超时 {{ row.timed_out }} · 取消 {{ row.cancelled }} · 平均链路 {{ row.avg_software_link_seconds ?? '—' }}s</text></view></view>
      </template>

      <template v-else>
        <view class="card stack"><text class="section-title">生长日志</text><text class="muted small">观察记录 {{ growth?.total_records ?? '—' }} 条 · 不做成熟度或采收预测。</text><view v-for="row in stageRows" :key="row.stage" class="device-stat"><view class="row"><text class="list-title">{{ row.stage }}</text><text class="pill">{{ row.records }} 条</text></view><text class="muted small">已测高度 {{ row.measured }} 条 · 最新 {{ row.latest_height_mm ?? '—' }}mm</text></view></view>
        <view class="card stack"><text class="section-title">批次清单</text><button v-for="row in (growth?.batches||[]).slice(0,8)" :key="row.id" class="latest-room" @click="emit('select-batch',row.id)"><view><text class="list-title">{{ row.code }}</text><text class="muted small">{{ row.name }} · {{ row.stage }}{{ row.archived?' · 已归档':'' }}</text></view><AppIcon name="chevron" :size="16" /></button></view>
      </template>
    </template>
  </view>
</template>

<style scoped>
.insights{gap:12px}.toolbar,.section-head,.row,.bar-row{display:flex;align-items:center;justify-content:space-between;gap:10px}.compact{min-height:36px;padding:6px 12px;font-size:12px}.metric-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}.metric-card{background:#fff;border:1px solid #e5ebe7;border-radius:14px;padding:14px;display:flex;flex-direction:column;gap:7px}.metric-value{font-size:26px;font-weight:700;color:#254b3c}.metric-unit{font-size:12px;color:#829088;font-weight:400}.card{background:#fff;border:1px solid #e5ebe7;border-radius:15px;padding:14px}.stack{display:flex;flex-direction:column;gap:10px}.section-title{font-size:15px;font-weight:650;color:#294432}.latest-room{display:flex;align-items:center;justify-content:space-between;gap:10px;width:100%;background:transparent;text-align:left;padding:11px 0;border-top:1px solid #edf1ed}.latest-room>view{min-width:0}.list-title{display:block;font-size:13px;font-weight:600;color:#36523c}.reading-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:5px 10px;margin-top:7px;font-size:12px;color:#607567}.filter-card .form-grid{width:100%}.metric-switch,.chips{display:flex;gap:6px;flex-wrap:wrap}.metric-switch button{background:#eef3ef;color:#607567;padding:7px 12px;font-size:12px}.metric-switch .active{background:#254b3c;color:#fff}.trend-bars{height:112px;display:flex;align-items:flex-end;gap:6px;overflow-x:auto;padding-top:8px}.trend-col{min-width:28px;flex:1;display:flex;flex-direction:column;align-items:center;gap:5px;font-size:9px;color:#849289}.trend-bar{width:100%;max-width:26px;background:#77a184;border-radius:5px 5px 2px 2px}.bar-row{display:grid;grid-template-columns:90px minmax(0,1fr) 28px;font-size:12px}.bar-track{height:8px;background:#edf2ee;border-radius:6px;overflow:hidden}.bar-fill{height:100%;background:#5f8d70;border-radius:6px}.device-stat{display:flex;flex-direction:column;gap:7px;padding:10px 0;border-top:1px solid #edf1ed}.pagination{display:flex;align-items:center;justify-content:center;gap:14px;font-size:12px}.pagination button{padding:6px 12px;font-size:12px}
</style>
