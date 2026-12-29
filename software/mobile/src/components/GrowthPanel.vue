<script setup>
import { computed, onMounted, onBeforeUnmount, reactive, ref } from 'vue'
import { request } from '../services/api.js'
import { metric, timeLabel, errorMessage, sourceLabel } from '../utils/format.mjs'
import AppIcon from './AppIcon.vue'
import SectionTabs from './SectionTabs.vue'
const section = ref('history'), page = ref(1), expandedRecord = ref(null), showRateInfo = ref(false)
const pageCount = computed(() => Math.max(1, Math.ceil(items.value.length / 4)))
const currentPage = computed(() => Math.min(page.value, pageCount.value))
const visibleItems = computed(() => items.value.slice((currentPage.value - 1) * 4, currentPage.value * 4))
const props = defineProps({ batchId: [Number, String], overview: Object, isAdmin: Boolean })
const emit = defineEmits(['refresh', 'unauthorized'])
const loading = ref(false), busy = ref(false), error = ref(''), success = ref(''), result = ref(null)
const form = reactive({ stage: props.overview?.batch?.stage || '', height_mm: '', count: '', method: '人工观察', note: '' })
const items = computed(() => result.value?.items || [])
let alive = true
onBeforeUnmount(() => { alive = false })
function fail(e) {
  if (e?.status === 401 || e?.statusCode === 401) emit('unauthorized')
  if (alive) error.value = e?.message || errorMessage(e)
}
async function load() {
  if (!props.batchId || loading.value) return
  loading.value = true; error.value = ''
  try { const data = await request(`/api/batches/${props.batchId}/growth`); if (alive) result.value = data }
  catch (e) { fail(e) } finally { if (alive) loading.value = false }
}
function optionalNumber(raw, label, max, integer = false) {
  const text = String(raw).trim()
  if (!text) return null
  if (!/^(?:\d+(?:\.\d*)?|\.\d+)$/.test(text)) throw new Error(`${label}请填写非负${integer ? '整数' : '数值'}`)
  const value = Number(text)
  if (!Number.isFinite(value) || value < 0 || value > max || (integer && !Number.isInteger(value))) throw new Error(`${label}须在0至${max}之间${integer ? '且为整数' : ''}`)
  return value
}
async function save() {
  if (busy.value || loading.value || !props.batchId) return
  busy.value = true; error.value = ''; success.value = ''
  try {
    const data = { stage: form.stage.trim(), method: form.method.trim(), note: form.note.trim(), height_mm: optionalNumber(form.height_mm, '高度', 1000), count: optionalNumber(form.count, '数量', 100000, true) }
    if (!data.stage || data.stage.length > 40) throw new Error('生长阶段必填，最多40字')
    if (!data.method || data.method.length > 200) throw new Error('测量方法必填，最多200字')
    if (!data.note || data.note.length > 2000) throw new Error('观察备注必填，最多2000字，不可只填空格')
    if (data.stage !== props.overview?.batch?.stage) {
      const confirmed = await new Promise(resolve => uni.showModal({ title: '确认生长阶段变更', content: '本次记录将更新当前批次阶段，并作废已下发的旧控制指令。是否继续？', success: r => resolve(r.confirm === true), fail: () => resolve(false) }))
      if (!confirmed) return
    }
    if (!alive) return
    await request(`/api/batches/${props.batchId}/growth`, { method: 'POST', data })
    if (alive) { success.value = '观察已保存。输入内容已保留；请勿重复提交同一观察。'; await load() }
    emit('refresh')
  } catch (e) { fail(e) } finally { if (alive) busy.value = false }
}
onMounted(load)
</script>

<template>
  <view class="panel stack growth-workspace">
    <view class="workspace-toolbar"><text class="small muted">{{ section === 'history' ? `${items.length} 条人工观察` : '记录本次真实观察' }}</text><view class="toolbar-actions"><button v-if="section === 'history'" class="secondary icon-button" aria-label="刷新记录" :disabled="loading || busy || !batchId" :loading="loading" @click="load"><AppIcon name="refresh" :size="18" /></button><button v-if="section === 'history'" class="primary compact-button" :disabled="!batchId || busy" @click="section = 'form'"><AppIcon name="plus" :size="18" />新增记录</button><button v-else class="secondary compact-button" :disabled="busy" @click="section = 'history'"><AppIcon name="arrow-left" :size="18" />返回历史</button></view></view>
    <SectionTabs v-if="batchId" v-model="section" :items="[{value:'history',label:'观察历史'},{value:'form',label:'新增观察'}]" />
    <text v-if="error" class="notice error">{{ error }}</text><text v-if="success" class="notice success">{{ success }}</text>
    <text v-if="!batchId" class="empty">请先选择一个批次。</text>
    <template v-else-if="section === 'history'">
      <view class="card rate-card"><view class="rate-line"><view class="rate-heading"><view class="rate-icon"><AppIcon name="chart" :size="20" /></view><view class="rate-copy"><text class="field-label">人工高度变化</text><text class="rate-value">{{ metric(result?.observed_height_change_mm_per_day, ' mm/天') }}</text></view></view><button class="text-button" @click="showRateInfo = !showRateInfo">{{ showRateInfo ? '收起' : '说明' }}</button></view><text v-if="result?.observed_height_change_mm_per_day == null" class="small muted">需至少两次高度测量且间隔达到计算要求。</text><view v-if="showRateInfo" class="rate-detail"><text class="small muted">{{ result?.note || '仅比较相同方法和尺度的人工测量，不是生长预测。' }}</text><text class="small muted">未训练成熟度或采收模型，不预测日期或产量。</text></view></view>
      <view class="section-head history-heading"><text class="section-title">最近观察</text><text class="small muted">每页 4 条</text></view>
      <text v-if="loading" class="small muted">正在读取记录…</text>
      <view v-else-if="!items.length" class="card empty-state"><AppIcon name="leaf" :size="26" /><text>暂无观察记录</text><text class="small muted">可添加生长阶段、高度、数量及观察备注。</text><button class="primary" @click="section = 'form'">新增观察记录</button></view>
      <view v-for="row in visibleItems" :key="row.id" class="card observation-card">
        <button class="record-toggle" :aria-expanded="expandedRecord === row.id" @click="expandedRecord = expandedRecord === row.id ? null : row.id"><view class="record-summary"><view class="record-heading"><text class="stage-chip">{{ row.stage }}</text><text class="small muted">{{ timeLabel(row.at) }}</text></view><view class="measurement-row"><text>高度 <text class="measurement-value">{{ metric(row.height_mm, ' mm') }}</text></text><text>数量 <text class="measurement-value">{{ metric(row.count) }}</text></text></view></view><AppIcon :name="expandedRecord === row.id ? 'close' : 'chevron'" :size="16" /></button>
        <view v-if="expandedRecord === row.id" class="record-detail"><text class="small muted">{{ row.method }} · {{ sourceLabel(row.source) }} · {{ row.actor || '未记录人员' }}</text><text class="observation-note">{{ row.note }}</text></view>
      </view>
      <view v-if="pageCount > 1" class="pagination"><button class="secondary" :disabled="currentPage <= 1" @click="page = currentPage - 1; expandedRecord = null">上一页</button><text class="small muted">{{ currentPage }} / {{ pageCount }}</text><button class="secondary" :disabled="currentPage >= pageCount" @click="page = currentPage + 1; expandedRecord = null">下一页</button></view>
    </template>
    <view v-else-if="section === 'form'" class="card stack">
      <text class="section-title">本次观察</text>
      <view class="field"><text class="field-label">生长阶段 · 必填</text><input v-model="form.stage" class="input" maxlength="40" placeholder="最多40字" /></view>
      <view class="form-grid"><view class="field"><text class="field-label">高度（mm）</text><input v-model="form.height_mm" class="input" type="digit" maxlength="20" placeholder="可空，0–1000" /></view><view class="field"><text class="field-label">数量（整数）</text><input v-model="form.count" class="input" type="number" maxlength="12" placeholder="可空，0–100000" /></view></view>
      <text class="small muted">未测量请留空；0 代表实际测得为零。</text>
      <view class="field"><text class="field-label">测量方法 · 必填</text><input v-model="form.method" class="input" maxlength="200" placeholder="如标尺测量，最多200字" /></view>
      <view class="field"><view class="field-heading"><text class="field-label">观察备注 · 必填</text><text class="small muted">{{ form.note.length }}/2000</text></view><textarea v-model="form.note" class="textarea" maxlength="2000" auto-height placeholder="记录观察事实、测量位置与依据" /></view>
      <text class="warning small">阶段变更会更新批次并作废旧指令，保存前需确认。</text>
      <button class="primary" :disabled="busy || loading || !form.stage.trim() || !form.method.trim() || !form.note.trim()" :loading="busy" @click="save">保存观察</button>
      <text class="small muted">保存后保留草稿，请勿重复提交同一次观察。</text>
    </view>
  </view>
</template>

<style scoped>
.growth-workspace { gap: 12px; color: #172a24; }
.stack, .field, .record-summary, .rate-copy, .card { min-width: 0; }
text { overflow-wrap: anywhere; }
button { max-width: 100%; min-height: 40px; margin: 0; }
.workspace-toolbar, .toolbar-actions, .rate-line, .rate-heading, .record-heading, .field-heading, .pagination { display: flex; align-items: center; justify-content: space-between; gap: 10px; min-width: 0; }
.toolbar-actions { flex-shrink: 0; }
.compact-button, .icon-button { display: flex; align-items: center; justify-content: center; gap: 6px; font-size: 12px; padding: 0 12px; }
.icon-button { width: 40px; padding: 0; }
.card { padding: 14px; border-radius: 16px; border: 1px solid #e5ebe7; background: #fff; box-shadow: none; }
.rate-card { display: flex; flex-direction: column; gap: 6px; }
.rate-heading { justify-content: flex-start; }
.rate-icon { display: flex; align-items: center; justify-content: center; height: 38px; width: 38px; flex-shrink: 0; color: #132d25; background: #eaf5e0; border-radius: 12px; }
.rate-copy { display: flex; flex-direction: column; gap: 3px; }
.rate-value { color: #132d25; font-size: 20px; font-weight: 650; line-height: 1.3; }
.rate-detail, .record-detail { display: flex; flex-direction: column; gap: 8px; border-top: 1px solid #eef1ef; padding-top: 10px; }
.history-heading { min-height: 24px; }
.observation-card { padding: 0 14px; }
.record-toggle { width: 100%; display: flex; align-items: center; justify-content: space-between; gap: 8px; padding: 12px 0; text-align: left; color: #172a24; background: transparent; border: 0; border-radius: 0; line-height: 1.5; }
.record-toggle::after { border: 0; }
.record-summary { display: flex; flex: 1; flex-direction: column; gap: 8px; }
.stage-chip { font-size: 11px; color: #325b39; background: #edf5e8; padding: 3px 7px; border-radius: 6px; }
.record-heading { align-items: flex-start; gap: 8px; }
.record-heading .muted { font-size: 10px; text-align: right; }
.measurement-row { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; color: #7e8b85; font-size: 11px; }
.measurement-value { font-size: 13px; color: #172a24; font-weight: 600; }
.record-detail { padding-bottom: 14px; }
.observation-note { font-size: 13px; line-height: 1.65; white-space: pre-wrap; }
.form-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; }
.input, .textarea { width: 100%; min-height: 44px; box-sizing: border-box; font-size: 13px; }
.textarea { min-height: 96px; }
.empty-state { display: flex; flex-direction: column; align-items: center; gap: 12px; color: #7e8b85; font-size: 13px; text-align: center; padding: 22px 14px; }
.empty-state button { width: 100%; }
.pagination { justify-content: center; }
.pagination button { padding: 0 12px; font-size: 12px; }
@media (max-width: 350px) { .toolbar-actions { gap: 6px; } .compact-button { padding: 0 9px; } .workspace-toolbar > text { font-size: 11px; } }
</style>
