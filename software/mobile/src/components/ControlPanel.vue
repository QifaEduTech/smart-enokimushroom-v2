<script setup>
import { computed, onMounted, onBeforeUnmount, reactive, ref, watch } from 'vue'
import { request, chooseFile, upload } from '../services/api.js'
import { metric, sourceLabel, statusLabel, timeLabel, errorMessage } from '../utils/format.mjs'
import AppIcon from './AppIcon.vue'
import SectionTabs from './SectionTabs.vue'
const props = defineProps({ batchId: [Number, String], overview: Object, isAdmin: Boolean, initialSection: String, userRole: String })
const section = ref(props.initialSection || 'environment'), showScenario = ref(false), showEnvironmentHelp = ref(false), showRecipeHelp = ref(false), showReplay = ref(false), showControlHelp = ref(false)
watch(() => props.initialSection, value => { if (['environment','control','alarms','recipe','v2'].includes(value)) section.value = value })
const readonly = computed(() => props.userRole === 'viewer')
const alarmFilter = ref('active'), alarmPage = ref(1), expandedAlarm = ref(null), expandedCommand = ref(null), showAllCommands = ref(false)
const filteredAlarms = computed(() => alarms.value.filter(row => alarmFilter.value === 'all' || !['closed', 'false_positive'].includes(row.status)))
const alarmPageCount = computed(() => Math.max(1, Math.ceil(filteredAlarms.value.length / 3)))
const currentAlarmPage = computed(() => Math.min(alarmPage.value, alarmPageCount.value))
const visibleAlarms = computed(() => filteredAlarms.value.slice((currentAlarmPage.value - 1) * 3, currentAlarmPage.value * 3))
const visibleCommands = computed(() => showAllCommands.value ? commands.value : commands.value.slice(0, 3))
const metricIcons = { temperature: 'thermometer', humidity: 'droplet', co2: 'wind', lux: 'sun' }
const recipeLabels = { temperature_max: '温度上限（°C）', humidity_min: '湿度下限（%）', humidity_recover: '湿度恢复（%）', co2_max: 'CO₂上限（ppm）', co2_recover: 'CO₂恢复（ppm）', lux_min: '光照下限（lx，0为关闭）', lux_recover: '光照恢复（lx）', hold_seconds: '超限保持（秒）', cooldown_seconds: '指令冷却（秒）' }
const emit = defineEmits(['refresh', 'unauthorized'])
const local = ref(props.overview || null), telemetry = ref([]), alarms = ref([]), showAllSamples = ref(false)
const loading = ref(false), busy = ref(''), error = ref(''), success = ref('')
const mode = ref(''), scenario = ref(''), device = ref('fan'), commandValue = ref('')
const filterOpen = ref(false), orgs = ref([]), monitorOnlyBatch = ref(true), monitorOrg = ref(null), monitorDevice = ref(''), monitorStart = ref(''), monitorEnd = ref(''), trendMetric = ref('co2')
const v2Device = ref('fan'), v2Duty = ref('60'), v2Reason = ref('人工操作'), v2Rgb = reactive({ brightness: 80, color: '#FFD24D', program: 'solid' }), v2Base = reactive({ angle: 18, direction: 'cw', speed: 10 }), v2Hum = reactive({ action: 'on', target: 80 }), v2Cooler = ref('22')
const v2Devices = ['fan','light','rgb','base','humidifier','cooler'], v2DeviceNames = ['风机','补光灯','RGB补光灯','旋转底座','加湿器','温控']
const recipeForm = reactive({}), recipeReady = ref(false), recipeInfo = ref(null), drafts = reactive({})
const batch = computed(() => local.value?.batch || {})
const latest = computed(() => local.value?.latest)
const commands = computed(() => (local.value?.commands || []).filter(row => String(row.batch_id) === String(props.batchId)))
const modes = ['AUTO', 'MANUAL', 'PAUSED'], modeNames = ['自动控制', '手动控制', '暂停控制']
const scenarios = ['NORMAL', 'LOW_HUMIDITY', 'HIGH_CO2', 'HIGH_TEMP', 'OFFLINE', 'COMMAND_TIMEOUT', 'RECOVERY']
const scenarioNames = ['正常', '低湿度', '高二氧化碳', '高温', '离线', '指令超时', '恢复']
const devices = ['fan', 'humidifier', 'light', 'cooler'], deviceNames = ['风机', '加湿器', '灯光', '制冷器']
const risks = ['PENDING', 'LOW', 'MEDIUM', 'HIGH'], riskNames = ['待人工判断', '低风险', '中风险', '高风险']
const metrics = [{ key: 'temperature', label: '温度', unit: ' °C' }, { key: 'humidity', label: '湿度', unit: ' %' }, { key: 'co2', label: '二氧化碳', unit: ' ppm' }, { key: 'lux', label: '光照', unit: ' lx' }]
const trendRows = computed(() => telemetry.value.slice(0,24).reverse())
const trendMax = computed(() => Math.max(1, ...trendRows.value.map(row => Number(row[trendMetric.value]) || 0)))
const recipeFields = [
  { key: 'temperature_max', label: '温度上限（°C，5–40）', min: 5, max: 40 },
  { key: 'humidity_min', label: '湿度下限（%，0–99）', min: 0, max: 99 },
  { key: 'humidity_recover', label: '湿度恢复阈值（%，1–100）', min: 1, max: 100 },
  { key: 'co2_max', label: 'CO₂上限（ppm，400–8000）', min: 400, max: 8000 },
  { key: 'co2_recover', label: 'CO₂恢复阈值（ppm，0–8000）', min: 0, max: 8000 },
  { key: 'lux_min', label: '光照下限（lx，0–20000；0为关闭自动补光）', min: 0, max: 20000 },
  { key: 'lux_recover', label: '光照恢复阈值（lx，0–20000）', min: 0, max: 20000 },
  { key: 'hold_seconds', label: '连续超限保持时间（秒，0–300整数）', min: 0, max: 300, integer: true },
  { key: 'cooldown_seconds', label: '指令冷却时间（秒，5–600整数）', min: 5, max: 600, integer: true }
]
const clock = ref(Date.now())
let alive = true, clockTimer
watch(filterOpen, value => { if (value && !orgs.value.length && alive) request('/api/orgs').then(rows => { if (alive) orgs.value = rows }).catch(fail) })
onMounted(() => { clockTimer = setInterval(() => { clock.value = Date.now() }, 1000) })
onBeforeUnmount(() => { alive = false; clearInterval(clockTimer) })
function fail(e) {
  if (e?.status === 401 || e?.statusCode === 401) emit('unauthorized')
  if (alive) error.value = e?.message || errorMessage(e)
}
function modeLabel(value) { return modeNames[modes.indexOf(value)] || value || '未设置' }
function deviceLabel(value) { return deviceNames[devices.indexOf(value)] || value }
function fresh(sample = latest.value) {
  const at = Number(sample?.at)
  const now = Math.max(clock.value, Date.now()) / 1000
  return sample?.quality === 'VALID' && Number.isFinite(at) && at > 0 && now >= at && now - at <= 20
}
function controlReason() {
  if (!batch.value.id) return '尚未取得当前批次状态。'
  if (batch.value.archived) return '批次已归档，不可控制。请先在批次管理解除归档。'
  if (batch.value.source === 'replay') return '历史回放仅供分析，禁止发送设备指令。'
  if (batch.value.mode !== 'MANUAL') return '发送人工指令前须切换到手动模式。'
  if (!fresh()) return '没有20秒内的新鲜有效采样，禁止控制。请刷新确认采样；离线、未来和过期采样均无效。'
  return ''
}
const blocked = computed(() => { void local.value; return controlReason() })
function actionsFor(status) {
  if (status === 'open') return ['ack', 'resolve', 'false_positive']
  if (status === 'acknowledged') return ['resolve', 'false_positive']
  if (status === 'resolved' || status === 'recovered') return ['close']
  return []
}
const actionName = action => ({ ack: '确认告警', resolve: '标记已处置', false_positive: '标记误报', close: '关闭告警' })[action] || action
async function load() {
  if (!props.batchId || loading.value) return
  loading.value = true; error.value = ''
  try {
    const base = `/api/batches/${props.batchId}`
    const [overview, samples, recipe, alarmRows] = await Promise.all([
      request(`${base}/overview`), request(`${base}/telemetry?limit=100`), request(`${base}/recipe`), request(`/api/alarms?batch_id=${props.batchId}`)
    ])
    if (!alive) return
    local.value = overview
    telemetry.value = samples.filter(row => String(row.batch_id) === String(props.batchId)).sort((a, b) => b.at - a.at)
    alarms.value = alarmRows.filter(row => String(row.batch_id) === String(props.batchId))
    recipeInfo.value = recipe
    if (!recipeReady.value) {
      for (const field of recipeFields) recipeForm[field.key] = recipe[field.key] == null ? '' : String(recipe[field.key])
      recipeForm.note = ''
      recipeReady.value = true
    }
    for (const row of alarms.value) if (!drafts[row.id]) drafts[row.id] = { note: '', risk: 'PENDING' }
  } catch (e) { fail(e) } finally { if (alive) loading.value = false }
}
async function perform(key, action) {
  if (busy.value || loading.value || !props.batchId) return
  busy.value = key; error.value = ''; success.value = ''
  try { await action() } catch (e) { fail(e) } finally { if (alive) busy.value = '' }
}
function confirm(title, content) {
  return new Promise(resolve => uni.showModal({ title, content, success: result => resolve(result.confirm === true), fail: () => resolve(false) }))
}
async function afterWrite(message) {
  if (alive) { success.value = message; await load() }
  emit('refresh')
}
function changeMode() {
  return perform('mode', async () => {
    const target = mode.value
    if (!modes.includes(target)) throw new Error('请选择目标控制模式')
    if (batch.value.archived) throw new Error('归档批次不可切换控制模式')
    if (!await confirm('确认切换控制模式', `切换为${modeLabel(target)}将重置输出状态、超限计时并作废未完成指令。自动模式会按软件演示配方执行，暂停模式停止模拟采样。是否继续？`)) return
    if (!alive) return
    await request(`/api/batches/${props.batchId}`, { method: 'PATCH', data: { mode: target } })
    await afterWrite('模式已切换，旧指令已作废。')
  })
}
function changeScenario() {
  return perform('scenario', async () => {
    const target = scenario.value
    if (batch.value.source !== 'simulated' || batch.value.archived) throw new Error('仅未归档模拟批次可切换场景')
    if (!scenarios.includes(target)) throw new Error('请选择目标模拟场景')
    if (!await confirm('确认切换模拟场景', '模拟场景会重置软件模拟状态并作废未完成指令，不代表真实菌房环境。是否继续？')) return
    if (!alive) return
    await request(`/api/batches/${props.batchId}`, { method: 'PATCH', data: { scenario: target } })
    await afterWrite('模拟场景已切换。')
  })
}
function numberValue(raw, label, min, max, integer = false) {
  const text = String(raw ?? '').trim()
  if (!text || !/^(?:\d+(?:\.\d*)?|\.\d+)$/.test(text)) throw new Error(`${label}请填写有效数值`)
  const value = Number(text)
  if (!Number.isFinite(value) || value < min || value > max || (integer && !Number.isInteger(value))) throw new Error(`${label}超出允许范围或不是要求的整数`)
  return value
}
function sendCommand() {
  return perform('command', async () => {
    const selected = device.value
    const value = numberValue(commandValue.value, '指令目标值（0–100整数）', 0, 100, true)
    if (!devices.includes(selected)) throw new Error('请选择有效执行器')
    if (controlReason()) throw new Error(controlReason())
    if (commands.value.some(row => row.device === selected && row.status === 'dispatched')) throw new Error('该执行器已有待回执指令，请先刷新查看执行状态')
    if (!await confirm('确认发送人工指令', `${deviceLabel(selected)}目标值为 ${value}%。当前来源：${sourceLabel(batch.value.source)}。设备采集来源可能控制真实执行器，是否继续？`)) return
    // The confirmation can remain open past the sample TTL; validate again before sending.
    if (!alive) return
    if (controlReason()) throw new Error(controlReason())
    await request(`/api/batches/${props.batchId}/commands`, { method: 'POST', data: { device: selected, value } })
    await afterWrite('指令已发送，等待回执；发送成功不等于执行成功。')
  })
}
function saveRecipe() {
  return perform('recipe', async () => {
    if (batch.value.archived) throw new Error('归档批次不可修改控制配方')
    const data = {}
    for (const field of recipeFields) data[field.key] = numberValue(recipeForm[field.key], field.label, field.min, field.max, field.integer)
    data.note = (recipeForm.note || '').trim()
    if (!data.note || data.note.length > 500) throw new Error('请填写1至500字的实际修改依据，不可只填空格')
    if (data.humidity_recover <= data.humidity_min || data.co2_recover >= data.co2_max) throw new Error('湿度恢复值须大于湿度下限，CO₂恢复值须小于CO₂上限，形成有效回差')
    if (data.lux_min > 0 && data.lux_recover <= data.lux_min) throw new Error('光照恢复阈值须大于光照下限，形成有效回差')
    if (data.lux_min === 0 && data.lux_recover !== 0) throw new Error('光照下限为0表示关闭自动补光，恢复阈值也须为0')
    if (!await confirm('确认更新演示配方', '此配方来自软件模拟，不是农艺标准。保存将增加版本并作废旧指令。请确认修改依据及阈值已核对。')) return
    if (!alive) return
    await request(`/api/batches/${props.batchId}/recipe`, { method: 'POST', data })
    await afterWrite('配方已保存并增加版本；输入草稿保留，旧指令已作废。')
  })
}
function review(row, action) {
  return perform(`alarm-${row.id}`, async () => {
    if (!actionsFor(row.status).includes(action)) throw new Error('当前告警状态不允许此动作，请刷新')
    const note = drafts[row.id]?.note.trim() || ''
    if (!note || note.length > 1000) throw new Error('请填写1至1000字的告警处理依据，不可只填空格')
    const data = { action, note }
    if (String(row.type).startsWith('VISION:')) data.risk_level = drafts[row.id].risk
    if (!await confirm('确认告警处理', `将对告警 #${row.id} 执行“${actionName(action)}”。处理说明会写入审计历史，是否继续？`)) return
    if (!alive) return
    await request(`/api/alarms/${row.id}/review`, { method: 'POST', data })
    await afterWrite('告警处理已保存，备注草稿保留。')
  })
}
function importReplay() {
  return perform('replay', async () => {
    if (batch.value.source !== 'replay' || batch.value.archived) throw new Error('仅未归档的回放来源批次可导入CSV')
    const selected = await chooseFile({ kind: 'document', extensions: ['csv'], maxSize: 2 * 1024 * 1024 })
    if (!selected || !alive) return
    if (!/\.csv$/i.test(selected.name || '')) throw new Error('请选择.csv文件')
    if (selected.size > 2 * 1024 * 1024) throw new Error('CSV文件不能超过2MB')
    if (!await confirm('确认导入历史采样', `将导入 ${selected.name} 到当前批次。回放只用于历史分析，不能发送控制指令。`)) return
    if (!alive) return
    const result = await upload(`/api/batches/${props.batchId}/replay`, selected)
    await afterWrite(`CSV已处理，后端返回 ${result.rows} 行；重复文件按采样标识去重。`)
  })
}
async function applyMonitorFilters() {
  return perform('monitor-filter', async () => {
    const params = new URLSearchParams()
    if (monitorOnlyBatch.value && props.batchId) params.set('batch_id', String(props.batchId))
    if (!monitorOnlyBatch.value && monitorOrg.value) params.set('org_id', String(monitorOrg.value))
    if (monitorDevice.value.trim()) params.set('device_code', monitorDevice.value.trim())
    if (monitorStart.value) params.set('start', monitorStart.value)
    if (monitorEnd.value) params.set('end', monitorEnd.value)
    params.set('limit','200')
    const result = await request(`/api/telemetry?${params.toString()}`)
    telemetry.value = (result.items || []).slice().sort((a,b) => b.at-a.at)
    success.value = `已加载 ${result.total ?? telemetry.value.length} 条采样`
  })
}
function v2Payload() {
  const reason = v2Reason.value.trim()
  if (!reason) throw new Error('请填写操作理由')
  if (v2Device.value === 'fan' || v2Device.value === 'light') return { action:'duty', params:{ duty:numberValue(v2Duty.value,'占空比',0,100,true) }, reason }
  if (v2Device.value === 'rgb') {
    const brightness=numberValue(v2Rgb.brightness,'RGB亮度',0,100,true)
    if (!/^#[0-9A-Fa-f]{6}$/.test(v2Rgb.color)) throw new Error('RGB颜色须为#RRGGBB')
    return { action:'config', params:{ brightness, color:v2Rgb.color, program:v2Rgb.program }, reason }
  }
  if (v2Device.value === 'base') {
    const raw=numberValue(v2Base.angle,'转动角度',0,360)
    const angle=Math.round(raw/1.8)*1.8
    if (Math.abs(angle-raw)>1e-6) throw new Error('角度须为1.8°步距整数倍')
    return { action:'move', params:{ angle, direction:v2Base.direction, speed:numberValue(v2Base.speed,'速度',1,90,true) }, reason }
  }
  if (v2Device.value === 'humidifier') return v2Hum.action==='auto' ? { action:'auto', params:{ target_humidity:numberValue(v2Hum.target,'目标湿度',60,95,true) }, reason } : { action:v2Hum.action, params:{}, reason }
  return { action:'target', params:{ target:numberValue(v2Cooler.value,'目标温度',5,35) }, reason }
}
function sendV2(extra) {
  return perform('v2', async () => {
    if (readonly.value) throw new Error('只读账号不能下发控制指令')
    if (controlReason()) throw new Error(controlReason())
    const payload = extra || v2Payload()
    if (!await confirm('确认结构化控制', `${v2DeviceNames[v2Devices.indexOf(v2Device.value)]} · ${payload.action} · ${JSON.stringify(payload.params)}\n操作理由：${payload.reason}`)) return
    if (!alive || controlReason()) return
    await request(`/api/batches/${props.batchId}/commands/v2`, { method:'POST', data:{ device:v2Device.value, ...payload } })
    await afterWrite('指令已下发，等待终端回执；发送成功不等于执行成功。')
  })
}
onMounted(load)
</script>

<template>
  <view class="panel stack control-workspace">
    <view class="workspace-toolbar"><view class="sample-status"><view class="sample-dot" :class="{ 'is-fresh': fresh() }" /><text>{{ !latest ? '尚无采样' : fresh() ? '采样有效' : '采样无效' }}</text></view><button class="secondary refresh-button" :disabled="loading || !!busy || !batchId" :loading="loading" @click="load"><AppIcon name="refresh" :size="16" />手动刷新</button></view>
    <SectionTabs v-model="section" :items="[{value:'environment',label:'环境'},{value:'v2',label:'结构控制'},{value:'control',label:'模式'},{value:'alarms',label:'告警'},{value:'recipe',label:'配方'}]" />
    <text v-if="error" class="notice error">{{ error }}</text><text v-if="success" class="notice success">{{ success }}</text>
    <text v-if="!batchId" class="empty">请先选择批次。</text>
    <template v-else>
      <text v-if="loading" class="small muted">正在读取当前批次数据…</text>

      <template v-if="section === 'environment'">
        <view class="metric-grid environment-grid"><view v-for="m in metrics" :key="m.key" class="metric-card"><view class="metric-heading"><text class="field-label">{{ m.label }}</text><AppIcon :name="metricIcons[m.key]" :size="18" /></view><text class="metric-value">{{ latest && fresh() ? metric(latest[m.key]) : '—' }}<text class="metric-unit">{{ m.unit }}</text></text></view></view>
        <view class="sample-info"><text class="small muted">{{ modeLabel(batch.mode) }}<text v-if="batch.archived"> · 已归档</text> · {{ sourceLabel(latest?.source || batch.source) }}</text><text v-if="latest" class="small muted">{{ timeLabel(latest.at) }} · {{ latest.quality || '未知质量' }}</text><text v-else class="small muted">{{ batch.source === 'device' ? '等待真实硬件接入' : batch.source === 'replay' ? '请导入历史CSV' : '等待后端采样' }}</text></view>
        <button class="text-button auxiliary-toggle" @click="filterOpen=!filterOpen"><AppIcon name="sliders" :size="16" />组合筛选与趋势<text>{{ filterOpen?'收起':'展开' }}</text></button>
        <view v-if="filterOpen" class="card stack monitor-filter"><view class="form-grid"><view class="field"><text class="field-label">开始日期</text><input v-model="monitorStart" class="input" type="date" /></view><view class="field"><text class="field-label">结束日期</text><input v-model="monitorEnd" class="input" type="date" /></view></view><view class="row"><text class="small muted">仅当前批次</text><button :class="monitorOnlyBatch?'primary':'secondary'" @click="monitorOnlyBatch=!monitorOnlyBatch">{{ monitorOnlyBatch?'是':'否' }}</button></view><view v-if="!monitorOnlyBatch" class="field"><text class="field-label">组织</text><picker :range="orgs.map(x=>x.name)" :value="Math.max(0,orgs.findIndex(x=>x.id===monitorOrg))" @change="monitorOrg=orgs[Number($event.detail.value)]?.id??null"><view class="input">{{ orgs.find(x=>x.id===monitorOrg)?.name||'全部组织' }}</view></picker></view><view class="field"><text class="field-label">设备编号</text><input v-model="monitorDevice" class="input" placeholder="留空查询全部设备" /></view><button class="primary" :loading="busy==='monitor-filter'" @click="applyMonitorFilters">查询历史</button><view class="metric-switch"><button v-for="m in metrics" :key="m.key" :class="{active:trendMetric===m.key}" @click="trendMetric=m.key">{{ m.label }}</button></view><view class="trend-bars"><view v-for="row in trendRows" :key="row.id" class="trend-col"><view class="trend-bar" :style="{height:`${Math.max(4,Number(row[trendMetric]||0)/trendMax*64)}px`}" /><text>{{ timeLabel(row.at).slice(5,16) }}</text></view></view></view>
        <view class="card sample-history">
          <view class="section-head"><text class="section-title">最近采样</text><button class="text-button" @click="showAllSamples = !showAllSamples">{{ showAllSamples ? '收起' : '更多历史' }}<AppIcon :name="showAllSamples ? 'close' : 'chevron'" :size="14" /></button></view>
          <text v-if="!telemetry.length" class="empty small">暂无历史采样</text>
          <view v-for="row in (showAllSamples ? telemetry : telemetry.slice(0,3))" :key="row.id" class="sample-row"><view class="sample-row-heading"><text>{{ timeLabel(row.at) }}</text><text class="muted">{{ sourceLabel(row.source) }} · {{ row.quality || '未知' }}</text></view><view class="sample-values"><text v-for="m in metrics" :key="m.key">{{ m.label }} {{ metric(row[m.key], m.unit) }}</text></view></view>
          <text v-if="showAllSamples" class="small muted">最多100条真实历史记录，不作为实时控制依据。</text>
        </view>
        <button v-if="batch.source === 'replay'" class="secondary auxiliary-toggle" @click="showReplay = !showReplay"><AppIcon name="upload" :size="16" />CSV历史回放<text>{{ showReplay ? '收起' : '导入' }}</text></button>
        <view v-if="batch.source === 'replay' && showReplay" class="card stack"><text class="section-title">导入历史采样</text><text class="small muted">UTF-8 CSV · ≤2MB · 1–5000行</text><text class="code small">captured_at,temperature,humidity,co2,lux</text><text class="small muted">captured_at为Unix秒：一年前至未来60秒内。温度−20–80、湿度0–100、CO₂ 0–10000、光照0–20000。未来采样无效，回放不可控制。</text><button class="secondary" :disabled="!!busy || loading || batch.archived" :loading="busy === 'replay'" @click="importReplay">选择并导入CSV</button></view>
        <button class="text-button auxiliary-toggle" @click="showEnvironmentHelp = !showEnvironmentHelp"><AppIcon name="clock" :size="16" />采样与安全说明<text>{{ showEnvironmentHelp ? '收起' : '查看' }}</text></button>
        <view v-if="showEnvironmentHelp" class="helper-block"><text v-if="latest">接收时间 {{ timeLabel(latest.received_at) }}</text><text>仅手动刷新，不轮询或主动造采样。模拟由后端约5秒推进，暂停/归档不采样。仅20秒内、非未来且质量VALID的采样有效；失效显示“—”，禁止控制。</text><text v-if="batch.source === 'simulated'">模拟采样与回执只演示软件逻辑，不是硬件实测或农艺效果。</text></view>
      </template>

      <template v-else-if="section === 'control'">
        <view class="card stack">
          <view class="section-head"><text class="section-title">控制模式</text><text class="small muted">当前 {{ modeLabel(batch.mode) }}</text></view>
          <view class="mode-switch actions"><button v-for="(name,index) in modeNames" :key="modes[index]" :class="(mode || batch.mode) === modes[index] ? 'primary' : 'secondary'" :disabled="!!busy || batch.archived || readonly" @click="mode = modes[index]">{{ name }}</button></view>
          <button v-if="mode && mode !== batch.mode" class="primary" :disabled="!!busy || loading || batch.archived || readonly || !mode || mode === batch.mode" :loading="busy === 'mode'" @click="changeMode">确认切换为{{ modeLabel(mode) }}</button>
          <text v-if="batch.archived" class="small muted">已归档 · 不可控制</text>
        </view>
        <view class="card stack">
          <text class="section-title">人工指令</text><text v-if="blocked" class="small muted">{{ !batch.id ? '批次状态未读取' : batch.archived ? '已归档，不可发送' : batch.source === 'replay' ? '历史回放，不可控制' : batch.mode !== 'MANUAL' ? '请先切换到手动模式' : '采样无效，请刷新确认' }}</text>
          <view class="form-grid"><view class="field"><text class="field-label">执行器</text><picker :range="deviceNames" :value="devices.indexOf(device)" @change="device = devices[Number($event.detail.value)]"><view class="input picker-value"><text>{{ deviceLabel(device) }}</text><AppIcon name="chevron" :size="14" /></view></picker></view><view class="field"><text class="field-label">目标值（%）</text><input v-model="commandValue" class="input" type="number" maxlength="8" placeholder="0–100整数" /></view></view>
          <button class="text-button auxiliary-toggle" :aria-expanded="showControlHelp" @click="showControlHelp = !showControlHelp">控制与安全说明<text>{{ showControlHelp ? '收起' : '查看' }}</text></button>
          <view v-if="showControlHelp" class="helper-block"><text v-if="blocked">{{ blocked }}</text><text>切换模式会重置输出并作废旧指令。0 为关闭；发送不代表执行成功，需核对回执。仅手动模式且有20秒内、非未来、质量VALID的采样时可发送，确认后会再次校验。</text></view>
          <button class="danger send-button" :disabled="!!busy || loading || !!blocked || readonly || !commandValue.trim()" :loading="busy === 'command'" @click="sendCommand"><AppIcon name="send" :size="16" />确认并发送</button>
          <view class="output-summary"><text class="small muted output-label">已回执输出</text><text v-for="(name,index) in deviceNames" :key="devices[index]" class="small">{{ name }} {{ metric(batch.state?.outputs?.[devices[index]], ' %') }}</text></view>
        </view>
        <view class="card receipt-card"><view class="section-head"><text class="section-title">最近回执</text><button v-if="commands.length > 3" class="text-button" @click="showAllCommands = !showAllCommands">{{ showAllCommands ? '收起' : '更多' }}</button></view><text v-if="!commands.length" class="empty small">暂无控制指令</text><view v-for="row in visibleCommands" :key="row.id" class="receipt-row"><button class="record-toggle" :aria-expanded="expandedCommand === row.id" @click="expandedCommand = expandedCommand === row.id ? null : row.id"><view class="record-copy"><text class="record-title">{{ deviceLabel(row.device) }} · {{ metric(row.value, ' %') }}</text><text class="small muted">{{ timeLabel(row.at) }}</text></view><text class="status-chip">{{ statusLabel(row.status) }}</text><AppIcon :name="expandedCommand === row.id ? 'close' : 'chevron'" :size="14" /></button><view v-if="expandedCommand === row.id" class="record-detail"><text class="small code">{{ row.command_id }}</text><text class="small muted">批次 {{ row.batch_id }} · {{ sourceLabel(row.source) }} · {{ row.origin === 'manual' ? '人工指令' : row.origin === 'recipe' ? '规则配方' : row.origin }}</text><text class="small">到期 {{ timeLabel(row.expires_at) }}；结束 {{ timeLabel(row.finished_at) }}</text><text class="small">阶段 {{ row.recipe_stage || '未标注' }} / 配方 v{{ row.recipe_version }}</text><text class="small">{{ row.note || (row.status === 'dispatched' ? '尚未收到执行回执' : '无回执备注') }}</text><text class="small muted">依据：{{ row.reason }}</text></view></view></view>
        <template v-if="batch.source === 'simulated'"><button class="secondary auxiliary-toggle" @click="showScenario = !showScenario"><AppIcon name="sliders" :size="16" />模拟辅助场景<text>{{ showScenario ? '收起' : '展开' }}</text></button><view v-if="showScenario" class="card stack"><text class="small muted">当前 {{ scenarioNames[scenarios.indexOf(batch.scenario)] || batch.scenario || '未设置' }} · 仅软件模拟，不是真实环境</text><view class="field"><text class="field-label">目标场景</text><picker :range="scenarioNames" :value="Math.max(0, scenarios.indexOf(scenario || batch.scenario))" :disabled="!!busy || batch.archived || readonly" @change="scenario = scenarios[Number($event.detail.value)]"><view class="input picker-value"><text>{{ scenarioNames[scenarios.indexOf(scenario)] || '选择模拟场景' }}</text><AppIcon name="chevron" :size="16" /></view></picker></view><button class="secondary" :disabled="!!busy || loading || batch.archived || readonly || !scenario || scenario === batch.scenario" :loading="busy === 'scenario'" @click="changeScenario">切换模拟场景</button></view></template>
      </template>

      <template v-else-if="section === 'v2'">
        <view class="card stack"><text class="section-title">结构化控制 · commands/v2</text><text v-if="blocked" class="small warning">{{ blocked }}</text><view class="field"><text class="field-label">执行设备</text><picker :range="v2DeviceNames" :value="v2Devices.indexOf(v2Device)" @change="v2Device=v2Devices[Number($event.detail.value)]"><view class="input">{{ v2DeviceNames[v2Devices.indexOf(v2Device)] }}</view></picker></view>
          <template v-if="['fan','light'].includes(v2Device)"><view class="field"><text class="field-label">占空比 0–100</text><input v-model="v2Duty" class="input" type="number" /></view></template>
          <template v-else-if="v2Device==='rgb'"><view class="form-grid"><view class="field"><text class="field-label">亮度</text><input v-model="v2Rgb.brightness" class="input" type="number" /></view><view class="field"><text class="field-label">颜色</text><input v-model="v2Rgb.color" class="input" placeholder="#FFD24D" /></view></view><view class="field"><text class="field-label">程序</text><picker :range="['常亮','呼吸','流光','关闭']" :value="['solid','breath','flow','off'].indexOf(v2Rgb.program)" @change="v2Rgb.program=['solid','breath','flow','off'][Number($event.detail.value)]"><view class="input">{{ ['常亮','呼吸','流光','关闭'][['solid','breath','flow','off'].indexOf(v2Rgb.program)] }}</view></picker></view></template>
          <template v-else-if="v2Device==='base'"><view class="form-grid"><view class="field"><text class="field-label">角度（1.8°步距）</text><input v-model="v2Base.angle" class="input" type="digit" /></view><view class="field"><text class="field-label">速度（°/s）</text><input v-model="v2Base.speed" class="input" type="number" /></view></view><view class="field"><text class="field-label">方向</text><picker :range="['顺时针','逆时针']" :value="v2Base.direction==='ccw'?1:0" @change="v2Base.direction=Number($event.detail.value)?'ccw':'cw'"><view class="input">{{ v2Base.direction==='ccw'?'逆时针':'顺时针' }}</view></picker></view><view class="actions"><button class="secondary" :disabled="!!blocked||readonly" @click="sendV2({action:'stop',params:{},reason:v2Reason})">停止</button><button class="secondary" :disabled="!!blocked||readonly" @click="sendV2({action:'home',params:{},reason:v2Reason})">回零</button></view></template>
          <template v-else-if="v2Device==='humidifier'"><view class="field"><text class="field-label">动作</text><picker :range="['开启','关闭','自动']" :value="['on','off','auto'].indexOf(v2Hum.action)" @change="v2Hum.action=['on','off','auto'][Number($event.detail.value)]"><view class="input">{{ ['开启','关闭','自动'][['on','off','auto'].indexOf(v2Hum.action)] }}</view></picker></view><view v-if="v2Hum.action==='auto'" class="field"><text class="field-label">目标湿度 60–95</text><input v-model="v2Hum.target" class="input" type="number" /></view></template>
          <template v-else><view class="field"><text class="field-label">目标温度 5–35℃</text><input v-model="v2Cooler" class="input" type="digit" /></view></template>
          <view class="field"><text class="field-label">操作理由</text><input v-model="v2Reason" class="input" maxlength="200" /></view><button class="primary" :loading="busy==='v2'" :disabled="!!blocked||readonly" @click="sendV2()">下发结构化指令</button><text class="muted small">参数范围与 PC 一致；角度按 1.8° 步距校验，回执以终端实际返回为准。</text>
        </view>
      </template>

      <template v-else-if="section === 'alarms'">
        <view class="filter-row"><view class="filter-switch"><button :class="alarmFilter === 'active' ? 'filter-active' : ''" @click="alarmFilter = 'active'; alarmPage = 1; expandedAlarm = null">未结束</button><button :class="alarmFilter === 'all' ? 'filter-active' : ''" @click="alarmFilter = 'all'; alarmPage = 1; expandedAlarm = null">全部</button></view><text class="small muted">{{ filteredAlarms.length }} 条 · 每页3条</text></view>
        <view v-if="!visibleAlarms.length" class="card empty-state"><AppIcon name="check" :size="26" /><text>{{ alarmFilter === 'active' ? '暂无未结束告警' : '暂无告警记录' }}</text></view>
        <view v-for="row in visibleAlarms" :key="row.id" class="card alarm-card"><button class="record-toggle alarm-toggle" :aria-expanded="expandedAlarm === row.id" @click="expandedAlarm = expandedAlarm === row.id ? null : row.id"><view class="record-copy"><view class="alarm-heading"><text class="record-title">#{{ row.id }} · {{ row.type }}</text><text class="status-chip">{{ statusLabel(row.status) }}</text></view><text class="alarm-reason">{{ row.reason }}</text><text class="small muted">{{ timeLabel(row.at) }} · {{ sourceLabel(row.source) }}</text></view><AppIcon :name="expandedAlarm === row.id ? 'close' : 'chevron'" :size="16" /></button>
          <view v-if="expandedAlarm === row.id" class="record-detail stack"><text class="small">{{ row.reason }}</text><view v-for="(note,index) in (row.notes || [])" :key="index" class="review-note"><text class="small muted">{{ timeLabel(note.at) }} · {{ note.actor || '未记录人员' }} · {{ actionName(note.action) }}</text><text class="small">{{ note.note }}</text></view><text v-if="!row.notes?.length" class="small muted">暂无人工处理备注。</text>
            <template v-if="actionsFor(row.status).length && drafts[row.id]"><view class="field"><text class="field-label">处理依据 · 每次必填</text><textarea v-model="drafts[row.id].note" class="textarea" auto-height maxlength="1000" placeholder="填写核查结果和依据，最多1000字" /></view><view v-if="String(row.type).startsWith('VISION:')" class="field"><text class="field-label">人工风险等级</text><picker :range="riskNames" :value="risks.indexOf(drafts[row.id].risk)" @change="drafts[row.id].risk = risks[Number($event.detail.value)]"><view class="input picker-value"><text>{{ riskNames[risks.indexOf(drafts[row.id].risk)] }}</text><AppIcon name="chevron" :size="16" /></view></picker><text class="small muted">人工选择将写入视觉记录；候选识别不等于已确认病害。</text></view><view class="actions alarm-actions"><button v-for="action in actionsFor(row.status)" :key="action" :class="action === 'false_positive' ? 'secondary' : 'primary'" :disabled="!!busy || loading || readonly || !drafts[row.id].note.trim()" :loading="busy === `alarm-${row.id}`" @click="review(row, action)">{{ actionName(action) }}</button></view></template><text v-else class="small muted">无可用动作；关闭与误报为终态。</text>
          </view>
        </view>
        <view v-if="alarmPageCount > 1" class="pagination"><button class="secondary" :disabled="currentAlarmPage <= 1" @click="alarmPage = currentAlarmPage - 1; expandedAlarm = null">上一页</button><text class="small muted">{{ currentAlarmPage }} / {{ alarmPageCount }}</text><button class="secondary" :disabled="currentAlarmPage >= alarmPageCount" @click="alarmPage = currentAlarmPage + 1; expandedAlarm = null">下一页</button></view>
      </template>

      <view v-else-if="section === 'recipe'" class="card stack">
        <view class="section-head"><text class="section-title">阶段配方</text><text v-if="recipeInfo" class="version-chip">v{{ recipeInfo.version }} · {{ recipeInfo.stage }}</text></view>
        <text class="small warning">软件模拟阈值，非农艺标准；保存会作废旧指令。</text>
        <text v-if="!recipeReady" class="empty">配方尚未读取成功，请刷新后编辑。</text>
        <template v-else><view class="form-grid recipe-grid"><view v-for="field in recipeFields" :key="field.key" class="field"><text class="field-label">{{ recipeLabels[field.key] }}</text><input v-model="recipeForm[field.key]" class="input" :type="field.integer ? 'number' : 'digit'" maxlength="20" :placeholder="`${field.min}–${field.max}${field.integer ? '，整数' : ''}`" /></view></view><view class="field"><text class="field-label">修改依据 · 必填</text><textarea v-model="recipeForm.note" class="textarea" auto-height maxlength="500" placeholder="说明原因、验证依据及适用范围，最多500字" /></view><button class="primary" :disabled="!!busy || loading || batch.archived || readonly || !recipeForm.note?.trim()" :loading="busy === 'recipe'" @click="saveRecipe">保存完整配方</button><text v-if="batch.archived" class="small warning">归档批次不可修改配方。</text><text class="small muted">刷新保留草稿，保存新增版本。</text></template>
        <button class="text-button auxiliary-toggle" @click="showRecipeHelp = !showRecipeHelp">生效依据与阈值说明<text>{{ showRecipeHelp ? '收起' : '查看' }}</text></button><view v-if="showRecipeHelp" class="helper-block"><text v-if="recipeInfo">生效依据：{{ recipeInfo.note }}</text><text>温度恢复为上限减1°C；湿度恢复须高于下限，CO₂恢复须低于上限。超限持续达到保持时间才触发，指令受冷却时间约束。</text></view>
      </view>
    </template>
  </view>
</template>

<style scoped>
.control-workspace { gap: 12px; color: #172a24; }
.stack, .field, .card, .metric-card, .record-copy, .context-copy { min-width: 0; }
text { overflow-wrap: anywhere; }
button { max-width: 100%; min-height: 40px; margin: 0; }
.card { padding: 14px; border-radius: 16px; border: 1px solid #e5ebe7; background: #fff; box-shadow: none; }
.workspace-toolbar, .metric-heading, .sample-status, .sample-row-heading, .filter-row, .alarm-heading, .pagination, .picker-value { display: flex; align-items: center; justify-content: space-between; gap: 8px; min-width: 0; }
.context-copy { display: flex; flex-direction: column; gap: 4px; }
.context-title { font-size: 13px; font-weight: 600; }
.archive-label { font-weight: 400; color: #7e8b85; }
.refresh-button { display: flex; align-items: center; justify-content: center; gap: 6px; padding: 0 12px; font-size: 12px; flex-shrink: 0; }
.environment-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; }
.metric-card { padding: 12px 14px; border-radius: 16px; border: 1px solid #e5ebe7; background: #fff; display: flex; flex-direction: column; gap: 9px; }
.metric-heading { color: #7e8b85; }
.metric-value { font-size: 30px; line-height: 1.2; color: #132d25; font-weight: 650; }
.metric-unit { font-size: 12px; font-weight: 400; color: #7e8b85; margin-left: 3px; }
.sample-info { display: flex; flex-direction: column; gap: 5px; padding: 0 3px; }
.sample-status { justify-content: flex-start; font-size: 12px; }
.sample-dot { width: 6px; height: 6px; border-radius: 50%; flex-shrink: 0; background: #b6bfba; }
.sample-dot.is-fresh { background: #78a74f; }
.quality-label { margin-left: auto; color: #7e8b85; font-size: 12px; }
.sample-info .small { font-size: 12px; }
.sample-history, .receipt-card { display: flex; flex-direction: column; gap: 0; }
.section-head { min-height: 30px; gap: 8px; }
.section-title { font-size: 16px; font-weight: 600; }
.small, .field-label { font-size: 12px; line-height: 1.6; }
.primary, .send-button { background: #132d25; border-color: #132d25; color: #fff; }
.text-button { display: flex; align-items: center; justify-content: center; gap: 4px; font-size: 12px; padding: 0 2px; }
.sample-row { display: flex; flex-direction: column; gap: 6px; padding: 10px 0; border-top: 1px solid #eef1ef; }
.sample-row-heading { font-size: 12px; }
.sample-row-heading > text:last-child { text-align: right; }
.sample-values { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 4px 8px; font-size: 12px; }
.auxiliary-toggle { display: flex; width: 100%; align-items: center; justify-content: flex-start; gap: 7px; font-size: 12px; padding: 0 12px; }
.auxiliary-toggle > text:last-child { margin-left: auto; color: #7e8b85; font-size: 12px; }
.helper-block { display: flex; flex-direction: column; gap: 8px; padding: 10px 12px; font-size: 12px; line-height: 1.6; color: #7e8b85; background: #edf1ee; border-radius: 12px; }
.actions { display: flex; flex-wrap: wrap; gap: 8px; }
.mode-switch { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 4px; border-radius: 11px; background: #f0f3f1; padding: 3px; }
.mode-switch button { width: 100%; padding: 0 3px; font-size: 12px; border-radius: 8px; }
.mode-switch .secondary { background: transparent; border-color: transparent; }
.form-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; }
.input, .textarea { width: 100%; min-height: 44px; box-sizing: border-box; font-size: 13px; }
.textarea { min-height: 86px; }
.recipe-grid .field-label { font-size: 12px; }
.recipe-grid .input { font-size: 12px; }
.send-button { display: flex; align-items: center; justify-content: center; gap: 7px; }
.output-summary { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 6px 10px; padding-top: 10px; border-top: 1px solid #eef1ef; }
.output-summary .small { font-size: 12px; }
.output-label { grid-column: 1 / -1; }
.record-toggle { display: flex; align-items: center; justify-content: space-between; width: 100%; gap: 8px; padding: 12px 0; text-align: left; line-height: 1.5; background: transparent; border: 0; color: #172a24; border-radius: 0; }
.record-toggle::after { border: 0; }
.record-copy { display: flex; flex: 1; flex-direction: column; gap: 5px; }
.record-title { font-size: 12px; font-weight: 600; }
.receipt-row { border-top: 1px solid #eef1ef; }
.receipt-row .small { font-size: 12px; }
.status-chip, .version-chip { flex-shrink: 0; font-size: 12px; background: #edf4e8; color: #385d3a; padding: 4px 7px; border-radius: 6px; }
.version-chip { max-width: 55%; flex-shrink: 1; text-align: right; }
.record-detail { display: flex; flex-direction: column; gap: 9px; padding: 0 0 12px; }
.filter-switch { display: flex; gap: 4px; border-radius: 12px; padding: 3px; background: #eaf0eb; }
.filter-switch button { font-size: 12px; padding: 0 15px; color: #7e8b85; background: transparent; border-radius: 9px; }
.filter-switch .filter-active { color: #fff; background: #132d25; }
.alarm-card { padding: 0 14px; }
.alarm-toggle { align-items: flex-start; }
.alarm-toggle > :last-child { margin-top: 3px; flex-shrink: 0; }
.alarm-heading { align-items: flex-start; }
.alarm-heading .record-title { flex: 1; min-width: 0; }
.alarm-reason { display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2; overflow: hidden; max-height: 38px; font-size: 12px; font-weight: 400; }
.alarm-toggle .muted { font-size: 12px; }
.alarm-card .record-detail { border-top: 1px solid #eef1ef; padding-top: 12px; }
.review-note { display: flex; flex-direction: column; gap: 5px; background: #f5f7fa; padding: 10px; border-radius: 10px; }
.alarm-actions button { flex: 1 1 100px; padding: 0 8px; font-size: 12px; }
.pagination { justify-content: center; }
.pagination button { padding: 0 12px; font-size: 12px; }
.empty-state { display: flex; flex-direction: column; align-items: center; gap: 12px; padding: 24px 14px; font-size: 13px; color: #7e8b85; }
.monitor-filter .metric-switch{display:flex;gap:6px;flex-wrap:wrap}.monitor-filter .metric-switch button{background:#eef3ef;color:#607567;padding:7px 11px;font-size:12px}.monitor-filter .metric-switch .active{background:#254b3c;color:#fff}.trend-bars{height:92px;display:flex;align-items:flex-end;gap:4px;overflow-x:auto;padding-top:8px}.trend-col{min-width:24px;flex:1;display:flex;flex-direction:column;align-items:center;gap:4px;font-size:8px;color:#849289}.trend-bar{width:100%;max-width:20px;background:#77a184;border-radius:4px 4px 2px 2px}
@media (max-width: 350px) { .metric-card { padding: 12px; } .metric-value { font-size: 28px; } .filter-row > text { font-size: 12px; } .filter-switch button { padding: 0 12px; } }
</style>
