<script setup>
import { computed, onMounted, ref } from 'vue'
import { request } from '../services/api.js'
import { metric, statusLabel, timeLabel } from '../utils/format.mjs'
import AppIcon from './AppIcon.vue'
import SectionTabs from './SectionTabs.vue'

const props = defineProps({ batchId: [Number, String] })
const emit = defineEmits(['unauthorized', 'refresh'])
const section = ref('overview'), state = ref(null), loading = ref(false), error = ref(''), simulating = ref('')
const requestFrame = ref(null), frameInput = ref(''), parseResult = ref(null)
const metrics = [{ key: 'temperature', label: '温度', unit: '℃' }, { key: 'humidity', label: '湿度', unit: '%RH' }, { key: 'co2', label: 'CO₂', unit: 'ppm' }, { key: 'lux', label: '光照', unit: 'Lux' }]
const scenarios = [{ value: 'normal', label: '正常采样' }, { value: 'high_co2', label: '高 CO₂' }, { value: 'stale', label: '过期样本' }, { value: 'no_data', label: '无有效数据' }, { value: 'ack_fault', label: '回执主题故障' }]
const modeText = computed(() => state.value?.mode === 'device' ? '设备来源' : '软件模拟')
function fail(e) { if (e?.status === 401) emit('unauthorized'); else error.value = e?.message || '操作失败' }
async function load() {
  if (!props.batchId) { error.value = '请先选择批次'; return }
  loading.value = true; error.value = ''
  try { state.value = await request(`/api/hardware/workbench?batch_id=${Number(props.batchId)}`) }
  catch (e) { fail(e) } finally { loading.value = false }
}
async function parse() {
  if (!frameInput.value.trim()) { error.value = '请粘贴 RS485 响应帧'; return }
  loading.value = true; error.value = ''
  try { parseResult.value = await request('/api/hardware/rs485/parse', { method: 'POST', data: { frame: frameInput.value.trim() } }) }
  catch (e) { fail(e) } finally { loading.value = false }
}
async function simulate(value) {
  if (!props.batchId) return
  simulating.value = value; error.value = ''
  try { await request('/api/hardware/simulations', { method: 'POST', data: { batch_id: Number(props.batchId), scenario: value } }); await load(); emit('refresh') }
  catch (e) { fail(e) } finally { simulating.value = '' }
}
onMounted(async () => { await load(); try { requestFrame.value = await request('/api/hardware/rs485/request') } catch (e) { fail(e) } })
</script>

<template>
  <view class="panel hardware">
    <SectionTabs v-model="section" :items="[{value:'overview',label:'总览'},{value:'rs485',label:'RS485'},{value:'simulation',label:'模拟联调'}]" />
    <view class="toolbar"><text class="pill">{{ state ? modeText : '未选择批次' }}</text><button class="secondary compact" :disabled="loading" @click="load">刷新</button></view>
    <text v-if="error" class="notice error">{{ error }}</text>

    <template v-if="section === 'overview'">
      <view class="card stack"><text class="section-title">{{ state?.batch?.name || '当前批次' }}</text><text class="muted small">{{ state?.batch?.code }} · {{ state?.note }}</text><view class="metric-grid"><view v-for="m in metrics" :key="m.key" class="metric-card"><text class="muted small">{{ m.label }}</text><text class="metric-value">{{ metric(state?.latest?.[m.key]) }}<text class="metric-unit">{{ m.unit }}</text></text></view></view><text class="muted small">{{ timeLabel(state?.latest?.at) }} · {{ state?.latest?.quality || '无采样' }} · {{ state?.latest?.device_code || '未记录设备' }}</text></view>
      <view class="card stack"><text class="section-title">实物联调清单</text><view v-for="item in state?.checklist||[]" :key="item.item" class="check-row"><view class="check-dot" :class="{ready:item.ready}">{{ item.ready?'✓':'○' }}</view><view class="check-copy"><text class="list-title">{{ item.item }}</text><text class="muted small">{{ item.detail }}</text></view><text class="pill">{{ item.ready?'已有证据':'待联调' }}</text></view></view>
      <view class="card stack"><text class="section-title">最近命令</text><text v-if="!state?.commands?.length" class="empty">暂无命令</text><view v-for="row in state.commands" :key="row.id" class="command-row"><view><text class="list-title">{{ row.device }} · {{ row.action||row.value }}</text><text class="muted small">{{ timeLabel(row.at) }} · {{ row.note||row.reason||'无备注' }}</text></view><text class="pill">{{ statusLabel(row.status) }}</text></view></view>
    </template>

    <template v-else-if="section === 'rs485'">
      <view class="card stack"><text class="section-title">ESP32-S3 · RS485 采集帧</text><text class="muted small">地址 0x03 · 9600 · 8N1 · GPIO10 TX / GPIO9 RX · 0x0000 起 5 个寄存器。</text><text class="field-label">请求帧</text><text class="code">{{ requestFrame?.frame_hex || '正在生成…' }}</text><text class="muted small">校验地址、功能码、字节数、CRC16、量程和单位换算；不读取实物串口。</text></view>
      <view class="card stack"><text class="field-label">响应帧 HEX</text><textarea v-model="frameInput" class="textarea" auto-height placeholder="03 03 0A ..." /><button class="primary" :loading="loading" @click="parse">校验响应帧</button><view v-if="parseResult" class="parse-result" :class="{invalid:!parseResult.valid}"><text class="section-title">{{ parseResult.valid?'帧校验通过':'帧已拒绝' }}</text><text v-for="item in parseResult.errors" :key="item">{{ item }}</text><text v-if="parseResult.metrics">温度 {{ parseResult.metrics.temperature }}℃ · 湿度 {{ parseResult.metrics.humidity }}% · CO₂ {{ parseResult.metrics.co2 }}ppm · 光照 {{ parseResult.metrics.lux }}Lux</text><text class="muted small">{{ parseResult.note }}</text></view></view>
    </template>

    <template v-else>
      <view class="card stack"><text class="section-title">模拟联调与故障演练</text><text class="muted small">仅模拟批次可用；记录明确标记 simulated，不创建真实控制命令。</text><view class="scenario-grid"><button v-for="item in scenarios" :key="item.value" class="secondary" :loading="simulating===item.value" :disabled="!!simulating||state?.mode==='device'||!batchId" @click="simulate(item.value)">{{ item.label }}</button></view></view>
      <view class="card stack"><text class="section-title">模拟会话记录</text><text v-if="!state?.sessions?.length" class="empty">暂无模拟记录</text><view v-for="row in state.sessions" :key="row.id" class="command-row"><view><text class="list-title">{{ row.scenario }}</text><text class="muted small">{{ timeLabel(row.at) }} · {{ row.note }}</text></view><text class="pill">{{ row.status }}</text></view></view>
    </template>
  </view>
</template>

<style scoped>
.hardware{gap:12px}.toolbar,.section-head,.row,.command-row,.check-row{display:flex;align-items:center;justify-content:space-between;gap:10px}.compact{min-height:36px;padding:6px 12px;font-size:12px}.card{background:#fff;border:1px solid #e5ebe7;border-radius:15px;padding:14px}.stack{display:flex;flex-direction:column;gap:10px}.section-title{font-size:15px;font-weight:650;color:#294432}.metric-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:9px}.metric-card{border:1px solid #e8ede9;border-radius:12px;padding:11px;display:flex;flex-direction:column;gap:6px}.metric-value{font-size:23px;font-weight:700;color:#254b3c}.metric-unit{font-size:11px;color:#829088;font-weight:400}.check-row{align-items:flex-start;padding:9px 0;border-top:1px solid #edf1ed}.check-dot{width:22px;color:#a16b16;flex-shrink:0}.check-dot.ready{color:#2f7a4f}.check-copy{flex:1;min-width:0}.list-title{display:block;font-size:13px;font-weight:600;color:#36523c}.command-row{padding:10px 0;border-top:1px solid #edf1ed}.command-row>view{min-width:0;flex:1}.code{white-space:pre-wrap;word-break:break-all;background:#f3f6f4;padding:10px;border-radius:8px;font-size:11px}.scenario-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}.scenario-grid button{font-size:12px}.parse-result{display:flex;flex-direction:column;gap:7px;background:#eef8f1;padding:12px;border-radius:10px}.parse-result.invalid{background:#fff1f0}
</style>
