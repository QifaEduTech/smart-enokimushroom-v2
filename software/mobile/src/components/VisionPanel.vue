<script setup>
import { computed, onMounted, onBeforeUnmount, reactive, ref, watch } from 'vue'
import { request, chooseFile, upload, previewImage } from '../services/api.js'
import { riskLabel, diseaseStatusLabel, sourceLabel } from '../utils/format.mjs'
import AppIcon from './AppIcon.vue'
import SectionTabs from './SectionTabs.vue'

const props = defineProps({ batchId: [Number, String], overview: Object, isAdmin: Boolean, initialSection: String, userRole: String })
const emit = defineEmits(['refresh', 'unauthorized', 'choose-batch'])
const loading = ref(false)
const busy = ref('')
const error = ref('')
const success = ref('')
const models = ref([])
const modelState = ref(null)
const inferences = ref([])
const jobs = ref([])
const experiments = ref([])
const datasetResult = ref(null)
const modelForm = reactive({ name: '', version: '', path: '', classes: '', license: '', conf: '0.25', iou: '0.45', metrics: '' })
const datasetForm = reactive({ path: '', classes: '' })
const experimentForm = reactive({ name: '', dataset_version: '', model_version: '', split: 'test', metrics: '', source: '' })
const splits = ['test', 'val']
const demoRiskLevels = ['LOW', 'MEDIUM', 'HIGH', 'PENDING']
const demoCodes = ref([])
const demoEvents = ref([])
const demoTotal = ref(0)
const demoSelected = ref(null)
const demoResult = ref(null)
const demoLoading = ref(false)
function newDemoMessageId() { return `mob-${Date.now()}-${Math.random().toString(36).slice(2, 6)}` }
const demoForm = reactive({ disease_code: '', risk_level: 'PENDING', message_id: newDemoMessageId() })
let alive = true
let generation = 0
let reloadVersion = 0
const batch = computed(() => String(props.batchId ?? ''))
const hasBatch = computed(() => /^[1-9]\d*$/.test(batch.value))
const locked = computed(() => loading.value || Boolean(busy.value))
const currentJobs = computed(() => jobs.value.filter(row => String(row.batch_id) === batch.value))
const currentInferences = computed(() => inferences.value.filter(row => String(row.batch_id) === batch.value))
const state = computed(() => modelState.value || props.overview?.model_state || props.overview?.vision || null)
const section = ref(props.initialSection || 'detect')
const sections = [{ value: 'detect', label: '检测' }, { value: 'records', label: '记录' }, { value: 'jobs', label: '任务' }, { value: 'models', label: '模型' }, { value: 'demo', label: '演示' }]
const modelView = ref('list')
const readinessOpen = ref(false)
const videoHelpOpen = ref(false)
const errorOpen = ref(false)
const successOpen = ref(false)
const datasetDetailsOpen = ref(false)
const openedRecord = ref(null)
const openedJob = ref(null)
const openedModel = ref(null)
const openedExperiment = ref(null)
const pages = reactive({ records: 1, jobs: 1, models: 1, experiments: 1, issues: 1 })
const datasetIssues = computed(() => [
  ...(datasetResult.value?.errors || []).map(text => ({ label: '标签 / 结构', text })),
  ...(datasetResult.value?.cross_split_duplicates || []).map(pair => ({ label: '跨分区重复', text: pair.join(' ↔ ') }))
])
const pagination = computed(() => {
  const sources = { records: currentInferences.value, jobs: currentJobs.value, models: models.value, experiments: experiments.value, issues: datasetIssues.value }
  return Object.fromEntries(Object.entries(sources).map(([key, rows]) => {
    const size = key === 'jobs' ? 5 : key === 'issues' ? 8 : 4
    const total = Math.max(1, Math.ceil(rows.length / size))
    const page = Math.min(Math.max(1, pages[key]), total)
    return [key, { page, total, count: rows.length, items: rows.slice((page - 1) * size, page * size) }]
  }))
})
const readinessReason = computed(() => state.value?.reason || '刷新后可查看模型是否可用。')
const subviewTitle = computed(() => ({ register: '登记模型', dataset: '数据集校验', experiments: '外部评估', experimentForm: '新增评估' })[modelView.value] || '')
const demoReadonly = computed(() => props.userRole === 'viewer')
const demoCodeNames = computed(() => demoCodes.value.map(row => row.name || row.code))
const demoCodeName = computed(() => demoCodes.value.find(row => row.code === demoForm.disease_code)?.name || demoForm.disease_code)
const context = () => ({ generation, batch: batch.value })
const current = ctx => alive && generation === ctx.generation && batch.value === ctx.batch
const pretty = value => JSON.stringify(value ?? {}, null, 2)
const shortText = (value, limit = 72) => String(value || '').length > limit ? `${String(value).slice(0, limit)}…` : String(value || '')
const statusLabel = value => ({ pending: '等待中', running: '处理中', succeeded: '已完成', completed: '已完成', done: '已完成', failed: '失败', cancelled: '已取消', canceled: '已取消', detected: '已检测', no_detection: '无候选框', model_not_ready: '模型未就绪' })[value] || value || '未记录'
const statusTone = value => ['failed', 'model_not_ready', 'error'].includes(value) ? 'negative' : ['pending', 'running'].includes(value) ? 'pending' : ['succeeded', 'completed', 'done', 'detected'].includes(value) ? 'positive' : 'neutral'
function changePage(key, delta) {
  const pager = pagination.value[key]
  pages[key] = Math.max(1, Math.min(pager.total, pager.page + delta))
  if (key === 'records') openedRecord.value = null
  if (key === 'jobs') openedJob.value = null
  if (key === 'models') openedModel.value = null
  if (key === 'experiments') openedExperiment.value = null
}
function openModelView(view) {
  if (['register', 'dataset', 'experimentForm'].includes(view) && !props.isAdmin) return
  modelView.value = view
}
function goToBatchSelection() { emit('choose-batch') }
watch(section, value => { modelView.value = 'list'; if (value === 'demo') loadDemo() })
watch(() => props.initialSection, value => { if (sections.some(item => item.value === value)) section.value = value })
watch(() => props.isAdmin, value => {
  if (!value && ['register', 'dataset', 'experimentForm'].includes(modelView.value)) modelView.value = 'list'
})
watch(error, () => { errorOpen.value = false })
watch(success, () => { successOpen.value = false })
watch(datasetResult, () => { datasetDetailsOpen.value = false; pages.issues = 1 })
function time(value) {
  if (value === null || value === undefined || value === '') return '未记录'
  const date = new Date(Number(value) * 1000)
  return Number.isNaN(date.getTime()) ? '时间无效' : date.toLocaleString()
}
function message(err) {
  const detail = err?.data?.detail ?? err?.detail
  if (typeof detail === 'string') return detail
  if (detail?.message) return detail.message
  if (Array.isArray(detail)) return detail.map(item => `${(item.loc || []).join('.')}: ${item.msg || '字段无效'}`).join('；')
  return err?.message || err?.errMsg || '操作失败，请稍后重试'
}
function fail(err, ctx) {
  if (!current(ctx)) return
  if (Number(err?.status ?? err?.statusCode ?? err?.response?.status) === 401) emit('unauthorized')
  else error.value = message(err)
}
function confirm(title, content) {
  return new Promise((resolve, reject) => uni.showModal({ title, content, confirmText: '确认', cancelText: '取消', success: result => resolve(Boolean(result.confirm)), fail: reject }))
}
function required(value, label, max = Infinity) {
  const text = String(value ?? '').trim()
  if (!text) throw new Error(`请填写${label}`)
  if (text.length > max) throw new Error(`${label}最多 ${max} 个字符`)
  return text
}
function classes(value) {
  const result = required(value, '有序类别').split(/[,，]/).map(item => item.trim())
  if (result.some(item => !item)) throw new Error('类别之间使用逗号分隔，不能有空类别')
  if (new Set(result).size !== result.length) throw new Error('类别名称不能重复')
  return result
}
function jsonObject(value, label, optional = false) {
  if (optional && !value.trim()) return {}
  required(value, label)
  let parsed
  try { parsed = JSON.parse(value) } catch (err) { throw new Error(`${label} JSON 格式错误：${err.message}`) }
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) throw new Error(`${label}必须是 JSON 对象，而非数组或单个值`)
  function finite(item) {
    if (typeof item === 'number' && !Number.isFinite(item)) throw new Error(`${label}不能包含无穷大数值`)
    if (item && typeof item === 'object') Object.values(item).forEach(finite)
  }
  finite(parsed)
  return parsed
}
function serverPath(value, root, weights = false) {
  const path = required(value, '服务器路径').replace(/\\/g, '/')
  if (!path.startsWith(`${root}/`) || path.split('/').some(part => part === '..' || part === '.' || !part)) throw new Error(`请填写服务器项目内 ${root}/ 开头的相对路径，不接受手机路径或路径跳转`)
  if (weights && !/\.(pt|onnx)$/i.test(path)) throw new Error('模型文件必须为 .pt 或 .onnx')
  return path
}
async function reload(ctx = context()) {
  const version = ++reloadVersion
  loading.value = true
  const tasks = [
    ['/api/models', data => { models.value = data.items || []; modelState.value = data }],
    ['/api/jobs', data => { jobs.value = data }],
    ['/api/experiments', data => { experiments.value = data }]
  ]
  if (hasBatch.value) tasks.push([`/api/batches/${encodeURIComponent(ctx.batch)}/inferences`, data => { inferences.value = data }])
  try {
    await Promise.all(tasks.map(async ([path, apply]) => {
      try {
        const data = await request(path)
        if (current(ctx) && reloadVersion === version) apply(data)
      } catch (err) { if (reloadVersion === version) fail(err, ctx) }
    }))
  } finally { if (current(ctx) && reloadVersion === version) loading.value = false }
}
async function refresh() {
  if (locked.value) return
  error.value = ''; success.value = ''
  await reload()
}
async function action(key, work) {
  if (locked.value) return
  const ctx = context()
  busy.value = key; error.value = ''; success.value = ''
  try { await work(ctx) } catch (err) { fail(err, ctx) }
  finally { if (current(ctx)) busy.value = '' }
}
function uploadMedia(kind) {
  return action(kind, async ctx => {
    if (!hasBatch.value) throw new Error('请先选择有效批次')
    const selected = await chooseFile({ kind, extensions: kind === 'image' ? ['jpg', 'jpeg', 'png', 'webp'] : ['mp4', 'avi', 'mov'], maxSize: (kind === 'image' ? 10 : 100) * 1024 * 1024 })
    if (!selected || !current(ctx)) return
    const result = await upload(`/api/batches/${encodeURIComponent(ctx.batch)}/${kind === 'image' ? 'vision' : 'video'}`, selected)
    if (!current(ctx)) return
    success.value = kind === 'image' ? '检测已完成，请到“记录”查看原图与标注图。' : `视频任务 ${result.id} 已提交，请到“任务”查看进度。${result.note || ''}`
    emit('refresh')
    await reload(ctx)
  })
}
function preview(row, annotated) {
  return action(`preview-${row.id}-${annotated}`, async ctx => {
    if (!current(ctx) || String(row.batch_id) !== ctx.batch) return
    await previewImage(`/api/inferences/${encodeURIComponent(row.id)}/image?annotated=${annotated ? 'true' : 'false'}`)
  })
}
function cancelJob(row) {
  return action(`cancel-${row.id}`, async ctx => {
    if (String(row.batch_id) !== ctx.batch || !['pending', 'running'].includes(row.status)) return
    if (!await confirm('取消视频任务', `确认取消当前批次任务 ${row.id}？已完成的检测记录会保留；正在推理的一帧可能先完成。`) || !current(ctx)) return
    await request(`/api/jobs/${encodeURIComponent(row.id)}/cancel`, { method: 'POST' })
    if (!current(ctx)) return
    success.value = `任务 ${row.id} 已取消`
    emit('refresh')
    await reload(ctx)
  })
}
function registerModel() {
  return action('register', async ctx => {
    if (!props.isAdmin) throw new Error('仅管理员可以登记模型')
    const conf = Number(required(modelForm.conf, '置信度阈值'))
    const iou = Number(required(modelForm.iou, 'IoU 阈值'))
    if (!Number.isFinite(conf) || !Number.isFinite(iou) || conf <= 0 || conf >= 1 || iou <= 0 || iou >= 1) throw new Error('置信度和 IoU 阈值必须为大于 0、小于 1 的数值')
    const data = { name: required(modelForm.name, '模型名称', 100), version: required(modelForm.version, '模型版本', 80), path: serverPath(modelForm.path, 'models', true), classes: classes(modelForm.classes), license: required(modelForm.license, '许可信息'), conf_threshold: conf, iou_threshold: iou, metrics: jsonObject(modelForm.metrics, '模型指标', true) }
    await request('/api/models', { method: 'POST', data })
    if (!current(ctx)) return
    success.value = '模型已登记但尚未激活；激活将执行真实加载、类别核对与试推理。'
    emit('refresh')
    await reload(ctx)
  })
}
function activateModel(row) {
  return action(`activate-${row.id}`, async ctx => {
    if (!props.isAdmin) throw new Error('仅管理员可以激活模型')
    if (!await confirm('激活模型', `确认将 ${row.name} / ${row.version} 设为全局活动模型？服务端将校验权重哈希、运行依赖、类别并试推理；可能耗时较长。`) || !current(ctx) || !props.isAdmin) return
    await request(`/api/models/${encodeURIComponent(row.id)}/activate`, { method: 'POST', timeout: 120000 })
    if (!current(ctx)) return
    success.value = '模型激活检查通过。这不代表真实种植样本准确率已验证。'
    emit('refresh')
    await reload(ctx)
  })
}
function deleteModel(row) {
  return action(`delete-${row.id}`, async ctx => {
    if (!props.isAdmin) throw new Error('仅管理员可以删除模型')
    if (!await confirm('删除模型登记', `确认删除 ${row.name} / ${row.version} 的登记记录？列表不再显示；权重文件与检测历史保留。`) || !current(ctx) || !props.isAdmin) return
    await request(`/api/models/${encodeURIComponent(row.id)}`, { method: 'DELETE' })
    if (!current(ctx)) return
    success.value = '登记记录已删除'
    emit('refresh')
    await reload(ctx)
  })
}
function validateDataset() {
  return action('dataset', async ctx => {
    if (!props.isAdmin) throw new Error('仅管理员可以校验数据集')
    const data = { path: serverPath(datasetForm.path, 'datasets'), classes: classes(datasetForm.classes) }
    datasetResult.value = null
    const result = await request('/api/datasets/validate', { method: 'POST', data, timeout: 120000 })
    if (!current(ctx)) return
    datasetResult.value = result
    success.value = '数据集校验已完成；本应用不执行训练。'
  })
}
function importExperiment() {
  return action('experiment', async ctx => {
    if (!props.isAdmin) throw new Error('仅管理员可以导入外部评估')
    const metrics = jsonObject(experimentForm.metrics, '评估指标')
    if (!Object.keys(metrics).length) throw new Error('评估指标至少包含一项真实数值')
    for (const [key, value] of Object.entries(metrics)) {
      if (typeof value !== 'number' || !Number.isFinite(value)) throw new Error(`指标 ${key} 必须为有限数值，不能为字符串或布尔值`)
      if (['precision', 'recall', 'map50', 'map50_95', 'accuracy'].includes(key) && (value < 0 || value > 1)) throw new Error(`指标 ${key} 必须在 0 至 1 之间`)
    }
    if (!splits.includes(experimentForm.split)) throw new Error('评估分区只支持 test 或 val')
    const data = { name: required(experimentForm.name, '评估名称'), dataset_version: required(experimentForm.dataset_version, '数据集版本'), model_version: required(experimentForm.model_version, '模型版本'), split: experimentForm.split, metrics, source: required(experimentForm.source, '评估来源') }
    await request('/api/experiments', { method: 'POST', data })
    if (!current(ctx)) return
    success.value = '外部评估已导入，未经本应用独立验证。'
    emit('refresh')
    await reload(ctx)
  })
}
function setSplit(event) { experimentForm.split = splits[Number(event.detail.value)] || 'test' }
function setDemoCode(event) {
  const row = demoCodes.value[Number(event.detail.value)]
  if (row) demoForm.disease_code = row.code
}
function setDemoRisk(event) { demoForm.risk_level = demoRiskLevels[Number(event.detail.value)] || 'PENDING' }
async function loadDemo() {
  if (!hasBatch.value) { demoEvents.value = []; demoTotal.value = 0; return }
  const ctx = context()
  demoLoading.value = true
  try {
    const [codes, events] = await Promise.all([
      request('/api/disease-codes'),
      request(`/api/disease-events?batch_id=${encodeURIComponent(ctx.batch)}&limit=20`)
    ])
    if (!current(ctx)) return
    demoCodes.value = Array.isArray(codes) ? codes : []
    demoEvents.value = events.items || []
    demoTotal.value = events.total ?? demoEvents.value.length
  } catch (err) { fail(err, ctx) }
  finally { if (current(ctx)) demoLoading.value = false }
}
function chooseDemoImage() {
  return action('demo-select', async ctx => {
    if (!hasBatch.value) throw new Error('请先选择有效批次')
    const selected = await chooseFile({ kind: 'image', extensions: ['jpg', 'jpeg', 'png', 'webp'], maxSize: 10 * 1024 * 1024 })
    if (!selected || !current(ctx)) return
    demoSelected.value = selected
  })
}
function submitDemo() {
  return action('demo-upload', async ctx => {
    if (demoReadonly.value) throw new Error('只读账号不能提交演示数据')
    if (!hasBatch.value) throw new Error('请先选择有效批次')
    if (!demoForm.disease_code) throw new Error('请选择演示病害类别')
    if (!demoSelected.value) throw new Error('请先选择演示图片')
    const formData = { message_id: demoForm.message_id, disease_code: demoForm.disease_code, risk_level: demoForm.risk_level, risk_source: 'terminal', source: 'demo' }
    const result = await upload(`/api/batches/${encodeURIComponent(ctx.batch)}/disease-events`, demoSelected.value, formData)
    if (!current(ctx)) return
    demoResult.value = result
    const detail = `病害 ${result.disease_name || '未记录'} · 图片 ${result.media_url || '未返回'}`
    success.value = result.deduplicated ? `该消息编号已存在，未重复生成记录；${detail}。` : `演示识别结果已提交：${detail}。`
    demoSelected.value = null
    demoForm.message_id = newDemoMessageId()
    emit('refresh')
    await loadDemo()
  })
}
function generateDemo() {
  return action('demo-generate', async ctx => {
    if (demoReadonly.value) throw new Error('只读账号不能生成演示数据')
    if (!hasBatch.value) throw new Error('请先选择有效批次')
    const result = await request(`/api/batches/${encodeURIComponent(ctx.batch)}/disease-demo`, { method: 'POST', data: { scenario: 'mixed' } })
    if (!current(ctx)) return
    demoResult.value = result
    const boxes = Array.isArray(result.boxes) ? result.boxes.length : 0
    success.value = `已生成合成演示场景：${result.disease_name || '病害事件'}（${boxes} 个演示框）${result.note ? `；${result.note}` : ''}。`
    emit('refresh')
    await loadDemo()
  })
}
function previewDemo(row) {
  return action(`demo-preview-${row.id}`, async ctx => {
    if (!current(ctx)) return
    await previewImage(row.media_url || `/api/disease-events/${encodeURIComponent(row.id)}/image`)
  })
}
watch(() => props.batchId, () => {
  generation++; reloadVersion++
  inferences.value = []; jobs.value = []; datasetResult.value = null
  demoEvents.value = []; demoTotal.value = 0; demoSelected.value = null; demoResult.value = null
  demoForm.disease_code = ''; demoForm.risk_level = 'PENDING'; demoForm.message_id = newDemoMessageId()
  error.value = ''; success.value = ''; busy.value = ''; loading.value = false
  Object.keys(pages).forEach(key => { pages[key] = 1 })
  openedRecord.value = null; openedJob.value = null; openedModel.value = null; openedExperiment.value = null
  if (alive) reload()
  if (alive && section.value === 'demo') loadDemo()
})
onMounted(() => { reload(); if (section.value === 'demo') loadDemo() })
onBeforeUnmount(() => { alive = false; generation++; reloadVersion++ })
</script>

<template>
  <view class="vision-panel">
    <SectionTabs v-model="section" :items="sections" />
    <view v-if="error" class="v-notice v-notice-error" role="alert">
      <AppIcon name="alert" :size="20" />
      <view class="v-grow"><text selectable>{{ errorOpen ? error : shortText(error) }}</text><button v-if="error.length > 72" class="v-link" :aria-expanded="errorOpen" @click="errorOpen = !errorOpen">{{ errorOpen ? '收起详情' : '查看完整错误' }}</button></view>
      <button class="v-icon-button" aria-label="关闭错误提示" @click="error = ''"><AppIcon name="close" :size="20" /></button>
    </view>
    <view v-if="success" class="v-notice v-notice-success" role="status">
      <AppIcon name="check" :size="20" />
      <view class="v-grow"><text>{{ successOpen ? success : shortText(success) }}</text><button v-if="success.length > 72" class="v-link" :aria-expanded="successOpen" @click="successOpen = !successOpen">{{ successOpen ? '收起详情' : '查看详情' }}</button></view>
      <button class="v-icon-button" aria-label="关闭成功提示" @click="success = ''"><AppIcon name="close" :size="20" /></button>
    </view>

    <template v-if="section === 'detect'">
      <view class="v-card v-readiness">
        <view class="v-row">
          <text :class="['v-chip', state?.model_ready ? 'positive' : 'pending']"><text class="v-dot" />{{ state ? (state.model_ready ? '模型已就绪' : state.model_configured ? '模型未就绪' : '模型未配置') : '待获取状态' }}</text>
          <view class="v-inline"><button class="v-link" @click="section = 'models'">模型管理</button><button class="v-link" :aria-expanded="readinessOpen" @click="readinessOpen = !readinessOpen">{{ readinessOpen ? '收起' : '说明' }}</button><button class="v-icon-button" aria-label="刷新视觉状态" :disabled="locked" :loading="loading" @click="refresh"><AppIcon name="refresh" :size="20" /></button></view>
        </view>
        <view v-if="readinessOpen" class="v-detail">
          <text>{{ readinessReason }}</text>
          <text v-if="state?.model">活动模型：{{ state.model.name }} / {{ state.model.version }}</text>
          <text v-if="state" class="v-muted">权重{{ state.weight_exists ? '存在' : '缺失' }} · 依赖{{ state.runtime_installed ? '已安装' : '未安装' }} · 激活验证{{ state.model?.ready_verified ? '通过' : '未通过' }}</text>
          <text v-if="!state?.model_ready">缺少可用模型时不会生成检测框。仍可上传查看真实错误，或请管理员激活权重。</text>
          <text class="v-muted">图片、视频绑定开始选取时的批次；激活通过不代表真实样本准确率已验证。</text>
          <button class="v-button v-secondary" @click="section = 'models'">查看模型</button>
        </view>
      </view>
      <view v-if="!hasBatch" class="v-card v-empty">
        <view class="v-empty-icon"><AppIcon name="layers" :size="20" /></view>
        <text class="v-title">先选择一个批次</text><text class="v-muted">检测图片与视频需要关联种植批次。</text>
        <button class="v-button v-primary" @click="goToBatchSelection">前往顶部选择批次</button>
      </view>
      <template v-else>
        <view class="v-card v-capture">
          <text class="v-capture-title">图片检测</text>
          <text class="v-caption">JPEG / PNG / WEBP · ≤10MB · ≤1600 万像素</text>
          <button class="v-button v-primary v-capture-button" :loading="busy === 'image'" :disabled="locked" @click="uploadMedia('image')"><AppIcon name="camera" :size="18" color="#bbef7b" /><text>{{ busy === 'image' ? '正在检测…' : '选择图片' }}</text></button>
        </view>
        <view class="v-card v-video">
          <view class="v-row"><text class="v-title">视频上传</text><button class="v-button v-secondary v-compact" :loading="busy === 'video'" :disabled="locked" @click="uploadMedia('video')">上传视频</button></view>
          <view class="v-row"><text class="v-caption">MP4 / AVI / MOV · ≤100MB</text><button class="v-link" :aria-expanded="videoHelpOpen" @click="videoHelpOpen = !videoHelpOpen">{{ videoHelpOpen ? '收起规则' : '处理规则' }}</button></view>
          <text v-if="videoHelpOpen" class="v-muted v-small">每 5 秒取 1 帧、最多 24 帧，不做跨帧去重统计。上传期间请勿重复提交。</text>
        </view>
        <view class="v-shortcuts"><button class="v-link" @click="section = 'records'"><AppIcon name="file" :size="20" />检测记录<text class="v-count">{{ currentInferences.length }}</text></button><button class="v-link" @click="section = 'jobs'"><AppIcon name="play" :size="20" />视频任务<text class="v-count">{{ currentJobs.length }}</text></button></view>
      </template>
    </template>

    <template v-else-if="section === 'records'">
      <view class="v-toolbar"><view><text class="v-title">本批次检测</text><text class="v-muted v-small">{{ currentInferences.length }} 条记录 · 每页 4 条</text></view><button class="v-button v-secondary v-compact" :loading="loading" :disabled="locked" @click="refresh"><AppIcon name="refresh" :size="20" />刷新</button></view>
      <view v-if="!hasBatch" class="v-card v-empty"><text class="v-title">尚未选择批次</text><button class="v-button v-secondary" @click="goToBatchSelection">前往顶部选择批次</button></view>
      <view v-else-if="!currentInferences.length" class="v-card v-empty"><AppIcon name="scan" :size="28" /><text class="v-title">{{ loading ? '正在读取记录…' : '还没有检测记录' }}</text><text class="v-muted">完成一次图片检测后，可回查原图与标注。</text><button class="v-button v-primary" @click="section = 'detect'">去检测</button></view>
      <view v-for="record in pagination.records.items" :key="record.id" class="v-card v-list-card">
        <button class="v-list-toggle" :aria-expanded="openedRecord === record.id" @click="openedRecord = openedRecord === record.id ? null : record.id"><view class="v-grow"><view class="v-row"><text class="v-title">检测 #{{ record.id }}</text><text :class="['v-chip', statusTone(record.status)]">{{ statusLabel(record.status) }}</text></view><text class="v-muted v-small">{{ time(record.at) }}</text><text class="v-small">{{ record.detections?.length || 0 }} 个候选框 · {{ record.model_version || '版本未记录' }}</text></view><AppIcon :name="openedRecord === record.id ? 'close' : 'chevron'" :size="20" /></button>
        <view v-if="openedRecord === record.id" class="v-detail v-inset">
          <view class="v-two-actions"><button class="v-button v-secondary" :disabled="locked" :loading="busy === `preview-${record.id}-false`" @click="preview(record, false)"><AppIcon name="file" :size="20" />原图</button><button class="v-button v-primary" :disabled="locked || !record.annotated_path" :loading="busy === `preview-${record.id}-true`" @click="preview(record, true)"><AppIcon name="scan" :size="20" />标注图</button></view>
          <text class="v-muted">来源：{{ sourceLabel(record.source) }} · 耗时 {{ record.elapsed_ms ?? '—' }} ms</text>
          <text>风险：{{ riskLabel(record.risk_level) }} · 复核：{{ diseaseStatusLabel(record.review_status) }}</text>
          <text class="v-muted">风险来源：{{ record.risk_source === 'manual_review' ? '人工复核' : record.risk_source === 'model' ? '模型标注' : record.risk_source === 'terminal' ? '终端标注' : '尚未人工判定' }}</text>
          <text v-if="record.reviewer || record.review_note">复核人：{{ record.reviewer || '未记录' }}；依据：{{ record.review_note || '未记录' }}</text>
          <text v-if="record.note" class="v-muted">{{ record.note }}</text>
          <text v-if="!record.detections?.length" class="v-hint">未检出候选框，不等同于无风险。</text>
          <view v-for="(box, index) in record.detections || []" :key="index" class="v-box"><text class="v-title v-small">{{ index + 1 }}. {{ box.label }} · 类别 {{ box.class_id }}</text><text>置信度 {{ typeof box.confidence === 'number' ? box.confidence.toFixed(4) : '未记录' }}</text><text class="v-mono">归一化框 [x1, y1, x2, y2]：{{ box.bbox ? box.bbox.map(value => Number(value).toFixed(4)).join(', ') : '未记录' }}</text></view>
          <text class="v-caption">置信度不代表风险程度，人工复核请到告警页。图片通过鉴权服务预览。</text>
        </view>
      </view>
      <view v-if="pagination.records.total > 1" class="v-pager"><button class="v-button v-secondary" :disabled="pagination.records.page <= 1" @click="changePage('records', -1)">上一页</button><text>{{ pagination.records.page }} / {{ pagination.records.total }}</text><button class="v-button v-secondary" :disabled="pagination.records.page >= pagination.records.total" @click="changePage('records', 1)">下一页</button></view>
    </template>

    <template v-else-if="section === 'jobs'">
      <view class="v-toolbar"><view><text class="v-title">本批次视频任务</text><text class="v-muted v-small">{{ currentJobs.length }} 项任务 · 每页最多 5 项</text></view><button class="v-button v-secondary v-compact" :loading="loading" :disabled="locked" @click="refresh"><AppIcon name="refresh" :size="20" />刷新</button></view>
      <view v-if="!hasBatch" class="v-card v-empty"><text class="v-title">尚未选择批次</text><button class="v-button v-secondary" @click="goToBatchSelection">前往顶部选择批次</button></view>
      <view v-else-if="!currentJobs.length" class="v-card v-empty"><AppIcon name="play" :size="28" /><text class="v-title">{{ loading ? '正在读取任务…' : '还没有视频任务' }}</text><text class="v-muted">上传视频后，在这里查看进度或取消任务。</text><button class="v-button v-secondary" @click="section = 'detect'">返回检测</button></view>
      <view v-for="job in pagination.jobs.items" :key="job.id" class="v-card v-list-card">
        <button class="v-list-toggle" :aria-expanded="openedJob === job.id" @click="openedJob = openedJob === job.id ? null : job.id"><view class="v-grow"><view class="v-row"><text class="v-title">任务 #{{ job.id }}</text><text :class="['v-chip', statusTone(job.status)]">{{ statusLabel(job.status) }}</text></view><text class="v-muted v-small">{{ time(job.at) }} · 已处理 {{ job.frames ?? 0 }} 帧</text><text v-if="job.error" class="v-error-text v-small">{{ shortText(job.error, 48) }}</text></view><AppIcon :name="openedJob === job.id ? 'close' : 'chevron'" :size="20" /></button>
        <view v-if="openedJob === job.id" class="v-detail v-inset"><text>类型：{{ job.type || '未记录' }}</text><text v-if="job.finished_at" class="v-muted">结束：{{ time(job.finished_at) }}</text><text v-if="job.error" class="v-error-text" selectable>{{ job.error }}</text><text v-if="job.inference_ids?.length">检测记录：{{ job.inference_ids.join(', ') }}</text><button v-if="job.inference_ids?.length" class="v-button v-secondary" @click="section = 'records'">查看本批次检测记录</button></view>
        <view v-if="['pending', 'running'].includes(job.status)" class="v-job-actions"><button class="v-button v-danger v-compact" :disabled="locked" :loading="busy === `cancel-${job.id}`" @click="cancelJob(job)">取消任务</button></view>
      </view>
      <view v-if="pagination.jobs.total > 1" class="v-pager"><button class="v-button v-secondary" :disabled="pagination.jobs.page <= 1" @click="changePage('jobs', -1)">上一页</button><text>{{ pagination.jobs.page }} / {{ pagination.jobs.total }}</text><button class="v-button v-secondary" :disabled="pagination.jobs.page >= pagination.jobs.total" @click="changePage('jobs', 1)">下一页</button></view>
    </template>

    <template v-else-if="section === 'models'">
      <view v-if="modelView !== 'list'" class="v-subhead"><button class="v-link" @click="openModelView(modelView === 'experimentForm' ? 'experiments' : 'list')"><AppIcon name="arrow-left" :size="20" />{{ modelView === 'experimentForm' ? '返回评估' : '返回模型' }}</button><text class="v-title">{{ subviewTitle }}</text></view>
      <template v-if="modelView === 'list'">
        <view class="v-toolbar"><view><text class="v-title">模型库</text><text class="v-muted v-small">{{ models.length }} 个模型 · 所有用户可查看</text></view><view class="v-inline"><button class="v-icon-button" aria-label="刷新模型列表" :loading="loading" :disabled="locked" @click="refresh"><AppIcon name="refresh" :size="20" /></button><button v-if="isAdmin" class="v-button v-primary v-compact" @click="openModelView('register')"><AppIcon name="plus" :size="20" />登记</button></view></view>
        <view v-if="!models.length" class="v-card v-empty"><AppIcon name="layers" :size="28" /><text class="v-title">{{ loading ? '正在读取模型…' : '暂无已登记模型' }}</text><text class="v-muted">{{ isAdmin ? '准备服务器权重后，点击“登记”添加。' : '请管理员登记并激活实际模型。' }}</text></view>
        <view v-for="model in pagination.models.items" :key="model.id" class="v-card v-list-card">
          <button class="v-list-toggle" :aria-expanded="openedModel === model.id" @click="openedModel = openedModel === model.id ? null : model.id"><view class="v-grow"><view class="v-row"><text class="v-title">{{ model.name }}</text><text :class="['v-chip', model.active ? 'positive' : 'neutral']">{{ model.active ? '当前模型' : '未激活' }}</text></view><text class="v-muted v-small">{{ model.version }} · {{ (model.classes || []).length }} 个类别 · {{ model.ready_verified ? '验证通过' : '待验证' }}</text></view><AppIcon :name="openedModel === model.id ? 'close' : 'chevron'" :size="20" /></button>
          <view v-if="openedModel === model.id" class="v-detail v-inset"><text>登记：{{ time(model.at) }}</text><text>许可：{{ model.license || '未记录' }}</text><text class="v-mono" selectable>权重路径：{{ model.path }}</text><text>有序类别：{{ (model.classes || []).join(', ') }}</text><text>置信度 {{ model.conf_threshold }} · IoU {{ model.iou_threshold }}</text><text v-if="model.verified_at" class="v-muted">验证：{{ time(model.verified_at) }}</text><text class="v-mono" selectable>SHA256：{{ model.sha256 }}</text><text class="v-caption">登记指标，非本应用精度验证</text><text class="v-code" selectable>{{ pretty(model.metrics) }}</text><view class="v-actions"><button v-if="isAdmin" class="v-button v-primary" :disabled="locked || (model.active && state?.model_ready)" :loading="busy === `activate-${model.id}`" @click="activateModel(model)">{{ model.active ? '重新验证激活' : '验证并激活' }}</button><button v-if="isAdmin && !model.active" class="v-button v-danger" :disabled="locked" :loading="busy === `delete-${model.id}`" @click="deleteModel(model)">删除登记</button></view></view>
        </view>
        <view v-if="pagination.models.total > 1" class="v-pager"><button class="v-button v-secondary" :disabled="pagination.models.page <= 1" @click="changePage('models', -1)">上一页</button><text>{{ pagination.models.page }} / {{ pagination.models.total }}</text><button class="v-button v-secondary" :disabled="pagination.models.page >= pagination.models.total" @click="changePage('models', 1)">下一页</button></view>
        <text class="v-caption">登记不等于激活；激活影响所有批次，需确认。</text>
        <view class="v-tools"><button v-if="isAdmin" class="v-card v-tool-button" @click="openModelView('dataset')"><view class="v-tool-icon"><AppIcon name="check" :size="20" /></view><view class="v-grow"><text class="v-title">数据集校验</text><text class="v-muted v-small">检查结构与标签，不训练</text></view><AppIcon name="chevron" :size="20" /></button><button class="v-card v-tool-button" @click="openModelView('experiments')"><view class="v-tool-icon"><AppIcon name="chart" :size="20" /></view><view class="v-grow"><text class="v-title">外部评估</text><text class="v-muted v-small">查看{{ isAdmin ? '与导入' : '' }}真实评估记录</text></view><AppIcon name="chevron" :size="20" /></button></view>
      </template>

      <view v-else-if="modelView === 'register' && isAdmin" class="v-card v-form-card">
        <text class="v-hint">使用服务器 models/ 内已有的 .pt / .onnx 权重，不是手机路径；类别顺序须与权重一致。</text>
        <view class="v-form-grid">
          <view class="v-field"><text class="v-label">模型名称 *</text><input v-model="modelForm.name" class="v-input" maxlength="100" :disabled="locked" aria-label="模型名称" placeholder="真实模型名称" /></view>
          <view class="v-field"><text class="v-label">版本 *</text><input v-model="modelForm.version" class="v-input" maxlength="80" :disabled="locked" aria-label="模型版本" placeholder="真实版本" /></view>
          <view class="v-field v-full"><text class="v-label">服务器权重路径 *</text><input v-model="modelForm.path" class="v-input" :disabled="locked" aria-label="服务器权重路径" placeholder="models/实际权重.pt" /></view>
          <view class="v-field v-full"><text class="v-label">有序类别 *</text><textarea v-model="modelForm.classes" class="v-textarea v-short-area" maxlength="-1" :disabled="locked" aria-label="有序类别" placeholder="按权重顺序填写，逗号分隔" /></view>
          <view class="v-field v-full"><text class="v-label">许可 / 使用授权 *</text><input v-model="modelForm.license" class="v-input" :disabled="locked" aria-label="许可或使用授权" placeholder="实际许可或待确认说明" /></view>
          <view class="v-field"><text class="v-label">置信度阈值 *</text><input v-model="modelForm.conf" class="v-input" type="digit" :disabled="locked" aria-label="置信度阈值" /><text class="v-caption">大于 0，小于 1</text></view>
          <view class="v-field"><text class="v-label">IoU 阈值 *</text><input v-model="modelForm.iou" class="v-input" type="digit" :disabled="locked" aria-label="IoU 阈值" /><text class="v-caption">大于 0，小于 1</text></view>
          <view class="v-field v-full"><text class="v-label">真实指标 JSON · 可选</text><textarea v-model="modelForm.metrics" class="v-textarea v-mono" maxlength="50000" :disabled="locked" aria-label="真实模型指标 JSON" placeholder="仅填写已有评估对象，可留空" /></view>
        </view>
        <button class="v-button v-primary" :disabled="locked" :loading="busy === 'register'" @click="registerModel">登记模型，不自动激活</button>
      </view>

      <template v-else-if="modelView === 'dataset' && isAdmin">
        <view class="v-card v-form-card"><text class="v-hint">检查服务器数据集的分区、标签和跨分区重复图片，不上传手机数据，不执行训练。</text><view class="v-form-grid"><view class="v-field v-full"><text class="v-label">服务器数据集路径 *</text><input v-model="datasetForm.path" class="v-input" :disabled="locked" aria-label="服务器数据集路径" placeholder="datasets/实际数据集目录" /></view><view class="v-field v-full"><text class="v-label">有序类别 *</text><textarea v-model="datasetForm.classes" class="v-textarea v-short-area" maxlength="-1" :disabled="locked" aria-label="数据集有序类别" placeholder="与标签 class_id 顺序一致，逗号分隔" /></view></view><button class="v-button v-primary" :disabled="locked" :loading="busy === 'dataset'" @click="validateDataset">开始校验</button></view>
        <view v-if="datasetResult" class="v-card v-result"><view class="v-row"><text class="v-title">校验结果</text><text :class="['v-chip', datasetResult.valid ? 'positive' : 'negative']">{{ datasetResult.valid ? '校验通过' : '未通过' }}</text></view><view class="v-dataset-counts"><view v-for="(count, split) in datasetResult.counts || {}" :key="split"><text class="v-count-value">{{ count }}</text><text class="v-caption">{{ split }} 图片</text></view></view><text class="v-muted v-small">{{ datasetResult.errors?.length || 0 }} 项结构 / 标签错误 · {{ datasetResult.cross_split_duplicates?.length || 0 }} 对跨分区重复</text><button class="v-button v-secondary" :aria-expanded="datasetDetailsOpen" @click="datasetDetailsOpen = !datasetDetailsOpen">{{ datasetDetailsOpen ? '收起详情' : '查看校验详情' }}</button><view v-if="datasetDetailsOpen" class="v-detail"><text class="v-mono" selectable>{{ datasetResult.path }}</text><text class="v-muted">{{ time(datasetResult.at) }}</text><text v-if="!datasetIssues.length">无结构 / 标签错误，未发现跨分区完全重复图片。</text><view v-for="(issue, index) in pagination.issues.items" :key="index" class="v-box"><text class="v-error-text">{{ issue.label }}</text><text selectable>{{ issue.text }}</text></view><view v-if="pagination.issues.total > 1" class="v-pager"><button class="v-button v-secondary" :disabled="pagination.issues.page <= 1" @click="changePage('issues', -1)">上一页</button><text>{{ pagination.issues.page }} / {{ pagination.issues.total }}</text><button class="v-button v-secondary" :disabled="pagination.issues.page >= pagination.issues.total" @click="changePage('issues', 1)">下一页</button></view><text class="v-caption">服务端最多返回 200 项错误、200 对重复。{{ datasetResult.note }}</text></view></view>
      </template>

      <template v-else-if="modelView === 'experiments'">
        <view class="v-toolbar"><text class="v-muted v-small">{{ experiments.length }} 项 · 每页 4 项</text><view class="v-inline"><button class="v-icon-button" aria-label="刷新外部评估" :disabled="locked" :loading="loading" @click="refresh"><AppIcon name="refresh" :size="20" /></button><button v-if="isAdmin" class="v-button v-primary v-compact" @click="openModelView('experimentForm')"><AppIcon name="plus" :size="20" />新增评估</button></view></view>
        <text class="v-hint">外部导入，未经本应用独立验证，不代表训练或准确率验收结果。</text>
        <view v-if="!experiments.length" class="v-card v-empty"><AppIcon name="chart" :size="28" /><text class="v-title">{{ loading ? '正在读取评估…' : '暂无外部评估' }}</text><text class="v-muted">仅展示有来源的真实评估。</text></view>
        <view v-for="experiment in pagination.experiments.items" :key="experiment.id" class="v-card v-list-card"><button class="v-list-toggle" :aria-expanded="openedExperiment === experiment.id" @click="openedExperiment = openedExperiment === experiment.id ? null : experiment.id"><view class="v-grow"><view class="v-row"><text class="v-title">{{ experiment.name }}</text><text class="v-chip neutral">{{ experiment.split }}</text></view><text class="v-muted v-small">数据集 {{ experiment.dataset_version }} · 模型 {{ experiment.model_version }}</text><text class="v-caption">{{ time(experiment.at) }} · 外部导入</text></view><AppIcon :name="openedExperiment === experiment.id ? 'close' : 'chevron'" :size="20" /></button><view v-if="openedExperiment === experiment.id" class="v-detail v-inset"><text>导入人：{{ experiment.actor || '未记录' }}</text><text selectable>来源：{{ experiment.source }}</text><text class="v-caption">外部导入 · 未经本应用独立验证</text><text class="v-code" selectable>{{ pretty(experiment.metrics) }}</text></view></view>
        <view v-if="pagination.experiments.total > 1" class="v-pager"><button class="v-button v-secondary" :disabled="pagination.experiments.page <= 1" @click="changePage('experiments', -1)">上一页</button><text>{{ pagination.experiments.page }} / {{ pagination.experiments.total }}</text><button class="v-button v-secondary" :disabled="pagination.experiments.page >= pagination.experiments.total" @click="changePage('experiments', 1)">下一页</button></view>
      </template>

      <view v-else-if="modelView === 'experimentForm' && isAdmin" class="v-card v-form-card">
        <text class="v-hint">导入已有评估，不执行训练；请提供可追溯来源。</text>
        <view class="v-form-grid"><view class="v-field v-full"><text class="v-label">评估名称 *</text><input v-model="experimentForm.name" class="v-input" :disabled="locked" aria-label="评估名称" placeholder="真实评估名称" /></view><view class="v-field"><text class="v-label">数据集版本 *</text><input v-model="experimentForm.dataset_version" class="v-input" :disabled="locked" aria-label="评估数据集版本" placeholder="真实版本" /></view><view class="v-field"><text class="v-label">模型版本 *</text><input v-model="experimentForm.model_version" class="v-input" :disabled="locked" aria-label="评估模型版本" placeholder="对应模型版本" /></view><view class="v-field v-full"><text class="v-label">独立评估分区 *</text><picker :range="splits" :value="splits.indexOf(experimentForm.split)" :disabled="locked" aria-label="独立评估分区" @change="setSplit"><view class="v-input v-picker"><text>{{ experimentForm.split }}</text><text class="v-caption">选择 test / val</text><AppIcon name="chevron" :size="20" /></view></picker></view><view class="v-field v-full"><text class="v-label">真实指标 JSON *</text><textarea v-model="experimentForm.metrics" class="v-textarea v-mono" maxlength="50000" :disabled="locked" aria-label="真实评估指标 JSON" placeholder="填写真实指标对象，值须为数值" /><text class="v-caption">至少一项；精度类指标范围 0–1。</text></view><view class="v-field v-full"><text class="v-label">评估来源 *</text><textarea v-model="experimentForm.source" class="v-textarea v-short-area" maxlength="10000" :disabled="locked" aria-label="评估来源" placeholder="评估工具、报告或可追溯来源" /></view></view>
        <button class="v-button v-primary" :disabled="locked" :loading="busy === 'experiment'" @click="importExperiment">导入外部评估</button>
      </view>
    </template>

    <template v-else-if="section === 'demo'">
      <view class="v-toolbar"><view><text class="v-title">演示识别</text><text class="v-muted v-small">演示数据不代表模型识别效果{{ demoTotal ? ` · 本批次 ${demoTotal} 条记录` : '' }}</text></view><button class="v-icon-button" aria-label="刷新演示病害记录" :disabled="locked" :loading="demoLoading" @click="loadDemo"><AppIcon name="refresh" :size="20" /></button></view>
      <view v-if="!hasBatch" class="v-card v-empty"><text class="v-title">尚未选择批次</text><text class="v-muted">演示识别需要关联种植批次。</text><button class="v-button v-secondary" @click="goToBatchSelection">前往顶部选择批次</button></view>
      <template v-else>
        <view class="v-card v-form-card">
          <text class="v-hint">演示数据不代表模型识别效果：用于演练病害上报、预览与复核流程，不作为模型准确率证据。</text>
          <view class="v-form-grid">
            <view class="v-field v-full">
              <text class="v-label">病害类别 *</text>
              <picker :range="demoCodeNames" :disabled="locked" aria-label="演示病害类别" @change="setDemoCode"><view class="v-input v-picker"><text>{{ demoCodeName || '选择病害类别' }}</text><text class="v-caption">来自病害代码表</text><AppIcon name="chevron" :size="20" /></view></picker>
              <text v-if="!demoCodes.length" class="v-caption">病害代码表为空或未加载，请刷新后再提交。</text>
            </view>
            <view class="v-field v-full">
              <text class="v-label">风险等级 *</text>
              <picker :range="demoRiskLevels" :disabled="locked" aria-label="演示风险等级" @change="setDemoRisk"><view class="v-input v-picker"><text>{{ riskLabel(demoForm.risk_level) }}</text><text class="v-caption">风险等级由人工标注</text><AppIcon name="chevron" :size="20" /></view></picker>
            </view>
            <view class="v-field v-full">
              <text class="v-label">演示图片 *</text>
              <button class="v-button v-secondary" :loading="busy === 'demo-select'" :disabled="locked" @click="chooseDemoImage"><AppIcon name="camera" :size="18" />{{ demoSelected ? '重新选择图片' : '选择图片' }}</button>
              <text v-if="demoSelected" class="v-caption">已选择：{{ demoSelected.name }} · {{ Math.ceil((demoSelected.size || 0) / 1024) }} KB</text>
            </view>
            <view class="v-field v-full">
              <text class="v-label">消息编号 · 自动生成</text>
              <input class="v-input v-mono" :value="demoForm.message_id" disabled aria-label="演示消息编号" />
              <text class="v-caption">重复提交同一消息编号不会生成新记录。</text>
            </view>
          </view>
          <button class="v-button v-primary" :disabled="locked || demoReadonly" :loading="busy === 'demo-upload'" @click="submitDemo">{{ demoReadonly ? '只读账号不可提交演示数据' : '提交演示识别结果' }}</button>
          <view v-if="demoResult" class="v-box">
            <text class="v-title v-small">最近演示结果：{{ demoResult.disease_name || '未记录病害' }}</text>
            <text v-if="demoResult.media_url" class="v-muted">图像已关联，可在「病虫害事件」中查看原图与识别框。</text>
            <text v-if="demoResult.deduplicated">该消息编号已存在，未重复生成记录。</text>
            <text v-if="demoResult.note" class="v-muted">{{ demoResult.note }}</text>
          </view>
        </view>
        <view class="v-card">
          <view class="v-row"><text class="v-title">一键生成合成演示场景</text><button class="v-button v-secondary v-compact" :loading="busy === 'demo-generate'" :disabled="locked || demoReadonly" @click="generateDemo">生成合成演示场景</button></view>
          <text class="v-caption">服务端合成带标注框的演示图像并生成病害事件；合成场景同样不代表模型识别效果。</text>
        </view>
        <view class="v-toolbar"><view><text class="v-title">演示病害记录</text><text class="v-muted v-small">最近 20 条 · 点击查看原图</text></view></view>
        <view v-if="!demoEvents.length" class="v-card v-empty"><AppIcon name="scan" :size="28" /><text class="v-title">{{ demoLoading ? '正在读取演示记录…' : '还没有演示病害记录' }}</text><text class="v-muted">提交演示识别或生成合成场景后，在这里回查记录。</text></view>
        <view v-for="row in demoEvents" :key="row.id" class="v-card v-list-card">
          <view class="v-demo-row">
            <view class="v-grow">
              <view class="v-row"><text class="v-title">#{{ row.id }} {{ row.disease_name || '未记录病害' }}</text><text :class="['v-chip', row.risk_level === 'HIGH' ? 'negative' : row.risk_level === 'MEDIUM' ? 'pending' : 'neutral']">{{ riskLabel(row.risk_level) }}</text><text :class="['v-chip', row.source === 'demo' ? 'neutral' : 'pending']">{{ row.source === 'demo' ? '演示' : (row.source || '来源未标注') }}</text></view>
              <text class="v-muted v-small">{{ time(row.detection_time) }} · {{ diseaseStatusLabel(row.review_status) }} · 告警{{ diseaseStatusLabel(row.alarm_status) }}</text>
            </view>
            <button class="v-button v-secondary v-compact" :disabled="locked" :loading="busy === `demo-preview-${row.id}`" @click="previewDemo(row)">查看原图</button>
          </view>
        </view>
      </template>
    </template>
  </view>
</template>

<style scoped>
.vision-panel { display: flex; flex-direction: column; gap: 12px; min-width: 0; max-width: 100%; background: #f5f7fa; color: #132d25; font-size: 14px; line-height: 1.5; }
.vision-panel view, .vision-panel button, .vision-panel input, .vision-panel textarea { box-sizing: border-box; min-width: 0; max-width: 100%; }
.vision-panel text { overflow-wrap: anywhere; word-break: break-word; }
.vision-panel button { margin: 0; min-height: 40px; font-size: 13px; line-height: 1.45; font-weight: 600; border-radius: 11px; white-space: normal; color: inherit; }
.vision-panel button::after { border: none; }
.vision-panel button[disabled] { opacity: .45; }
.vision-panel button:focus-visible, .vision-panel input:focus-visible, .vision-panel textarea:focus-visible { outline: 2px solid #78a34f; outline-offset: 3px; }
.vision-panel :deep(.section-tabs) { background: #edf0f3; border-color: #e5e9ed; }
.vision-panel :deep(.section-tab) { min-height: 40px; }
.vision-panel :deep(.section-tab.selected) { color: #132d25; }
.v-card { background: #fff; border: 1px solid #e5e9ed; border-radius: 16px; padding: 16px; }
.v-row, .v-toolbar, .v-inline, .v-subhead { display: flex; align-items: center; gap: 8px; }
.v-row, .v-toolbar { justify-content: space-between; }
.v-row { flex-wrap: wrap; }
.v-toolbar { min-height: 44px; padding: 0 2px; }
.v-toolbar > view:first-child { min-width: 0; }
.v-toolbar .v-title, .v-grow > .v-muted, .v-grow > .v-small, .v-toolbar > view > .v-muted { display: block; }
.v-grow { flex: 1; min-width: 0; }
.v-title { font-size: 14px; font-weight: 700; color: #132d25; }
.v-muted { color: #7b8791; }
.v-small { font-size: 12px; }
.v-caption { display: block; color: #697780; font-size: 12px; line-height: 1.6; }
.v-chip { display: inline-flex; align-items: center; gap: 6px; padding: 4px 8px; border-radius: 7px; font-size: 12px; font-weight: 600; line-height: 1.5; }
.v-chip.positive { background: #edf7e4; color: #3d6529; }
.v-chip.pending { background: #fff5e3; color: #94631a; }
.v-chip.negative { background: #fff0ed; color: #b04c3b; }
.v-chip.neutral { background: #f0f3f6; color: #73808a; }
.v-dot { width: 6px; height: 6px; flex-shrink: 0; border-radius: 50%; background: currentColor; }
.vision-panel .v-button { display: flex; align-items: center; justify-content: center; gap: 7px; padding: 11px 14px; min-height: 44px; }
.vision-panel .v-primary { background: #132d25; color: #bbef7b; border: 1px solid #132d25; }
.vision-panel .v-secondary { background: #f4f6f8; color: #344b42; border: 1px solid #e7ebee; }
.vision-panel .v-danger { color: #ae493b; background: #fff3f0; border: 1px solid #f3ddd6; }
.vision-panel .v-compact { padding: 9px 12px; min-height: 40px; font-size: 12px; flex-shrink: 0; }
.vision-panel .v-link { display: inline-flex; align-items: center; justify-content: center; gap: 6px; min-height: 40px; padding: 6px 2px; background: transparent; color: #52675c; font-size: 12px; }
.vision-panel .v-icon-button { display: inline-flex; align-items: center; justify-content: center; flex-shrink: 0; width: 40px; min-height: 40px; padding: 8px; color: #687a70; background: transparent; }
.v-readiness { padding: 6px 14px; }
.v-readiness .v-detail { margin-top: 8px; padding-bottom: 8px; }
.v-capture { display: flex; flex-direction: column; gap: 8px; padding: 18px; }
.v-capture-title { font-size: 18px; line-height: 1.4; font-weight: 700; }
.vision-panel .v-capture-button { width: 100%; margin-top: 6px; min-height: 46px; font-size: 14px; }
.v-capture > .v-caption { font-size: 12px; color: #65736e; }
.v-video { display: flex; flex-direction: column; gap: 2px; padding: 12px 14px; }
.v-video > .v-row:first-child { flex-wrap: nowrap; }
.v-tool-icon, .v-empty-icon { display: flex; align-items: center; justify-content: center; width: 38px; height: 38px; border-radius: 12px; color: #58705f; background: #f0f5ee; flex-shrink: 0; }
.v-shortcuts { display: flex; justify-content: space-around; gap: 10px; }
.v-count { color: #829086; font-variant-numeric: tabular-nums; }
.v-empty { display: flex; flex-direction: column; align-items: center; gap: 10px; padding: 28px 18px; text-align: center; font-size: 12px; }
.v-empty .v-button { margin-top: 6px; }
.v-list-card { padding: 0; }
.vision-panel .v-list-toggle { display: flex; align-items: center; gap: 10px; width: 100%; text-align: left; background: transparent; padding: 14px; border-radius: 16px; font-weight: 400; }
.v-list-toggle .v-row { margin-bottom: 5px; align-items: flex-start; }
.v-list-toggle .v-row > .v-title { flex: 1; }
.v-list-toggle .v-row > .v-chip { flex-shrink: 0; }
.v-list-toggle .v-small { margin-top: 3px; }
.v-detail { display: flex; flex-direction: column; gap: 10px; padding-top: 12px; border-top: 1px solid #edf0f2; font-size: 12px; line-height: 1.6; }
.v-inset { margin: 0 14px 14px; }
.v-two-actions { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; }
.v-box { display: flex; flex-direction: column; gap: 4px; border-left: 2px solid #bfd6b2; padding: 10px 12px; background: #f5f8f4; border-radius: 0 8px 8px 0; }
.v-mono { font-family: ui-monospace, SFMono-Regular, Consolas, monospace; font-size: 11px; overflow-wrap: anywhere; word-break: break-all; }
.v-code { display: block; padding: 12px; border-radius: 9px; background: #f5f7fa; white-space: pre-wrap; font: 11px/1.7 ui-monospace, SFMono-Regular, Consolas, monospace; word-break: break-all; }
.v-pager { display: flex; align-items: center; justify-content: space-between; gap: 8px; padding: 2px 0; color: #7b8791; font-size: 11px; }
.v-pager > text { flex-shrink: 0; }
.vision-panel .v-pager .v-button { min-height: 40px; padding: 9px 13px; font-size: 12px; }
.v-job-actions { display: flex; justify-content: flex-end; margin: 0 14px 12px; }
.v-actions { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; margin-top: 8px; }
.v-demo-row { display: flex; align-items: flex-start; gap: 10px; padding: 14px; }
.v-demo-row .v-grow { display: flex; flex-direction: column; gap: 5px; }
.v-demo-row > .v-button { flex-shrink: 0; }
.v-demo-row .v-row { flex-wrap: wrap; }
.v-error-text { color: #ad4e3e; }
.v-subhead { justify-content: space-between; min-height: 40px; }
.v-subhead > .v-title { font-size: 14px; }
.v-tools { display: flex; flex-direction: column; gap: 8px; }
.vision-panel .v-tool-button { display: flex; align-items: center; text-align: left; gap: 10px; padding: 12px 14px; border-radius: 16px; font-weight: 400; }
.v-tool-button .v-title { display: block; margin-bottom: 2px; }
.v-hint { display: block; padding: 10px 12px; background: #eef2f4; color: #75828a; border-radius: 10px; font-size: 12px; line-height: 1.6; }
.v-form-card { display: flex; flex-direction: column; gap: 16px; }
.v-form-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 14px 10px; }
.v-full { grid-column: 1 / -1; }
.v-field { display: flex; flex-direction: column; gap: 6px; }
.v-label { display: block; font-size: 12px; color: #56675f; font-weight: 600; }
.vision-panel .v-input, .vision-panel .v-textarea { width: 100%; border: 1px solid #e5e9ed; background: #f7f9fb; color: #263f35; border-radius: 10px; padding: 10px 11px; font-size: 13px; line-height: 1.6; }
.vision-panel .v-input { height: 44px; min-height: 44px; }
.vision-panel .v-textarea { height: 122px; min-height: 122px; }
.vision-panel .v-short-area { height: 76px; min-height: 76px; }
.v-picker { display: flex; align-items: center; justify-content: space-between; gap: 6px; }
.v-result { display: flex; flex-direction: column; gap: 12px; }
.v-dataset-counts { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; }
.v-dataset-counts > view { padding: 10px 8px; background: #f7f9fb; border-radius: 10px; text-align: center; }
.v-count-value { display: block; font-size: 20px; font-weight: 700; }
.v-notice { display: flex; align-items: flex-start; gap: 8px; padding: 10px 10px 10px 12px; border-radius: 12px; font-size: 12px; border: 1px solid transparent; }
.v-notice > :first-child { flex-shrink: 0; margin-top: 3px; }
.v-notice .v-grow { padding-top: 2px; }
.v-notice .v-icon-button { margin-top: -6px; margin-right: -6px; }
.v-notice-error { background: #fff3f0; color: #a54a39; border-color: #f3dfd9; }
.v-notice-success { background: #edf8e6; color: #456937; border-color: #deedd5; }
@media (max-width: 359px) {
  .v-card { padding: 13px; }
  .v-list-card { padding: 0; }
  .v-capture { padding: 15px; }
  .v-capture-title { font-size: 18px; }
  .v-video { padding: 10px 12px; }
  .v-video .v-title { font-size: 14px; }
  .vision-panel .v-compact { padding: 9px 10px; }
  .v-form-grid { gap: 12px 8px; }
  .vision-panel .v-input { padding-left: 9px; padding-right: 9px; }
}
</style>
