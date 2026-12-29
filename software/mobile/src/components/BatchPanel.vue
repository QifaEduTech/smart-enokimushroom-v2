<script setup>
import { computed, onMounted, onBeforeUnmount, reactive, ref } from 'vue'
import { request } from '../services/api.js'
import { sourceLabel, errorMessage } from '../utils/format.mjs'
import AppIcon from './AppIcon.vue'
import SectionTabs from './SectionTabs.vue'

const section = ref('list'), filter = ref('active'), search = ref(''), page = ref(1), showHelp = ref(false)
const filteredBatches = computed(() => {
  const query = search.value.trim().toLowerCase()
  return batches.value.filter(row => Boolean(row.archived) === (filter.value === 'archived') && (!query || `${row.code} ${row.name}`.toLowerCase().includes(query)))
})
const pageCount = computed(() => Math.max(1, Math.ceil(filteredBatches.value.length / 4)))
const currentPage = computed(() => Math.min(page.value, pageCount.value))
const visibleBatches = computed(() => filteredBatches.value.slice((currentPage.value - 1) * 4, currentPage.value * 4))
const props = defineProps({ batchId: [Number, String], overview: Object, isAdmin: Boolean })
const emit = defineEmits(['refresh', 'unauthorized', 'select-batch'])
const batches = ref([]), loading = ref(false), busy = ref(''), error = ref(''), success = ref('')
const create = reactive({ code: '', name: '', room: '', source: 'simulated', stage: '培育期' })
const sources = ['simulated', 'replay', 'device']
const sourceNames = sources.map(sourceLabel)
const stage = ref(''), stageTouched = ref(false), deviceId = ref(''), createdCode = ref('')
const current = computed(() => batches.value.find(b => String(b.id) === String(props.batchId)) || (String(props.overview?.batch?.id) === String(props.batchId) ? props.overview.batch : null))
const modeName = value => ({ AUTO: '自动', MANUAL: '手动', PAUSED: '暂停' })[value] || value || '未设置'
let alive = true
onBeforeUnmount(() => { alive = false })
function fail(e) {
  if (e?.status === 401 || e?.statusCode === 401) emit('unauthorized')
  if (alive) error.value = e?.message || errorMessage(e)
}
async function load() {
  if (loading.value) return
  loading.value = true; error.value = ''
  try {
    const rows = await request('/api/batches')
    if (!alive) return
    batches.value = rows
    if (!stageTouched.value) stage.value = current.value?.stage || ''
  } catch (e) { fail(e) } finally { if (alive) loading.value = false }
}
async function perform(key, fn) {
  if (busy.value) return
  busy.value = key; error.value = ''; success.value = ''
  try { await fn() } catch (e) { fail(e) } finally { if (alive) busy.value = '' }
}
function confirm(title, content) {
  return new Promise(resolve => uni.showModal({ title, content, success: result => resolve(result.confirm === true), fail: () => resolve(false) }))
}
function replaceBatch(row) {
  batches.value = batches.value.some(b => b.id === row.id) ? batches.value.map(b => b.id === row.id ? row : b) : [row, ...batches.value]
}
function createBatch() {
  return perform('create', async () => {
    const data = Object.fromEntries(Object.entries(create).map(([k, v]) => [k, v.trim()]))
    if (!/^[A-Za-z0-9_-]{1,80}$/.test(data.code)) throw new Error('批次编号须为1至80位字母、数字、下划线或短横线')
    if (data.code === createdCode.value) throw new Error('此编号已创建成功，请更换编号后再创建')
    if (!data.name || !data.room || data.name.length > 120 || data.room.length > 120) throw new Error('批次名称和菌房必填，且各不超过120字')
    if (!data.stage || data.stage.length > 40) throw new Error('阶段必填，且不超过40字')
    const row = await request('/api/batches', { method: 'POST', data })
    createdCode.value = data.code
    if (alive) { replaceBatch(row); success.value = `批次 ${row.code} 已创建；再次创建请修改编号。` }
    emit('select-batch', row.id); emit('refresh')
  })
}
function saveStage() {
  return perform('stage', async () => {
    const value = stage.value.trim()
    if (!value || value.length > 40) throw new Error('阶段必填，且不超过40字')
    if (!await confirm('确认变更阶段', '阶段变更会重置控制状态，并作废已下发但未完成的旧指令。是否继续？')) return
    if (!alive) return
    const row = await request(`/api/batches/${props.batchId}`, { method: 'PATCH', data: { stage: value } })
    if (alive) { replaceBatch(row); success.value = '阶段已更新，旧指令已作废。' }
    emit('refresh')
  })
}
function archiveBatch() {
  return perform('archive', async () => {
    const archived = !current.value.archived
    if (!await confirm(archived ? '确认归档批次' : '确认解除归档', archived ? '归档将切换为暂停模式并作废旧指令，停止模拟采样。是否继续？' : '解除归档不会自动恢复控制模式；请在监测控制中确认后切换模式。是否继续？')) return
    if (!alive) return
    const row = await request(`/api/batches/${props.batchId}`, { method: 'PATCH', data: { archived } })
    if (alive) { replaceBatch(row); success.value = archived ? '批次已归档。' : '已解除归档，控制模式仍需手动确认。' }
    emit('refresh')
  })
}
function bind() {
  return perform('bind', async () => {
    const id = deviceId.value.trim()
    if (!props.isAdmin || current.value?.source !== 'device') throw new Error('仅管理员可绑定设备来源批次')
    if (!/^[A-Za-z0-9_-]{1,80}$/.test(id)) throw new Error('控制器编号须为1至80位字母、数字、下划线或短横线')
    if (!await confirm('确认绑定控制器', `将控制器 ${id} 绑定到当前批次。每批次仅允许一个控制器，重复绑定会被拒绝。`)) return
    if (!alive) return
    await request('/api/devices/bind', { method: 'POST', data: { device_id: id, batch_id: Number(props.batchId) } })
    if (alive) success.value = '控制器已绑定，等待硬件接入；不代表设备已在线。'
    emit('refresh')
  })
}
onMounted(load)
</script>

<template>
  <view class="panel stack batch-workspace">
    <view class="workspace-toolbar">
      <text class="small muted">{{ section === 'create' ? '填写真实批次信息' : `${filteredBatches.length} 个${filter === 'active' ? '进行中' : '归档'}批次` }}</text>
      <view class="toolbar-actions">
        <button class="secondary icon-button" aria-label="刷新批次" :disabled="loading || !!busy" :loading="loading" @click="load"><AppIcon name="refresh" :size="18" /></button>
        <button v-if="section !== 'create'" class="primary compact-button" :disabled="!!busy" @click="section = 'create'"><AppIcon name="plus" :size="18" />新建</button>
        <button v-else class="secondary compact-button" :disabled="!!busy" @click="section = 'list'"><AppIcon name="arrow-left" :size="18" />返回列表</button>
      </view>
    </view>
    <SectionTabs v-if="section !== 'create'" v-model="section" :items="[{value:'list',label:'批次列表'},{value:'detail',label:'当前批次设置'}]" />
    <text v-if="error" class="notice error">{{ error }}</text>
    <text v-if="success" class="notice success">{{ success }}</text>

    <template v-if="section === 'list'">
      <view class="filter-row">
        <view class="filter-switch"><button :class="filter === 'active' ? 'filter-active' : ''" @click="filter = 'active'; page = 1">进行中</button><button :class="filter === 'archived' ? 'filter-active' : ''" @click="filter = 'archived'; page = 1">已归档</button></view>
        <text class="small muted">每页 4 条</text>
      </view>
      <view class="search-box"><AppIcon name="search" :size="18" /><input v-model="search" class="search-input" placeholder="搜索批次编号或名称" maxlength="120" @input="page = 1" /></view>
      <text v-if="loading" class="small muted">正在读取批次…</text>
      <view v-if="!loading && !visibleBatches.length" class="card empty-state">
        <AppIcon name="layers" :size="28" /><text>{{ search.trim() ? '没有匹配的批次' : filter === 'active' ? '暂无进行中的批次' : '暂无归档批次' }}</text>
        <button v-if="!search.trim() && filter === 'active'" class="primary" @click="section = 'create'">新建批次</button>
      </view>
      <view v-for="b in visibleBatches" :key="b.id" class="card batch-card" :class="{ 'is-current': String(b.id) === String(batchId) }">
        <view class="batch-summary"><view class="batch-mark"><AppIcon name="layers" :size="20" /></view><view class="batch-copy"><text class="batch-name">{{ b.name }}</text><text class="small muted">{{ b.code }}</text></view><text class="status-chip">{{ b.archived ? '已归档' : '进行中' }}</text></view>
        <text class="small muted">{{ b.room }} · {{ b.stage }} · {{ sourceLabel(b.source) }}</text>
        <view class="batch-footer"><text class="small" :class="String(b.id) === String(batchId) ? 'selected-label' : 'muted'">{{ String(b.id) === String(batchId) ? '当前工作批次' : '切换工作上下文' }}</text><button class="secondary compact-button" :disabled="!!busy" @click="String(b.id) === String(batchId) ? section = 'detail' : emit('select-batch', b.id)">{{ String(b.id) === String(batchId) ? '批次设置' : '选择批次' }}<AppIcon name="chevron" :size="16" /></button></view>
      </view>
      <view v-if="pageCount > 1" class="pagination"><button class="secondary" :disabled="currentPage <= 1" @click="page = currentPage - 1">上一页</button><text class="small muted">{{ currentPage }} / {{ pageCount }}</text><button class="secondary" :disabled="currentPage >= pageCount" @click="page = currentPage + 1">下一页</button></view>
      <button v-if="!current && batches.length" class="text-button" @click="section = 'create'">未选择批次？新建一个</button>
    </template>

    <template v-else-if="section === 'detail'">
      <view v-if="current" class="card stack">
        <view class="batch-summary"><view class="batch-mark"><AppIcon name="settings" :size="20" /></view><view class="batch-copy"><text class="batch-name">{{ current.name }}</text><text class="small muted">{{ current.code }} · {{ current.room }}</text></view></view>
        <view class="info-strip"><text>{{ sourceLabel(current.source) }} · 来源固定</text><text>{{ modeName(current.mode) }} · {{ current.archived ? '已归档' : '进行中' }}</text></view>
        <view class="field"><text class="field-label">生长阶段 · 必填</text><input v-model="stage" class="input" maxlength="40" placeholder="1–40字" @input="stageTouched = true" /></view>
        <text class="small warning">变更阶段会重置控制并作废旧指令。</text>
        <button class="primary" :disabled="!!busy || loading || !stage.trim() || stage.trim() === current.stage" :loading="busy === 'stage'" @click="saveStage">保存阶段</button>
        <view class="archive-row"><view class="batch-copy"><text class="field-label">{{ current.archived ? '解除归档' : '归档批次' }}</text><text class="small muted">{{ current.archived ? '解除后仍需手动确认控制模式' : '暂停控制与模拟采样，保留全部记录' }}</text></view><button :class="current.archived ? 'secondary' : 'danger'" :disabled="!!busy || loading" :loading="busy === 'archive'" @click="archiveBatch">{{ current.archived ? '解除归档' : '归档' }}</button></view>
        <view v-if="current.source === 'device'" class="stack device-binding">
          <text class="section-title">控制器绑定</text><text class="small muted">每批次仅限一个控制器；绑定不代表在线。</text>
          <view v-if="isAdmin" class="field"><text class="field-label">控制器编号</text><input v-model="deviceId" class="input" maxlength="80" placeholder="字母、数字、下划线或短横线" /><button class="secondary" :disabled="!!busy || !deviceId.trim()" :loading="busy === 'bind'" @click="bind">绑定控制器</button></view>
          <text v-else class="notice">仅管理员可绑定控制器。</text>
        </view>
      </view>
      <view v-else class="card empty-state"><text>尚未选择有效批次</text><button class="secondary" @click="section = 'list'">从列表选择</button><button class="primary" @click="section = 'create'">创建批次</button></view>
    </template>

    <view v-else-if="section === 'create'" class="card stack">
      <text class="section-title">新建批次</text>
      <view class="field"><text class="field-label">唯一编号 · 必填</text><input v-model="create.code" class="input" maxlength="80" placeholder="1–80位字母、数字、_ 或 -" /></view>
      <view class="form-grid"><view class="field"><text class="field-label">批次名称 · 必填</text><input v-model="create.name" class="input" maxlength="120" placeholder="最多120字" /></view><view class="field"><text class="field-label">菌房 · 必填</text><input v-model="create.room" class="input" maxlength="120" placeholder="所在菌房" /></view></view>
      <view class="field"><text class="field-label">数据来源 · 创建后固定</text><picker :range="sourceNames" :value="sources.indexOf(create.source)" @change="create.source = sources[Number($event.detail.value)]"><view class="input picker-value"><text>{{ sourceLabel(create.source) }}</text><AppIcon name="chevron" :size="16" /></view></picker></view>
      <view class="field"><text class="field-label">初始阶段 · 必填</text><input v-model="create.stage" class="input" maxlength="40" placeholder="最多40字" /></view>
      <text class="small muted">模拟仅演示；回放不可控制；设备需接入硬件。</text>
      <button class="text-button help-toggle" @click="showHelp = !showHelp">{{ showHelp ? '收起来源说明' : '了解数据来源' }}<AppIcon :name="showHelp ? 'close' : 'more'" :size="16" /></button>
      <view v-if="showHelp" class="info-strip"><text>模拟数据与回执不是硬件实测；回放仅分析历史；设备来源等待真实硬件。编号不会自动生成，请勿重复提交。</text></view>
      <button class="primary" :disabled="!!busy || !create.code.trim() || create.code.trim() === createdCode" :loading="busy === 'create'" @click="createBatch">创建并选择</button>
    </view>
  </view>
</template>

<style scoped>
.batch-workspace { gap: 12px; color: #172a24; }
.stack, .field, .card, .batch-copy { min-width: 0; }
text { overflow-wrap: anywhere; }
button { max-width: 100%; min-height: 40px; margin: 0; }
.workspace-toolbar, .toolbar-actions, .filter-row, .batch-summary, .batch-footer, .archive-row, .pagination, .picker-value { display: flex; align-items: center; justify-content: space-between; gap: 10px; min-width: 0; }
.toolbar-actions { flex-shrink: 0; }
.compact-button, .icon-button { display: flex; align-items: center; justify-content: center; gap: 6px; font-size: 12px; padding: 0 12px; }
.icon-button { width: 40px; padding: 0; }
.card { border: 1px solid #e5ebe7; border-radius: 16px; background: #fff; padding: 14px; box-shadow: none; }
.filter-switch { display: flex; gap: 4px; background: #eaf0eb; border-radius: 12px; padding: 3px; }
.filter-switch button { padding: 0 14px; font-size: 12px; background: transparent; color: #7e8b85; border-radius: 9px; }
.filter-switch .filter-active { background: #132d25; color: #fff; }
.search-box { display: flex; align-items: center; gap: 8px; padding: 0 12px; border: 1px solid #e5ebe7; border-radius: 12px; background: #fff; color: #7e8b85; }
.search-input { height: 44px; min-width: 0; flex: 1; font-size: 13px; }
.batch-card { display: flex; flex-direction: column; gap: 10px; }
.is-current { border-color: #a5c8a9; }
.batch-mark { display: flex; align-items: center; justify-content: center; flex: 0 0 38px; height: 38px; border-radius: 12px; background: #edf5e8; color: #132d25; }
.batch-copy { display: flex; flex: 1; flex-direction: column; gap: 4px; }
.batch-name { font-size: 14px; font-weight: 650; }
.status-chip { flex-shrink: 0; font-size: 10px; padding: 4px 7px; background: #f0f4f1; border-radius: 6px; color: #62756a; }
.batch-footer, .archive-row, .device-binding { border-top: 1px solid #eef1ef; padding-top: 12px; }
.selected-label { color: #285c3b; }
.info-strip { display: flex; flex-direction: column; gap: 6px; border-radius: 10px; padding: 10px 12px; background: #f5f7fa; font-size: 12px; color: #7e8b85; line-height: 1.6; }
.form-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; }
.input { width: 100%; box-sizing: border-box; min-height: 44px; font-size: 13px; }
.empty-state { display: flex; flex-direction: column; align-items: center; gap: 14px; padding: 22px 14px; color: #7e8b85; font-size: 13px; }
.empty-state button { width: 100%; }
.pagination { justify-content: center; }
.pagination button { padding: 0 12px; font-size: 12px; }
.help-toggle { display: flex; align-items: center; justify-content: space-between; width: 100%; font-size: 12px; }
@media (max-width: 350px) { .workspace-toolbar > text { font-size: 11px; } .toolbar-actions { gap: 6px; } .compact-button { padding: 0 9px; } .batch-footer { gap: 6px; } .batch-footer > text { font-size: 11px; } }
</style>
