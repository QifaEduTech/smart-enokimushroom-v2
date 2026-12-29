<script setup>
import { computed, onMounted, onBeforeUnmount, ref } from 'vue'
import { request, downloadFile } from '../services/api.js'
import { timeLabel, metric, sourceLabel, listOf, today } from '../utils/format.mjs'
import EvidenceAnswer from './EvidenceAnswer.vue'
import AppIcon from './AppIcon.vue'
import SectionTabs from './SectionTabs.vue'

const props = defineProps({ batchId: [Number, String], overview: Object, isAdmin: Boolean })
const emit = defineEmits(['refresh', 'unauthorized'])
const archive = ref(null), archiveLoaded = ref(false), loading = ref(false), loadError = ref('')
const date = ref(today()), period = ref('day'), generating = ref(false), generationError = ref('')
const exporting = ref(''), explaining = ref(null), operationErrors = ref({}), explanations = ref({})
const opened = ref({}), selectedKind = ref('event'), selectedRecord = ref(null)
const section = ref('reports'), view = ref('list'), reportId = ref(null)
const reportPage = ref(1), recordPage = ref(1), explanationOpen = ref(false), helpOpen = ref(false)
const sections = [{ value: 'reports', label: '报告' }, { value: 'archive', label: '档案' }]
let alive = true
onBeforeUnmount(() => { alive = false })
const archiveKinds = [
  { value: 'event', label: '批次事件' }, { value: 'growth', label: '生长观察' },
  { value: 'answer', label: '历史问答' }, { value: 'inference', label: '检测记录' }
]
const metricNames = { temperature: '温度（℃）', humidity: '湿度（%）', co2: 'CO₂（ppm）', lux: '光照（lux）' }
const countNames = { telemetry: '采样记录', alarm: '告警记录', command: '控制指令', inference: '检测记录' }
const reports = computed(() => listOf(archive.value?.report))
const records = computed(() => listOf(archive.value?.[selectedKind.value]))
const selectedKindIndex = computed(() => Math.max(0, archiveKinds.findIndex(item => item.value === selectedKind.value)))
const reportPages = computed(() => Math.max(1, Math.ceil(reports.value.length / 4)))
const recordPages = computed(() => Math.max(1, Math.ceil(records.value.length / 5)))
const currentReportPage = computed(() => Math.min(reportPage.value, reportPages.value))
const currentRecordPage = computed(() => Math.min(recordPage.value, recordPages.value))
const visibleReports = computed(() => reports.value.slice((currentReportPage.value - 1) * 4, currentReportPage.value * 4))
const visibleRecords = computed(() => records.value.slice((currentRecordPage.value - 1) * 5, currentRecordPage.value * 5))
const currentReport = computed(() => reports.value.find(item => item.id === reportId.value))
const currentRecord = computed(() => records.value.find(item => item.id === selectedRecord.value))
const fieldNames = { id: '记录编号', batch_id: '批次编号', kind: '类型', title: '标题', name: '名称', at: '记录时间', captured_at: '采集时间', observed_at: '观察时间', source: '来源', detail: '详情', stage: '阶段', height_mm: '高度（mm）', count: '数量', method: '测量方法', note: '备注', question: '问题', answer: '回答', mode: '模式', citations: '引用', warnings: '提示', text: '原文', chunk: '分段', model: '模型', model_version: '模型版本', status: '状态', risk_level: '人工风险等级' }
const recordFields = computed(() => {
  const rows = []
  function visit(value, path, key) {
    if (value !== null && typeof value === 'object') {
      const entries = Object.entries(value)
      if (!entries.length) rows.push({ path, value: Array.isArray(value) ? '空列表' : '空对象' })
      for (const [childKey, child] of entries) {
        const label = Array.isArray(value) ? `第${Number(childKey) + 1}项` : fieldNames[childKey] || childKey
        visit(child, path ? `${path} / ${label}` : label, childKey)
      }
    } else {
      const displayed = value == null ? '未记录' : value === '' ? '空文本' : typeof value === 'boolean' ? (value ? '是' : '否') : ['at', 'captured_at', 'observed_at'].includes(key) ? timeLabel(value) : key === 'source' ? sourceLabel(value) : String(value)
      rows.push({ path, value: displayed })
    }
  }
  if (currentRecord.value) visit(currentRecord.value, '', '')
  return rows
})
function openReport(report) { reportId.value = report.id; opened.value = { ...opened.value, [report.id]: true }; explanationOpen.value = false; view.value = 'report' }
function openRecord(record) { selectedRecord.value = record.id; view.value = 'record' }
function openGenerator() { if (!archiveLoaded.value || loading.value || generating.value || explaining.value !== null) return; generationError.value = ''; view.value = 'generate' }
function message(error) {
  if (error?.status === 401 || error?.statusCode === 401) emit('unauthorized')
  return error?.message || '请求失败，请重试'
}
function batchPath() { return `/api/batches/${encodeURIComponent(props.batchId)}` }
async function loadArchive() {
  if (!props.batchId || loading.value) return
  loading.value = true; archiveLoaded.value = false; loadError.value = ''
  try { archive.value = await request(`${batchPath()}/archive`); archiveLoaded.value = true }
  catch (error) { loadError.value = message(error) }
  finally { loading.value = false }
}
async function generate() {
  if (!props.batchId || generating.value || loading.value) return
  generationError.value = ''
  if (!archiveLoaded.value) { generationError.value = '请先成功读取档案，确认是否已有同周期报告后再生成。'; return }
  if (!/^\d{4}-\d{2}-\d{2}$/.test(date.value)) { generationError.value = '请选择YYYY-MM-DD格式的日期。'; return }
  generating.value = true
  try {
    if (reports.value.some(item => item.date === date.value && item.period === period.value)) {
      const confirmed = await new Promise(resolve => uni.showModal({ title: '更新已有报告', content: '此日期和周期已有报告。继续将更新统计并清除旧解释，请先导出需要保留的版本。是否继续？', success: result => resolve(result.confirm), fail: () => resolve(false) }))
      if (!confirmed) return
    }
    if (!alive) return
    const report = await request(`${batchPath()}/reports?date=${encodeURIComponent(date.value)}&period=${period.value}`, { method: 'POST' })
    archive.value = { ...(archive.value || {}), report: [report, ...reports.value.filter(item => item.id !== report.id)] }
    const next = { ...explanations.value }; delete next[report.id]; explanations.value = next
    const errors = { ...operationErrors.value }; delete errors[report.id]; operationErrors.value = errors
    opened.value = { ...opened.value, [report.id]: true }; emit('refresh')
    section.value = 'reports'; openReport(report)
  } catch (error) { generationError.value = message(error) }
  finally { generating.value = false }
}
async function exportReport(report, format) {
  if (exporting.value) return
  exporting.value = `${report.id}-${format}`
  operationErrors.value = { ...operationErrors.value, [report.id]: '' }
  try { await downloadFile(`/api/reports/${report.id}/export?format=${format}`, `report-${report.id}.${format}`) }
  catch (error) { operationErrors.value = { ...operationErrors.value, [report.id]: message(error) } }
  finally { exporting.value = '' }
}
async function explain(report) {
  if (explaining.value !== null || generating.value) return
  explaining.value = report.id; operationErrors.value = { ...operationErrors.value, [report.id]: '' }
  try {
    const answer = await request(`/api/reports/${report.id}/explain`, { method: 'POST', timeout: 120000 })
    explanations.value = { ...explanations.value, [report.id]: answer }; emit('refresh')
  } catch (error) { operationErrors.value = { ...operationErrors.value, [report.id]: message(error) } }
  finally { explaining.value = null }
}
function changeKind(event) { selectedKind.value = archiveKinds[Number(event.detail.value)]?.value || 'event'; selectedRecord.value = null; recordPage.value = 1; view.value = 'list' }
function detail(record) { return JSON.stringify(record.detail ?? record, null, 2) }
function hasSamples(statistics) { return Object.values(statistics || {}).some(value => Number(value?.count) > 0) }
function savedAnswer(report) {
  return report.analysis ? { ...report.analysis, warnings: ['此为已保存的历史解释；后端未保存当时的完整warnings，请结合原始证据复核。'] } : null
}
onMounted(loadArchive)
</script>

<template>
  <view class="panel reports-panel">
    <view v-if="!batchId" class="card empty-state stack"><AppIcon name="file" :size="28" /><text class="section-title">选择一个批次</text><text class="muted small">选择后即可查看报告与批次档案。</text></view>
    <template v-else>
      <SectionTabs v-if="view === 'list'" v-model="section" :items="sections" />
      <view v-if="loadError" class="error stack"><text>{{ loadError }}{{ archive ? '；当前显示上次读取的档案，生成已停用。' : '；成功读取档案后才能生成报告。' }}</text><button class="text-button" :disabled="loading || generating || explaining !== null" @click="loadArchive">重试读取档案</button></view>
      <template v-if="view === 'generate'">
        <view class="subview-bar"><button class="text-button back-button" :disabled="generating" @click="view = 'list'"><AppIcon name="arrow-left" :size="18" /><text>返回报告</text></button><text class="eyebrow">生成报告</text></view>
        <view class="card stack generate-form">
          <text class="section-title">选择统计范围</text><text class="muted small">北京时间，仅统计该批次已有事实。</text>
          <view class="field"><text class="field-label">统计起始日期</text><picker mode="date" :value="date" :disabled="generating" @change="date = $event.detail.value"><view class="input picker-input"><AppIcon name="clock" :size="18" /><text>{{ date }}</text><AppIcon name="chevron" :size="16" /></view></picker></view>
          <view class="field"><text class="field-label">报告周期</text><picker :range="['日报（1天）', '七日报告（7天）']" :value="period === 'day' ? 0 : 1" :disabled="generating" @change="period = Number($event.detail.value) === 0 ? 'day' : 'week'"><view class="input picker-input"><text>{{ period === 'day' ? '日报（1天）' : '七日报告（7天）' }}</text><AppIcon name="chevron" :size="16" /></view></picker></view>
          <text class="muted small">同日期、同周期将更新原报告并清除旧解释，更新前需确认；需要保留的版本请先导出。</text>
          <text v-if="generationError" class="error">{{ generationError }}</text>
          <button class="primary" :loading="generating" :disabled="generating || loading || !archiveLoaded || explaining !== null" @click="generate">{{ generating ? '正在生成' : '生成事实报告' }}</button>
        </view>
      </template>
      <template v-else-if="view === 'report' && currentReport">
        <view class="subview-bar"><button class="text-button back-button" @click="view = 'list'"><AppIcon name="arrow-left" :size="18" /><text>返回报告</text></button><text class="eyebrow">报告 #{{ currentReport.id }}</text></view>
        <view class="card stack report-detail">
          <view class="detail-heading"><view class="icon-tile"><AppIcon name="chart" :size="22" /></view><view class="heading-copy"><text class="section-title">{{ currentReport.date }}</text><text class="muted small">{{ currentReport.period === 'week' ? '七日报告 · 7天' : '日报 · 1天' }}</text></view></view>
          <text class="muted small">记录时间：{{ timeLabel(currentReport.at) }}</text>
          <text class="small">来源：{{ currentReport.sources?.length ? currentReport.sources.map(sourceLabel).join('、') : '无来源记录' }}</text>
          <text v-if="!hasSamples(currentReport.statistics)" class="inline-warning">本周期没有有效样本；空指标不代表 0 或成功采样。</text>
          <view v-if="Object.keys(currentReport.statistics || {}).length" class="stat-table">
            <view class="stat-row stat-header"><text>指标 / 样本</text><text>最小</text><text>最大</text><text>平均</text></view>
            <view v-for="(stat, key) in (currentReport.statistics || {})" :key="key" class="stat-row"><view class="stat-label"><text>{{ metricNames[key] || key }}</text><text class="muted stat-count">n = {{ stat.count ?? '未返回' }}</text></view><text>{{ Number(stat.count) > 0 ? metric(stat.min) : '—' }}</text><text>{{ Number(stat.count) > 0 ? metric(stat.max) : '—' }}</text><text class="stat-average">{{ Number(stat.count) > 0 ? metric(stat.avg) : '—' }}</text></view>
          </view>
          <text v-else class="muted small">服务未返回统计字段。</text>
          <view class="stack counts-section"><text class="eyebrow">周期内记录 · 不等于有效样本数</text><view class="counts-grid"><view v-for="(count, key) in (currentReport.counts || {})" :key="key" class="count-item"><text class="muted small">{{ countNames[key] || key }}</text><text class="count-value">{{ count ?? '未返回' }}</text></view></view><text v-if="!Object.keys(currentReport.counts || {}).length" class="muted small">未返回记录数量</text></view>
          <text v-if="currentReport.note" class="muted small">{{ currentReport.note }}</text>
          <view class="export-actions"><button class="primary export-primary" :loading="exporting === `${currentReport.id}-html`" :disabled="!!exporting" @click="exportReport(currentReport, 'html')"><AppIcon name="download" :size="17" color="#bbef7b" /><text>导出 HTML</text></button><button class="secondary" :loading="exporting === `${currentReport.id}-csv`" :disabled="!!exporting" @click="exportReport(currentReport, 'csv')">导出 CSV</button></view>
          <text v-if="operationErrors[currentReport.id]" class="error">{{ operationErrors[currentReport.id] }}。请点击相应操作重试。</text>
        </view>
        <view class="card stack explanation-section">
          <button class="disclosure" :aria-expanded="explanationOpen" @click="explanationOpen = !explanationOpen"><view class="disclosure-copy"><text class="row-title">资料解释</text><text class="muted small">{{ explanations[currentReport.id] || currentReport.analysis ? '已有解释，展开查看证据' : '按需检索，保留来源引用' }}</text></view><text class="disclosure-state">{{ explanationOpen ? '收起' : '展开' }}</text></button>
          <template v-if="explanationOpen"><text class="muted small">解释不改变事实统计，也不推断产量提升。</text><button class="secondary" :loading="explaining === currentReport.id" :disabled="explaining !== null || generating" @click="explain(currentReport)">{{ explaining === currentReport.id ? '正在检索解释' : explanations[currentReport.id] || currentReport.analysis ? '重新依据资料解释' : '依据资料解释报告' }}</button><EvidenceAnswer v-if="explanations[currentReport.id] || currentReport.analysis" :answer="explanations[currentReport.id] || savedAnswer(currentReport)" /></template>
        </view>
      </template>
      <template v-else-if="view === 'record' && currentRecord">
        <view class="subview-bar"><button class="text-button back-button" @click="view = 'list'"><AppIcon name="arrow-left" :size="18" /><text>返回档案</text></button><text class="eyebrow">记录 #{{ currentRecord.id }}</text></view>
        <view class="card stack archive-detail"><text class="section-title">{{ currentRecord.title || currentRecord.name || currentRecord.question || archiveKinds[selectedKindIndex].label }}</text><text class="muted small">{{ archiveKinds[selectedKindIndex].label }} · 原始记录字段</text><view class="field-list"><view v-for="(field, index) in recordFields" :key="index" class="record-field"><text class="field-label muted">{{ field.path }}</text><text class="field-value">{{ field.value }}</text></view></view></view>
      </template>
      <template v-else-if="section === 'reports'">
        <view class="list-toolbar"><text class="eyebrow">{{ reports.length }} 份报告</text><button class="primary compact-button" :disabled="generating || loading || !archiveLoaded || explaining !== null" @click="openGenerator"><AppIcon name="plus" :size="18" color="#bbef7b" /><text>生成报告</text></button></view>
        <view class="secondary-toolbar"><text class="muted small">日报与七日报告</text><button class="text-button" :loading="loading" :disabled="loading || generating || explaining !== null" @click="loadArchive">刷新档案</button></view>
        <text v-if="loading" class="muted small">正在读取批次档案…</text>
        <view v-else-if="!reports.length && !loadError" class="card empty-state stack"><view class="icon-tile"><AppIcon name="chart" :size="26" /></view><text class="section-title">还没有事实报告</text><text class="muted small">选择日期与周期，汇总该批次已记录的数据。</text><button class="primary" :disabled="!archiveLoaded || generating || explaining !== null" @click="openGenerator">生成报告</button></view>
        <view v-if="visibleReports.length" class="card report-list"><button v-for="report in visibleReports" :key="report.id" class="list-row" @click="openReport(report)"><view class="row-icon"><AppIcon name="file" :size="20" /></view><view class="row-copy"><text class="row-title">{{ report.date }} <text class="period-tag">{{ report.period === 'week' ? '七日' : '日报' }}</text></text><text class="muted small">{{ timeLabel(report.at) }}</text><text class="muted small">#{{ report.id }} · {{ hasSamples(report.statistics) ? '有有效统计样本' : '无有效统计样本' }}</text></view><AppIcon name="chevron" :size="18" /></button></view>
        <view v-if="reports.length > 4" class="pagination"><button class="secondary" :disabled="currentReportPage <= 1" @click="reportPage = currentReportPage - 1">上一页</button><text class="muted small">{{ currentReportPage }} / {{ reportPages }}</text><button class="secondary" :disabled="currentReportPage >= reportPages" @click="reportPage = currentReportPage + 1">下一页</button></view>
        <button class="text-button help-toggle" :aria-expanded="helpOpen" @click="helpOpen = !helpOpen">{{ helpOpen ? '收起统计说明' : '统计口径说明' }}</button><text v-if="helpOpen" class="muted small help-copy">按北京时间统计起始日起的1天或7天，仅依据已记录事实。空统计不代表零值或成功采样，报告不推断产量提升。</text>
      </template>
      <template v-else>
        <view class="secondary-toolbar"><text class="eyebrow">分类回查</text><button class="text-button" :loading="loading" :disabled="loading || generating || explaining !== null" @click="loadArchive">刷新档案</button></view>
        <picker :range="archiveKinds" range-key="label" :value="selectedKindIndex" @change="changeKind"><view class="input picker-input kind-picker"><view class="kind-copy"><AppIcon name="file" :size="18" /><text>{{ archiveKinds[selectedKindIndex].label }}</text></view><view class="kind-copy"><text class="muted small">{{ records.length }} 条</text><AppIcon name="chevron" :size="16" /></view></view></picker>
        <text class="muted small">每类最多读取 1000 条，每页展示 5 条。</text>
        <text v-if="loading" class="muted small">正在读取批次档案…</text>
        <view v-else-if="!records.length && !loadError" class="card empty-state stack"><AppIcon name="file" :size="28" /><text class="section-title">此类暂无记录</text><text class="muted small">可切换类型查看其他批次档案。</text></view>
        <view v-if="visibleRecords.length" class="card archive-list"><button v-for="record in visibleRecords" :key="record.id" class="list-row" @click="openRecord(record)"><view class="row-copy"><text class="row-title archive-title">{{ record.title || record.name || record.question || archiveKinds[selectedKindIndex].label }}</text><text class="muted small">#{{ record.id }} · {{ timeLabel(record.at) }}</text><text v-if="record.captured_at || record.observed_at" class="muted small">采集 / 观察 {{ timeLabel(record.captured_at || record.observed_at) }}</text><text v-if="record.source" class="muted small">{{ sourceLabel(record.source) }}</text></view><AppIcon name="chevron" :size="18" /></button></view>
        <view v-if="records.length > 5" class="pagination"><button class="secondary" :disabled="currentRecordPage <= 1" @click="recordPage = currentRecordPage - 1">上一页</button><text class="muted small">{{ currentRecordPage }} / {{ recordPages }}</text><button class="secondary" :disabled="currentRecordPage >= recordPages" @click="recordPage = currentRecordPage + 1">下一页</button></view>
      </template>
    </template>
  </view>
</template>

<style scoped>
.reports-panel { display: flex; flex-direction: column; gap: 16px; background: #f5f7fa; color: #132d25; }
.reports-panel, .reports-panel view, .reports-panel button { min-width: 0; max-width: 100%; box-sizing: border-box; }
.reports-panel text { overflow-wrap: anywhere; word-break: break-word; }
.reports-panel .card { background: #fff; border: 1px solid #e4e9e7; border-radius: 16px; padding: 18px; box-shadow: none; }
.reports-panel .stack { display: flex; flex-direction: column; gap: 12px; }
.reports-panel .section-title { font-size: 17px; font-weight: 650; line-height: 1.5; }
.reports-panel .muted, .reports-panel .eyebrow { color: #6c7974; }
.reports-panel .small, .reports-panel .eyebrow { font-size: 12px; line-height: 1.6; }
.reports-panel button { min-height: 40px; margin: 0; padding: 10px 14px; font-size: 13px; line-height: 1.5; white-space: normal; border-radius: 12px; }
.reports-panel button::after { border: none; }
.reports-panel .primary { background: #132d25; color: #bbef7b; border: 1px solid #132d25; }
.reports-panel .secondary { background: #fff; color: #132d25; border: 1px solid #dce5df; }
.reports-panel .text-button { background: transparent; color: #325f49; padding: 8px; }
.reports-panel button[disabled] { opacity: .48; }
.subview-bar, .list-toolbar, .secondary-toolbar, .pagination { display: flex; align-items: center; justify-content: space-between; gap: 10px; }
.compact-button, .back-button, .export-primary, .kind-copy { display: flex; align-items: center; justify-content: center; gap: 8px; }
.secondary-toolbar { margin-top: -4px; }
.reports-panel .report-list, .reports-panel .archive-list { padding: 0 14px; overflow: hidden; }
.reports-panel .list-row { width: 100%; display: flex; align-items: center; gap: 12px; padding: 17px 0; text-align: left; color: #132d25; background: #fff; border-bottom: 1px solid #edf0ee; border-radius: 0; }
.reports-panel .list-row:last-child { border-bottom: none; }
.row-copy, .heading-copy { flex: 1; display: flex; flex-direction: column; gap: 5px; }
.row-title { font-size: 14px; font-weight: 600; line-height: 1.6; }
.row-icon { flex-shrink: 0; color: #60836b; }
.period-tag { display: inline-block; margin-left: 6px; padding: 2px 6px; color: #50723e; background: #edf5e8; font-size: 10px; font-weight: 500; border-radius: 5px; vertical-align: middle; }
.archive-title { display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
.pagination { justify-content: center; }
.pagination button { padding: 9px 12px; }
.reports-panel .empty-state { padding: 28px 18px; align-items: center; text-align: center; }
.icon-tile { display: flex; align-items: center; justify-content: center; flex-shrink: 0; width: 44px; height: 44px; border-radius: 14px; background: #edf6e8; }
.reports-panel .field { display: flex; flex-direction: column; gap: 8px; }
.reports-panel .field-label { font-size: 13px; font-weight: 600; }
.picker-input { display: flex; align-items: center; gap: 9px; min-height: 46px; padding: 12px; border: 1px solid #dfe7e2; background: #f7f9f8; border-radius: 12px; font-size: 14px; }
.picker-input > text { flex: 1; }
.kind-picker { background: #fff; justify-content: space-between; }
.detail-heading { display: flex; align-items: center; gap: 12px; }
.inline-warning { padding: 10px 12px; background: #faf5e9; color: #8a6939; font-size: 12px; line-height: 1.7; border-radius: 10px; }
.stat-table { border: 1px solid #e4eae6; border-radius: 12px; overflow: hidden; }
.stat-row { display: grid; grid-template-columns: minmax(0, 1.65fr) repeat(3, minmax(0, 1fr)); align-items: center; gap: 5px; padding: 12px 10px; border-bottom: 1px solid #edf0ee; font-size: 12px; line-height: 1.6; }
.stat-row:last-child { border-bottom: 0; }
.stat-row > text { text-align: right; }
.stat-header { padding-block: 10px; background: #f5f7fa; color: #748177; font-size: 11px; }
.stat-header > text:first-child { text-align: left; }
.stat-label { display: flex; flex-direction: column; gap: 3px; font-size: 11px; }
.stat-count { font-size: 10px; }
.stat-average { color: #315e42; font-weight: 650; }
.counts-section { padding: 4px 0; }
.counts-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px 16px; }
.count-item { display: flex; align-items: baseline; justify-content: space-between; gap: 8px; }
.count-value { font-size: 14px; font-weight: 600; }
.export-actions { display: grid; grid-template-columns: minmax(0, 1.2fr) minmax(0, 1fr); gap: 10px; margin-top: 6px; }
.reports-panel .error { padding: 12px; background: #fff1ed; color: #9b3f35; border-radius: 12px; font-size: 12px; line-height: 1.7; }
.reports-panel .disclosure { display: flex; align-items: center; justify-content: space-between; gap: 12px; text-align: left; width: 100%; padding: 0; color: #132d25; background: transparent; border-radius: 0; }
.disclosure-copy { display: flex; flex: 1; flex-direction: column; gap: 3px; }
.disclosure-state { color: #53725c; font-size: 12px; flex-shrink: 0; }
.reports-panel .help-toggle { align-self: flex-start; margin-top: -4px; }
.help-copy { margin-top: -8px; padding: 0 8px; }
.field-list { border-top: 1px solid #e5ebe7; }
.record-field { padding: 13px 0; display: flex; flex-direction: column; gap: 7px; border-bottom: 1px solid #edf0ee; }
.record-field:last-child { border-bottom: 0; }
.reports-panel .record-field .field-label { font-size: 11px; font-weight: 500; }
.field-value { font-size: 13px; line-height: 1.8; white-space: pre-wrap; }
@media (max-width: 360px) { .reports-panel .card { padding: 16px; } .reports-panel .report-list, .reports-panel .archive-list { padding: 0 12px; } .stat-row { padding-inline: 7px; gap: 4px; font-size: 11px; } .export-actions { gap: 8px; } .export-actions button { padding-inline: 8px; font-size: 12px; } }
</style>
