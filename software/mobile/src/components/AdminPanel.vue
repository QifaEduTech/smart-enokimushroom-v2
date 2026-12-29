<script setup>
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { request, previewImage } from '../services/api.js'
import { statusLabel, timeLabel } from '../utils/format.mjs'
import AppIcon from './AppIcon.vue'
import SectionTabs from './SectionTabs.vue'

const props = defineProps({ isAdmin: Boolean, initialTab: String })
const emit = defineEmits(['unauthorized', 'refresh'])
const tab = ref(['devices','orgs','users','codes'].includes(props.initialTab) ? props.initialTab : 'devices')
const tabs = [{ value: 'devices', label: '设备' }, { value: 'orgs', label: '组织菌房' }, { value: 'users', label: '用户' }, { value: 'codes', label: '病害类别' }]
const orgs = ref([]), rooms = ref([]), devices = ref([]), users = ref([]), codes = ref([]), batches = ref([])
const loading = ref(false), busy = ref(false), error = ref(''), notice = ref('')
const sheet = reactive({ open: false, title: '', kind: '', form: {}, detail: null, secret: '' })
const roles = ['admin','operator','viewer'], roleNames = ['管理员','操作员','只读']
const deviceTypes = ['controller','camera','sensor','actuator'], deviceTypeNames = ['控制器','摄像头','传感器','执行器']
const risks = ['PENDING','LOW','MEDIUM','HIGH'], riskNames = ['待评估','低','中','高']
const orgName = id => orgs.value.find(row => row.id === id)?.name || '未分配'
const roomName = id => rooms.value.find(row => row.id === id)?.name || '未分配'
const roomOptions = computed(() => rooms.value.filter(row => !row.archived && (!sheet.form.org_id || row.org_id === sheet.form.org_id)))
const activeOrgs = computed(() => orgs.value.filter(row => !row.archived))
function fail(e) { if (e?.status === 401) emit('unauthorized'); else error.value = e?.message || '操作失败' }
const load = async () => {
  loading.value = true; error.value = ''
  try {
    const tasks = [request('/api/orgs'), request('/api/rooms'), request('/api/devices?include_archived=true'), request('/api/disease-codes')]
    if (props.isAdmin && tab.value === 'users') tasks.push(request('/api/users'))
    const result = await Promise.all(tasks)
    orgs.value = result[0]; rooms.value = result[1]
    devices.value = result[2].map(({ secret, ...row }) => row)
    codes.value = result[3]
    if (props.isAdmin && tab.value === 'users' && result[4]) users.value = result[4]
  } catch (e) { fail(e) } finally { loading.value = false }
}
const showArchived = ref(false)
const visibleDevices = computed(() => showArchived.value ? devices.value : devices.value.filter(row => !row.archived))
function openSheet(kind, title, form = {}) { Object.assign(sheet, { open: true, kind, title, form: { ...form }, detail: null, secret: '' }) }
function closeSheet() { sheet.open = false; sheet.secret = ''; sheet.detail = null }
function orgForm(row) { openSheet(row ? 'org-edit' : 'org-create', row ? '编辑组织' : '新建组织', row ? { id: row.id, name: row.name, note: row.note || '' } : { code: '', name: '', note: '' }) }
function roomForm(row) { openSheet(row ? 'room-edit' : 'room-create', row ? '编辑菌房' : '新建菌房', row ? { id: row.id, name: row.name, org_id: row.org_id, note: row.note || '' } : { code: '', name: '', org_id: orgs.value[0]?.id ?? null, note: '' }) }
function deviceForm(row, camera = false) { openSheet(row ? 'device-edit' : camera ? 'camera-create' : 'device-create', row ? '编辑设备' : camera ? '登记摄像头' : '登记设备', row ? { device_id: row.device_id, name: row.name, org_id: row.org_id, room_id: row.room_id } : { code: '', name: '', type: camera ? 'camera' : 'controller', org_id: orgs.value[0]?.id ?? null, room_id: null, interval_s: 1 }) }
function userForm(row, kind = 'edit') { openSheet(`user-${kind}`, kind === 'create' ? '新建用户' : kind === 'password' ? '重置密码' : '编辑用户', kind === 'create' ? { username: '', password: '', role: 'operator', org_id: orgs.value[0]?.id ?? null, display_name: '' } : row ? { id: row.id, username: row.username, role: row.role, org_id: row.org_id, display_name: row.display_name || '', password: '' } : {}) }
function codeForm(row) { openSheet('code-edit', '编辑病害类别', { code: row.code, name: row.name, risk_hint: row.risk_hint, note: row.note || '' }) }
async function submit() {
  if (!props.isAdmin || busy.value) return
  const f = sheet.form
  busy.value = true; error.value = ''
  try {
    let result
    if (sheet.kind === 'org-create') result = await request('/api/orgs', { method: 'POST', data: { code: f.code.trim(), name: f.name.trim(), note: f.note } })
    else if (sheet.kind === 'org-edit') await request(`/api/orgs/${f.id}`, { method: 'PATCH', data: { name: f.name.trim(), note: f.note } })
    else if (sheet.kind === 'room-create') result = await request('/api/rooms', { method: 'POST', data: { code: f.code.trim(), name: f.name.trim(), org_id: f.org_id, note: f.note } })
    else if (sheet.kind === 'room-edit') await request(`/api/rooms/${f.id}`, { method: 'PATCH', data: { name: f.name.trim(), org_id: f.org_id, note: f.note } })
    else if (sheet.kind === 'device-create') result = await request('/api/devices', { method: 'POST', data: { code: f.code.trim(), name: f.name.trim(), type: f.type, org_id: f.org_id, room_id: f.room_id } })
    else if (sheet.kind === 'camera-create') result = await request('/api/cameras', { method: 'POST', data: { code: f.code.trim(), name: f.name.trim(), org_id: f.org_id, room_id: f.room_id, interval_s: Number(f.interval_s) } })
    else if (sheet.kind === 'device-edit') await request(`/api/devices/${f.device_id}`, { method: 'PATCH', data: { name: f.name.trim(), org_id: f.org_id, room_id: f.room_id } })
    else if (sheet.kind === 'user-create') result = await request('/api/users', { method: 'POST', data: { username: f.username.trim(), password: f.password, role: f.role, org_id: f.role === 'admin' ? null : f.org_id, display_name: f.display_name || null } })
    else if (sheet.kind === 'user-edit') await request(`/api/users/${f.id}`, { method: 'PATCH', data: { role: f.role, org_id: f.role === 'admin' ? null : f.org_id, display_name: f.display_name || null } })
    else if (sheet.kind === 'user-password') await request(`/api/users/${f.id}/password`, { method: 'POST', data: { password: f.password } })
    else if (sheet.kind === 'code-edit') await request(`/api/disease-codes/${f.code}`, { method: 'PUT', data: { name: f.name.trim(), risk_hint: f.risk_hint, note: f.note } })
    if (result?.secret) { sheet.secret = result.secret; sheet.title = '凭据仅显示一次' } else { closeSheet(); notice.value = '操作已保存' }
    await load(); emit('refresh')
  } catch (e) { fail(e) } finally { busy.value = false }
}
async function deviceAction(row, action) {
  if (!props.isAdmin || busy.value) return
  busy.value = true; error.value = ''
  try {
    if (action === 'diagnostics') {
      const detail = await request(`/api/devices/${row.device_id}/diagnostics`)
      openSheet('diagnostics', `设备诊断 · ${row.device_id}`, {}); sheet.detail = detail
    } else if (action === 'bind') {
      batches.value = await request('/api/batches')
      openSheet('device-bind', `绑定设备 · ${row.device_id}`, { device_id: row.device_id, batch_id: row.batch_id || null })
    } else if (action === 'unbind') {
      await request(`/api/devices/${row.device_id}/unbind`, { method: 'POST' }); notice.value = '设备已解绑'; await load()
    } else if (action === 'secret') {
      const result = await request(`/api/devices/${row.device_id}/secret`, { method: 'POST' })
      openSheet('secret', '新设备凭据', {}); sheet.secret = result.secret
    } else if (action === 'snapshot') await previewImage(`/api/cameras/${row.device_id}/preview`)
  } catch (e) { fail(e) } finally { busy.value = false }
}
async function submitBind() {
  if (!sheet.form.batch_id) { error.value = '请选择绑定批次'; return }
  busy.value = true
  try { await request(`/api/devices/${sheet.form.device_id}/bind`, { method: 'POST', data: { batch_id: sheet.form.batch_id } }); closeSheet(); notice.value = '设备已绑定'; await load() }
  catch (e) { fail(e) } finally { busy.value = false }
}
async function toggleOrg(row) {
  if (!props.isAdmin || busy.value) return
  busy.value = true
  try { await request(`/api/orgs/${row.id}`, { method: 'PATCH', data: { archived: !row.archived } }); await load() }
  catch (e) { fail(e) } finally { busy.value = false }
}
async function toggleDevice(row) {
  if (!props.isAdmin || busy.value) return
  busy.value = true
  try { await request(`/api/devices/${row.device_id}`, { method: 'PATCH', data: { archived: !row.archived } }); notice.value = row.archived ? '设备已恢复' : '设备已归档'; await load() }
  catch (e) { fail(e) } finally { busy.value = false }
}
async function toggleUser(row) {
  if (!props.isAdmin || busy.value) return
  busy.value = true
  try { await request(`/api/users/${row.id}/${row.disabled?'enable':'disable'}`, { method: 'POST' }); await load() }
  catch (e) { fail(e) } finally { busy.value = false }
}
watch(tab, load)
watch(() => props.initialTab, value => { if (tabs.some(item => item.value === value)) tab.value = value })
onMounted(load)
</script>

<template>
  <view class="panel admin-panel">
    <SectionTabs v-model="tab" :items="tabs" />
    <view class="toolbar"><text class="muted small">{{ props.isAdmin?'管理员可维护台账与账号':'查看不需要管理员；写操作仅管理员可用' }}</text><button class="secondary compact" :disabled="loading" @click="load">刷新</button></view>
    <text v-if="error" class="notice error">{{ error }}</text><text v-if="notice" class="notice success">{{ notice }}</text>

    <template v-if="tab==='devices'">
      <view class="section-head"><text class="section-title">设备台账</text><view class="actions"><label class="muted small"><switch :checked="showArchived" style="transform:scale(0.7)" @change="showArchived=$event.detail.value" />已归档</label><button v-if="isAdmin" class="secondary compact" @click="deviceForm(null,true)">摄像头</button><button v-if="isAdmin" class="primary compact" @click="deviceForm()">登记设备</button></view></view>
      <view v-if="!visibleDevices.length" class="card empty">暂无设备</view>
      <view v-for="row in visibleDevices" :key="row.device_id" class="card device-card"><view class="row"><view><text class="list-title">{{ row.device_id }}</text><text class="muted small">{{ row.name }} · {{ deviceTypeNames[deviceTypes.indexOf(row.type)]||row.type }}{{ row.archived?' · 已归档':'' }}</text></view><text v-if="row.archived" class="pill">已归档</text><text v-else class="pill">{{ row.online?'在线':row.recently_seen?'最近在线':'离线' }}</text></view><view class="kv"><text>组织 / 菌房</text><text>{{ orgName(row.org_id) }} / {{ roomName(row.room_id) }}</text></view><view class="kv"><text>绑定批次</text><text>{{ row.batch_code||'未绑定' }}</text></view><view class="actions"><button class="text-button" @click="deviceAction(row,'diagnostics')">诊断</button><button v-if="row.type==='camera'&&!row.archived" class="text-button" @click="deviceAction(row,'snapshot')">快照</button><template v-if="isAdmin"><button class="text-button" @click="deviceForm(row)">编辑</button><button v-if="!row.archived&&row.type!=='camera'" class="text-button" @click="deviceAction(row,'bind')">绑定</button><button v-if="row.batch_id" class="text-button" @click="deviceAction(row,'unbind')">解绑</button><button v-if="!row.archived" class="text-button" @click="deviceAction(row,'secret')">轮换凭据</button><button class="text-button" @click="toggleDevice(row)">{{ row.archived?'恢复':'归档' }}</button></template></view></view>
    </template>

    <template v-else-if="tab==='orgs'">
      <view class="section-head"><text class="section-title">组织</text><button v-if="isAdmin" class="primary compact" @click="orgForm()">新建组织</button></view>
      <view v-for="row in orgs" :key="row.id" class="card"><view class="row"><view><text class="list-title">{{ row.name }}</text><text class="muted small">{{ row.code }} · {{ row.archived?'已归档':'启用' }}</text></view><button v-if="isAdmin" class="text-button" @click="orgForm(row)">编辑</button><button v-if="isAdmin" class="text-button" @click="toggleOrg(row)">{{ row.archived?'恢复':'归档' }}</button></view></view>
      <view class="section-head"><text class="section-title">菌房</text><button v-if="isAdmin" class="primary compact" @click="roomForm()">新建菌房</button></view>
      <view v-for="row in rooms" :key="row.id" class="card"><view class="row"><view><text class="list-title">{{ row.name }}</text><text class="muted small">{{ row.code }} · {{ orgName(row.org_id) }}</text></view><button v-if="isAdmin" class="text-button" @click="roomForm(row)">编辑</button></view></view>
    </template>

    <template v-else-if="tab==='users'">
      <view v-if="!isAdmin" class="card empty">用户权限仅管理员可见</view><template v-else><view class="section-head"><text class="section-title">用户账号</text><button class="primary compact" @click="userForm(null,'create')">新建用户</button></view><view v-for="row in users" :key="row.id" class="card"><view class="row"><view><text class="list-title">{{ row.username }}</text><text class="muted small">{{ roleNames[roles.indexOf(row.role)]||row.role }} · {{ row.org_name||'全局' }} · {{ row.disabled?'已停用':'正常' }}</text></view><text class="pill">{{ row.display_name||'未设置显示名' }}</text></view><view class="actions"><button class="text-button" @click="userForm(row,'edit')">编辑</button><button class="text-button" @click="userForm(row,'password')">重置密码</button><button class="text-button" @click="toggleUser(row)">{{ row.disabled?'启用':'停用' }}</button></view></view></template>
    </template>

    <template v-else>
      <view class="section-head"><text class="section-title">病害类别映射</text></view><view v-for="row in codes" :key="row.code" class="card"><view class="row"><view><text class="list-title">{{ row.name }}</text><text class="muted small">{{ row.code }} · 风险 {{ riskNames[risks.indexOf(row.risk_hint)]||row.risk_hint }}</text></view><button v-if="isAdmin" class="text-button" @click="codeForm(row)">编辑</button></view><text class="muted small">{{ row.note }}</text></view>
    </template>

    <view v-if="sheet.open" class="overlay" @click.self="closeSheet"><view class="bottom-sheet"><view class="sheet-heading"><text class="sheet-title">{{ sheet.title }}</text><button class="icon-button" @click="closeSheet"><AppIcon name="close" /></button></view><scroll-view scroll-y class="sheet-scroll">
      <view v-if="sheet.secret" class="stack"><text class="notice warning">凭据仅完整显示一次，关闭后不可查询。请保存到终端配置，不要投屏或入 Git。</text><text class="code">{{ sheet.secret }}</text><button class="primary" @click="closeSheet">我已保存</button></view>
      <view v-else-if="sheet.kind==='diagnostics'&&sheet.detail" class="stack"><text class="section-title">{{ sheet.detail.device?.device_id }}</text><text class="notice">{{ sheet.detail.reason }}</text><view class="kv"><text>状态</text><text>{{ statusLabel(sheet.detail.status) }}</text></view><view class="kv"><text>最近心跳</text><text>{{ timeLabel(sheet.detail.last_seen) }}</text></view><view class="kv"><text>待回执命令</text><text>{{ sheet.detail.pending_commands?.length||0 }}</text></view><text class="muted small">{{ sheet.detail.note }}</text></view>
      <view v-else-if="sheet.kind==='device-bind'" class="stack"><text class="muted small">仅 device 来源批次可绑定控制器。</text><picker :range="batches.map(x=>`${x.code} · ${x.name}`)" :value="Math.max(0,batches.findIndex(x=>x.id===sheet.form.batch_id))" @change="sheet.form.batch_id=batches[Number($event.detail.value)]?.id??null"><view class="input">{{ batches.find(x=>x.id===sheet.form.batch_id)?.code||'选择批次' }}</view></picker><button class="primary" :loading="busy" @click="submitBind">绑定设备</button></view>
      <template v-else>
        <view v-if="['org-create','room-create','device-create','camera-create'].includes(sheet.kind)" class="field"><text class="field-label">编号</text><input v-model="sheet.form.code" class="input" /></view>
        <view v-if="sheet.kind!=='user-password'" class="field"><text class="field-label">名称 / 显示名</text><input v-model="sheet.form.name" class="input" /></view>
        <view v-if="sheet.kind==='user-create'" class="field"><text class="field-label">用户名</text><input v-model="sheet.form.username" class="input" /></view>
        <view v-if="['user-create','user-password'].includes(sheet.kind)" class="field"><text class="field-label">口令（至少10位）</text><input v-model="sheet.form.password" class="input" :password="true" /></view>
        <view v-if="['user-create','user-edit'].includes(sheet.kind)" class="field"><text class="field-label">角色</text><picker :range="roleNames" :value="roles.indexOf(sheet.form.role)" @change="sheet.form.role=roles[Number($event.detail.value)]"><view class="input">{{ roleNames[roles.indexOf(sheet.form.role)] }}</view></picker></view>
        <view v-if="['device-create','camera-create'].includes(sheet.kind)" class="field"><text class="field-label">设备类型</text><picker :range="deviceTypeNames" :value="deviceTypes.indexOf(sheet.form.type)" @change="sheet.form.type=deviceTypes[Number($event.detail.value)]"><view class="input">{{ deviceTypeNames[deviceTypes.indexOf(sheet.form.type)] }}</view></picker></view>
        <view v-if="sheet.kind==='camera-create'" class="field"><text class="field-label">快照间隔（秒）</text><input v-model="sheet.form.interval_s" class="input" type="number" /></view>
        <view v-if="['room-create','room-edit','device-create','camera-create','device-edit','user-create','user-edit'].includes(sheet.kind)&&sheet.kind!=='org-create'&&sheet.kind!=='org-edit'" class="field"><text class="field-label">所属组织</text><picker :range="activeOrgs.map(x=>x.name)" :value="Math.max(0,activeOrgs.findIndex(x=>x.id===sheet.form.org_id))" @change="sheet.form.org_id=activeOrgs[Number($event.detail.value)]?.id??null"><view class="input">{{ orgName(sheet.form.org_id) }}</view></picker></view>
        <view v-if="['room-create','room-edit','device-create','camera-create','device-edit'].includes(sheet.kind)" class="field"><text class="field-label">所属菌房</text><picker :range="roomOptions.map(x=>x.name)" :value="Math.max(0,roomOptions.findIndex(x=>x.id===sheet.form.room_id))" @change="sheet.form.room_id=roomOptions[Number($event.detail.value)]?.id??null"><view class="input">{{ roomName(sheet.form.room_id) }}</view></picker></view>
        <view v-if="sheet.kind==='user-create'||sheet.kind==='user-edit'" class="field"><text class="field-label">显示名</text><input v-model="sheet.form.display_name" class="input" /></view>
        <view v-if="sheet.kind==='code-edit'" class="stack"><view class="field"><text class="field-label">类别代码</text><text class="input">{{ sheet.form.code }}</text></view><view class="field"><text class="field-label">显示名称</text><input v-model="sheet.form.name" class="input" /></view><view class="field"><text class="field-label">风险提示</text><picker :range="riskNames" :value="risks.indexOf(sheet.form.risk_hint)" @change="sheet.form.risk_hint=risks[Number($event.detail.value)]"><view class="input">{{ riskNames[risks.indexOf(sheet.form.risk_hint)] }}</view></picker></view></view>
        <view v-if="['org-create','org-edit','room-create','room-edit','code-edit'].includes(sheet.kind)" class="field"><text class="field-label">说明</text><textarea v-model="sheet.form.note" class="textarea" auto-height /></view>
        <button class="primary" :loading="busy" @click="submit">保存</button>
      </template>
    </scroll-view></view></view>
  </view>
</template>

<style scoped>
.admin-panel{gap:12px}.toolbar,.section-head,.row,.kv{display:flex;align-items:center;justify-content:space-between;gap:10px}.section-title{font-size:16px;font-weight:650;color:#294432}.compact{min-height:36px;padding:6px 12px;font-size:12px}.card{background:#fff;border:1px solid #e5ebe7;border-radius:15px;padding:14px}.stack{display:flex;flex-direction:column;gap:10px}.list-title{display:block;font-size:13px;font-weight:600;color:#36523c}.device-card .kv,.card>.kv{border-top:1px solid #edf1ed;margin-top:8px;padding-top:8px;font-size:12px}.actions{display:flex;gap:6px;flex-wrap:wrap;margin-top:8px}.overlay{position:fixed;inset:0;background:#102a2266;z-index:100;display:flex;align-items:flex-end;justify-content:center}.bottom-sheet{width:100%;max-width:560px;max-height:88vh;background:#fff;border-radius:22px 22px 0 0;padding:10px 20px calc(20px + env(safe-area-inset-bottom))}.sheet-heading{display:flex;align-items:center;justify-content:space-between;margin-bottom:12px}.sheet-title{font-size:18px;font-weight:650;color:#36513b}.sheet-scroll{max-height:72vh}.code{white-space:pre-wrap;word-break:break-all;background:#f3f6f4;padding:12px;border-radius:9px;font-size:12px}
</style>
