<script setup>
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { request, authenticatedImage, releaseAuthenticatedImage, previewImage } from '../services/api.js'
import { diseaseStatusLabel, riskLabel, sourceLabel, timeLabel } from '../utils/format.mjs'
import AppIcon from './AppIcon.vue'

const props = defineProps({ batchId: [Number, String], isAdmin: Boolean, userRole: String })
const emit = defineEmits(['unauthorized', 'refresh'])
const events = ref([]), total = ref(0), codes = ref([]), cameras = ref([]), orgs = ref([]), rooms = ref([])
const loading = ref(false), busy = ref(false), error = ref(''), notice = ref('')
const filtersOpen = ref(false), page = ref(1), selected = ref(null), imageUrl = ref('')
const filters = reactive({ disease_code: '', risk_level: '', status: '', source: '' })
const review = reactive({ action: 'ack', note: '', risk_level: 'PENDING' })
const cameraSheet = ref(false), cameraForm = reactive({ code: '', name: '', org_id: null, room_id: null, interval_s: 1, edit: false })
const showArchivedCameras = ref(false)
const visibleCameras = computed(() => showArchivedCameras.value ? cameras.value : cameras.value.filter(camera => !camera.archived))
const pageCount = computed(() => Math.max(1, Math.ceil(total.value / 5)))
const visibleEvents = computed(() => events.value)
const readonly = computed(() => props.userRole === 'viewer')
const reviewActions = computed(() => {
  const status = selected.value?.alarm_status
  if (status === 'open') return [{ value: 'ack', label: '确认' }, { value: 'resolve', label: '处置完成' }, { value: 'false_positive', label: '误报' }]
  if (status === 'acknowledged') return [{ value: 'resolve', label: '处置完成' }, { value: 'false_positive', label: '误报' }]
  if (['resolved', 'recovered'].includes(status)) return [{ value: 'close', label: '关闭' }]
  return []
})
function fail(e) { if (e?.status === 401) emit('unauthorized'); else error.value = e?.message || '操作失败' }
function boxStyle(box) {
  const [x1, y1, x2, y2] = box.bbox || [0, 0, 0, 0]
  return { left: `${Math.min(x1, x2) * 100}%`, top: `${Math.min(y1, y2) * 100}%`, width: `${Math.abs(x2 - x1) * 100}%`, height: `${Math.abs(y2 - y1) * 100}%` }
}
async function load() {
  if (!props.batchId) return
  loading.value = true; error.value = ''
  const params = new URLSearchParams({ batch_id: String(props.batchId), limit: '5', offset: String((page.value - 1) * 5) })
  for (const [key, value] of Object.entries(filters)) if (value) params.set(key, value)
  try {
    const result = await request(`/api/disease-events?${params.toString()}`)
    events.value = result.items || []; total.value = result.total || 0
  } catch (e) { fail(e) } finally { loading.value = false }
}
async function loadMeta() {
  try {
    const [codeList, cameraList, orgList, roomList] = await Promise.all([request('/api/disease-codes'), request('/api/cameras?include_archived=true'), request('/api/orgs'), request('/api/rooms')])
    codes.value = codeList; cameras.value = cameraList; orgs.value = orgList; rooms.value = roomList
  } catch (e) { fail(e) }
}
async function openDetail(row) {
  selected.value = row; review.action = 'ack'; review.note = ''; review.risk_level = row.risk_level || 'PENDING'
  releaseAuthenticatedImage(imageUrl.value); imageUrl.value = ''
  try { imageUrl.value = await authenticatedImage(`/api/disease-events/${row.id}/image`) } catch (e) { fail(e) }
}
function closeDetail() { selected.value = null; releaseAuthenticatedImage(imageUrl.value); imageUrl.value = '' }
function applyFilters() { page.value = 1; closeDetail(); load() }
function changePage(delta) { page.value = Math.max(1, Math.min(pageCount.value, page.value + delta)); closeDetail(); load() }
async function submitReview() {
  if (readonly.value || !selected.value || busy.value) return
  if (!review.note.trim()) { error.value = '请填写复核依据'; return }
  busy.value = true; error.value = ''
  try {
    await request(`/api/disease-events/${selected.value.id}/review`, { method: 'POST', data: { action: review.action, note: review.note.trim(), risk_level: review.risk_level } })
    notice.value = '病害事件复核已保存'; closeDetail(); await load(); emit('refresh')
  } catch (e) { fail(e) } finally { busy.value = false }
}
function openCamera() { Object.assign(cameraForm, { code: '', name: '', org_id: orgs.value.find(x => !x.archived)?.id ?? null, room_id: null, interval_s: 1, edit: false }); cameraSheet.value = true }
function editCamera(camera) { Object.assign(cameraForm, { code: camera.device_id, name: camera.name, org_id: camera.org_id, room_id: camera.room_id, interval_s: camera.camera?.interval_s ?? 1, edit: true }); cameraSheet.value = true }
async function saveCamera() {
  if (!props.isAdmin || busy.value) return
  busy.value = true; error.value = ''
  try {
    if (cameraForm.edit) {
      if (!cameraForm.name.trim()) { error.value = '请填写摄像头名称'; return }
      await request(`/api/cameras/${cameraForm.code}`, { method: 'PATCH', data: { name: cameraForm.name.trim(), org_id: cameraForm.org_id, room_id: cameraForm.room_id, interval_s: Number(cameraForm.interval_s) } })
      cameraSheet.value = false; notice.value = '摄像头已更新'; await loadMeta()
    } else {
      if (!cameraForm.code.trim()) { error.value = '请填写摄像头编号'; return }
      await request('/api/cameras', { method: 'POST', data: { code: cameraForm.code.trim(), name: cameraForm.name.trim(), org_id: cameraForm.org_id, room_id: cameraForm.room_id, interval_s: Number(cameraForm.interval_s) } })
      cameraSheet.value = false; notice.value = '摄像头已登记；设备凭据仅在登记响应中显示，请到 PC 设备台账保存。'; await loadMeta()
    }
  } catch (e) { fail(e) } finally { busy.value = false }
}
async function toggleCamera(camera) {
  if (!props.isAdmin || busy.value) return
  busy.value = true; error.value = ''
  try {
    await request(`/api/cameras/${camera.device_id}`, { method: 'PATCH', data: { archived: !camera.archived } })
    notice.value = camera.archived ? '摄像头已恢复' : '摄像头已归档'; await loadMeta()
  } catch (e) { fail(e) } finally { busy.value = false }
}
async function snapshot(row) { try { await previewImage(`/api/cameras/${encodeURIComponent(row.device_id)}/preview`) } catch (e) { fail(e) } }
async function stream(row) {
  try {
    const ticket = await request(`/api/cameras/${encodeURIComponent(row.device_id)}/stream-ticket`)
    await new Promise(resolve => uni.setClipboardData({ data: ticket.url, success: () => { uni.showToast({ title: '流地址已复制', icon: 'none' }); resolve() }, fail: () => resolve() }))
  } catch (e) { fail(e) }
}
watch(() => props.batchId, () => { page.value = 1; closeDetail(); load() })
onMounted(() => { load(); loadMeta() })
onBeforeUnmount(() => { releaseAuthenticatedImage(imageUrl.value) })
</script>

<template>
  <view class="panel disease-panel">
    <view class="toolbar"><view><text class="section-title">病虫害事件</text><text class="muted small">筛选、原图识别框与人工复核</text></view><button class="secondary compact" :disabled="loading" @click="load">刷新</button></view>
    <button class="filter-toggle" @click="filtersOpen=!filtersOpen"><AppIcon name="sliders" :size="16" /><text>组合筛选</text><text>{{ filtersOpen?'收起':'展开' }}</text></button>
    <view v-if="filtersOpen" class="card stack filter-card">
      <view class="field"><text class="field-label">病害类别</text><picker :range="codes.map(x=>x.name)" :value="Math.max(0,codes.findIndex(x=>x.code===filters.disease_code))" @change="filters.disease_code=codes[Number($event.detail.value)]?.code||''"><view class="input picker-value">{{ codes.find(x=>x.code===filters.disease_code)?.name||'全部类别' }}</view></picker></view>
      <view class="form-grid"><view class="field"><text class="field-label">风险</text><picker :range="['全部','低','中','高','待定']" :value="Math.max(0,['','LOW','MEDIUM','HIGH','PENDING'].indexOf(filters.risk_level))" @change="filters.risk_level=['','LOW','MEDIUM','HIGH','PENDING'][Number($event.detail.value)]"><view class="input">{{ ['全部','低','中','高','待定'][['','LOW','MEDIUM','HIGH','PENDING'].indexOf(filters.risk_level)] }}</view></picker></view><view class="field"><text class="field-label">来源</text><picker :range="['全部','演示','终端','模型','人工']" :value="Math.max(0,['','demo','device','model','manual'].indexOf(filters.source))" @change="filters.source=['','demo','device','model','manual'][Number($event.detail.value)]"><view class="input">{{ ['全部','演示','终端','模型','人工'][['','demo','device','model','manual'].indexOf(filters.source)] }}</view></picker></view></view>
      <view class="field"><text class="field-label">告警状态</text><picker :range="['全部','待处理','已确认','已处置','已关闭','误报','已恢复']" :value="Math.max(0,['','open','acknowledged','resolved','closed','false_positive','recovered'].indexOf(filters.status))" @change="filters.status=['','open','acknowledged','resolved','closed','false_positive','recovered'][Number($event.detail.value)]"><view class="input">{{ ['全部','待处理','已确认','已处置','已关闭','误报','已恢复'][['','open','acknowledged','resolved','closed','false_positive','recovered'].indexOf(filters.status)] }}</view></picker></view>
      <button class="primary" @click="applyFilters">应用筛选</button>
    </view>
    <text v-if="error" class="notice error">{{ error }}</text><text v-if="notice" class="notice success">{{ notice }}</text>
    <view v-if="!visibleEvents.length" class="card empty">暂无符合条件的病害事件</view>
    <view v-for="row in visibleEvents" :key="row.id" class="card event-card"><button class="record-toggle" @click="openDetail(row)"><view><text class="list-title">{{ row.disease_name }} · {{ riskLabel(row.risk_level) }}</text><text class="muted small">{{ timeLabel(row.detection_time) }} · {{ sourceLabel(row.source) }}</text></view><view class="event-side"><text class="pill">{{ diseaseStatusLabel(row.alarm_status) }}</text><AppIcon name="chevron" :size="16" /></view></button></view>
    <view v-if="pageCount>1" class="pagination"><button class="secondary" :disabled="page<=1" @click="changePage(-1)">上一页</button><text>{{ page }}/{{ pageCount }}</text><button class="secondary" :disabled="page>=pageCount" @click="changePage(1)">下一页</button></view>

    <view class="card stack camera-card"><view class="section-head"><text class="section-title">摄像头</text><view class="actions"><label v-if="isAdmin" class="muted small"><switch :checked="showArchivedCameras" style="transform:scale(0.7)" @change="showArchivedCameras=$event.detail.value" />已归档</label><button v-if="isAdmin" class="secondary compact" @click="openCamera">登记</button></view></view><text v-if="!visibleCameras.length" class="empty">暂无摄像头</text><view v-for="camera in visibleCameras" :key="camera.device_id" class="camera-row"><view><text class="list-title">{{ camera.device_id }}{{ camera.archived?' · 已归档':'' }}</text><text class="muted small">{{ camera.camera?.latest?timeLabel(camera.camera.latest.at):'尚未推送快照' }}</text></view><view class="actions"><template v-if="!camera.archived"><button class="secondary compact" @click="snapshot(camera)">快照</button><button class="text-button" @click="stream(camera)">复制流地址</button></template><template v-if="isAdmin"><button class="text-button" @click="editCamera(camera)">编辑</button><button class="text-button" @click="toggleCamera(camera)">{{ camera.archived?'恢复':'归档' }}</button></template></view></view></view>

    <view v-if="selected" class="overlay" @click.self="closeDetail"><view class="bottom-sheet"><view class="sheet-heading"><text class="sheet-title">事件 #{{ selected.id }}</text><button class="icon-button" @click="closeDetail"><AppIcon name="close" /></button></view><scroll-view scroll-y class="detail-scroll">
      <view class="image-wrap"><image v-if="imageUrl" :src="imageUrl" mode="aspectFit" class="event-image" /><view v-for="(box,index) in selected.boxes" :key="index" class="image-box" :style="boxStyle(box)"><text>{{ box.label||selected.disease_name }}</text></view></view>
      <view class="kv"><text>病害</text><text>{{ selected.disease_name }}</text></view><view class="kv"><text>风险</text><text>{{ riskLabel(selected.risk_level) }}</text></view><view class="kv"><text>来源</text><text>{{ sourceLabel(selected.source) }} · {{ selected.device_code||'无设备号' }}</text></view><view class="kv"><text>状态</text><text>{{ diseaseStatusLabel(selected.alarm_status) }}</text></view><view class="kv"><text>说明</text><text>{{ selected.note }}</text></view>
      <template v-if="reviewActions.length&&!readonly"><view class="field"><text class="field-label">复核动作</text><picker :range="reviewActions.map(x=>x.label)" :value="Math.max(0,reviewActions.findIndex(x=>x.value===review.action))" @change="review.action=reviewActions[Number($event.detail.value)].value"><view class="input">{{ reviewActions.find(x=>x.value===review.action)?.label }}</view></picker></view><view class="field"><text class="field-label">人工风险</text><picker :range="['待定','低','中','高']" :value="Math.max(0,['PENDING','LOW','MEDIUM','HIGH'].indexOf(review.risk_level))" @change="review.risk_level=['PENDING','LOW','MEDIUM','HIGH'][Number($event.detail.value)]"><view class="input">{{ riskLabel(review.risk_level) }}</view></picker></view><view class="field"><text class="field-label">复核依据</text><textarea v-model="review.note" class="textarea" auto-height maxlength="1000" placeholder="填写核查结果和依据" /></view><button class="primary" :loading="busy" @click="submitReview">保存复核</button></template><text v-else class="muted small">当前状态无可用复核动作或账号为只读。</text>
    </scroll-view></view></view>

    <view v-if="cameraSheet" class="overlay" @click.self="cameraSheet=false"><view class="bottom-sheet"><view class="sheet-heading"><text class="sheet-title">{{ cameraForm.edit?`编辑摄像头 ${cameraForm.code}`:'登记摄像头' }}</text><button class="icon-button" @click="cameraSheet=false"><AppIcon name="close" /></button></view><view v-if="!cameraForm.edit" class="field"><text class="field-label">编号</text><input v-model="cameraForm.code" class="input" /></view><view class="field"><text class="field-label">名称</text><input v-model="cameraForm.name" class="input" /></view><view class="field"><text class="field-label">所属组织</text><picker :range="orgs.filter(x=>!x.archived).map(x=>x.name)" :value="Math.max(0,orgs.filter(x=>!x.archived).findIndex(x=>x.id===cameraForm.org_id))" @change="cameraForm.org_id=orgs.filter(x=>!x.archived)[Number($event.detail.value)]?.id??null"><view class="input">{{ orgs.find(x=>x.id===cameraForm.org_id)?.name||'请选择' }}</view></picker></view><view class="field"><text class="field-label">快照间隔（秒）</text><input v-model="cameraForm.interval_s" class="input" type="number" /></view><button class="primary" :loading="busy" @click="saveCamera">{{ cameraForm.edit?'保存':'登记摄像头' }}</button></view></view>
  </view>
</template>

<style scoped>
.disease-panel{gap:12px}.toolbar,.section-head,.record-toggle,.camera-row,.kv{display:flex;align-items:center;justify-content:space-between;gap:10px}.section-title{font-size:16px;font-weight:650;color:#294432}.compact{min-height:36px;padding:6px 12px;font-size:12px}.filter-toggle{display:flex;align-items:center;gap:7px;width:100%;background:#edf3ef;color:#45634d;padding:10px 12px;font-size:12px}.filter-toggle>text:last-child{margin-left:auto}.card{background:#fff;border:1px solid #e5ebe7;border-radius:15px;padding:14px}.stack{display:flex;flex-direction:column;gap:10px}.event-card{padding:0 14px}.record-toggle{width:100%;background:transparent;text-align:left;padding:13px 0}.list-title{display:block;font-size:13px;font-weight:600;color:#36523c}.event-side{display:flex;align-items:center;gap:6px}.actions{display:flex;gap:6px;flex-wrap:wrap}.camera-row{padding:10px 0;border-top:1px solid #edf1ed}.camera-row>view:first-child{min-width:0;flex:1}.pagination{display:flex;align-items:center;justify-content:center;gap:14px;font-size:12px}.pagination button{padding:6px 12px;font-size:12px}.overlay{position:fixed;inset:0;background:#102a2266;z-index:100;display:flex;align-items:flex-end;justify-content:center}.bottom-sheet{width:100%;max-width:560px;max-height:88vh;background:#fff;border-radius:22px 22px 0 0;padding:10px 20px calc(20px + env(safe-area-inset-bottom))}.sheet-heading{display:flex;align-items:center;justify-content:space-between;margin-bottom:12px}.sheet-title{font-size:18px;font-weight:650;color:#36513b}.detail-scroll{max-height:72vh}.image-wrap{position:relative;width:100%;background:#f1f4f2;border-radius:12px;overflow:hidden}.event-image{display:block;width:100%;height:360px}.image-box{position:absolute;border:2px solid #2aa36a;pointer-events:none}.image-box text{position:absolute;top:-18px;left:-2px;background:#2aa36a;color:#fff;font-size:10px;padding:1px 4px;white-space:nowrap}.kv{border-top:1px solid #edf1ed;padding:9px 0;font-size:12px;align-items:flex-start}.kv>text:last-child{text-align:right;max-width:65%}
</style>
