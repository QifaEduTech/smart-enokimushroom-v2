<script setup>
import { computed, onMounted, onBeforeUnmount, reactive, ref } from 'vue'
import { request } from '../services/api.js'
import AppIcon from './AppIcon.vue'

const props = defineProps({ batchId: [Number, String], overview: Object, isAdmin: Boolean })
const emit = defineEmits(['refresh', 'unauthorized', 'connection'])
const health = ref(null), healthLoading = ref(false), healthError = ref('')
const settingsLoading = ref(false), settingsLoaded = ref(false), settingsError = ref('')
const saving = ref(false), saveError = ref(''), saved = ref('')
const form = reactive({ llm_base_url: '', llm_model: '', embedding_base_url: '', embedding_model: '', llm_api_key: '', embedding_api_key: '' })
const agentForm = reactive({ agent_enabled: false, agent_provider: 'ollama', agent_base_url: 'http://127.0.0.1:11435', agent_model: 'qwen3:4b', agent_api_key: '' })
const agentLoading = ref(false), agentLoaded = ref(false), agentSaving = ref(false), agentError = ref(''), agentSaved = ref(''), agentKeyConfigured = ref(false)
const configured = reactive({ llm: false, embedding: false })
const view = ref('home'), detailsOpen = ref(false), advancedOpen = ref(false)
const helpOpen = ref(false), disclaimerOpen = ref(false), formHelpOpen = ref(false)
let alive = true
onBeforeUnmount(() => { alive = false; form.llm_api_key = ''; form.embedding_api_key = ''; agentForm.agent_api_key = '' })
const formFields = [
  { key: 'llm_base_url', label: '生成模型服务地址', placeholder: 'https://服务地址/v1 或 http://127.0.0.1:端口/v1' },
  { key: 'llm_model', label: '生成模型名称', placeholder: '服务实际提供的模型标识' },
  { key: 'embedding_base_url', label: '向量模型服务地址', placeholder: '远程HTTPS或本地HTTP地址；使用本地模型可留空' },
  { key: 'embedding_model', label: '向量模型名称', placeholder: '与向量服务匹配的模型标识；使用本地模型可留空' }
]
// Explicit allowlist: never expose instance, model paths, fingerprints or raw health payloads.
const readiness = computed(() => health.value ? [
  { label: '数据库', value: health.value.database === 'ready' ? '已就绪' : (health.value.database || '未知') },
  { label: '视觉模型', value: readyLabel(health.value.vision?.model_ready ?? health.value.model_ready) },
  { label: '视觉模型说明', value: health.value.vision?.reason || '未提供说明' },
  { label: '向量模型', value: readyLabel(health.value.embedding?.ready) },
  { label: '向量模型说明', value: health.value.embedding?.reason || '未提供说明' },
  { label: '向量模型名称', value: health.value.embedding?.model || '未提供' },
  { label: '生成服务配置', value: health.value.llm_configured ? '已配置（不代表实际调用成功）' : '未配置，保留检索证据模式' },
  { label: '硬件', value: health.value.hardware === 'interfaces_only' ? '仅预留接口，未完成实机验收' : (health.value.hardware || '未返回状态') }
] : [])
const summary = computed(() => health.value ? [
  { label: '数据库', value: readiness.value[0].value, ready: health.value.database === 'ready' },
  { label: '视觉模型', value: readyLabel(health.value.vision?.model_ready ?? health.value.model_ready), ready: (health.value.vision?.model_ready ?? health.value.model_ready) === true },
  { label: '向量模型', value: readyLabel(health.value.embedding?.ready), ready: health.value.embedding?.ready === true },
  { label: '生成服务', value: health.value.llm_configured ? '已配置 · 待调用验证' : '未配置', ready: health.value.llm_configured === true }
] : [])
const detailReadiness = computed(() => readiness.value.filter(item => ['视觉模型说明', '向量模型说明', '向量模型名称', '硬件'].includes(item.label)))
const readyCount = computed(() => summary.value.filter(item => item.ready).length)
function openSettings() { if (!props.isAdmin) return; view.value = 'models' }
function openAgentSettings() { if (!props.isAdmin) return; view.value = 'agent'; loadAgentSettings() }
async function loadAgentSettings() {
  if (!props.isAdmin || agentLoading.value) return
  agentLoading.value = true; agentError.value = ''
  try {
    const result = await request('/api/agent/settings')
    agentForm.agent_enabled = Boolean(result.agent_enabled)
    agentForm.agent_provider = result.agent_provider || 'ollama'
    agentForm.agent_base_url = result.agent_base_url || ''
    agentForm.agent_model = result.agent_model || ''
    agentKeyConfigured.value = Boolean(result.agent_key_configured)
    agentLoaded.value = true
  } catch (error) { agentError.value = message(error) } finally { agentLoading.value = false }
}
async function saveAgentSettings() {
  if (!props.isAdmin || !agentLoaded.value || agentSaving.value) return
  if (!agentForm.agent_model.trim()) { agentError.value = '请填写模型名称'; return }
  agentSaving.value = true; agentError.value = ''; agentSaved.value = ''
  try {
    if (!await confirm('将修改种植对话助手的服务配置。密钥留空保留原值，保存后需重新检查模型与工具调用能力。是否继续？')) return
    if (!alive) return
    const data = { agent_enabled: agentForm.agent_enabled, agent_provider: agentForm.agent_provider, agent_base_url: agentForm.agent_base_url.trim().replace(/\/$/,''), agent_model: agentForm.agent_model.trim() }
    if (agentForm.agent_api_key.trim()) data.agent_api_key = agentForm.agent_api_key.trim()
    await request('/api/agent/settings', { method: 'PUT', data })
    agentForm.agent_api_key = ''; agentSaved.value = '助手配置已保存；请到连续对话页检查模型状态和工具调用能力。'; await loadHealth()
  } catch (error) { agentError.value = message(error) } finally { agentSaving.value = false }
}
function readyLabel(value) { return value === true ? '已就绪' : value === false ? '未就绪' : '未知' }
function message(error) {
  if (error?.status === 401 || error?.statusCode === 401) emit('unauthorized')
  return error?.message || '请求失败，请重试'
}
async function loadHealth() {
  if (healthLoading.value) return
  healthLoading.value = true; healthError.value = ''
  try { health.value = await request('/api/health') }
  catch (error) { healthError.value = message(error) }
  finally { healthLoading.value = false }
}
async function loadSettings() {
  if (!props.isAdmin || settingsLoading.value || saving.value) return
  settingsLoading.value = true; settingsError.value = ''
  try {
    const result = await request('/api/settings')
    for (const field of formFields) form[field.key] = typeof result[field.key] === 'string' ? result[field.key] : ''
    configured.llm = result.llm_key_configured === true
    configured.embedding = result.embedding_key_configured === true
    settingsLoaded.value = true
  } catch (error) { settingsError.value = message(error) }
  finally { settingsLoading.value = false }
}
function validAddress(value) {
  // Match the backend contract exactly: local HTTP requires an explicit port.
  return !value || value.startsWith('http://127.0.0.1:') || value.startsWith('http://localhost:') || value.startsWith('https://')
}
function confirm(content) {
  return new Promise(resolve => uni.showModal({ title: '确认保存服务配置', content, success: result => resolve(result.confirm), fail: () => resolve(false) }))
}
async function save() {
  if (!props.isAdmin || saving.value || settingsLoading.value || !settingsLoaded.value) return
  saveError.value = ''; saved.value = ''
  const data = {}
  for (const field of formFields) data[field.key] = form[field.key].trim()
  for (const field of ['llm_api_key', 'embedding_api_key']) if (form[field].trim()) data[field] = form[field].trim()
  if (!validAddress(data.llm_base_url) || !validAddress(data.embedding_base_url)) {
    saveError.value = '远端地址必须使用HTTPS；本地HTTP仅允许 http://127.0.0.1:端口 或 http://localhost:端口，可附带 /v1 路径。'; return
  }
  if (Object.values(data).some(value => value.length > 2000)) { saveError.value = '每项配置最多2000字。'; return }
  if (Boolean(data.embedding_base_url) !== Boolean(data.embedding_model)) {
    saveError.value = '向量服务地址和模型名称需同时填写；同时清空可回退到已准备的本地模型。'; return
  }
  saving.value = true
  try {
    if (!await confirm('将修改所有用户使用的模型服务配置。向量配置变化后需重建索引；密钥留空将保留原值。是否继续？')) return
    if (!alive) return
    await request('/api/settings', { method: 'PUT', data })
    if (data.llm_api_key) configured.llm = true
    if (data.embedding_api_key) configured.embedding = true
    form.llm_api_key = ''; form.embedding_api_key = ''
    for (const field of formFields) form[field.key] = data[field.key]
    saved.value = '配置已保存，密钥输入已清空。配置成功不代表远程调用已验证；向量配置变化后请重建知识索引。'
    await loadHealth(); emit('refresh')
  } catch (error) { saveError.value = message(error) }
  finally { saving.value = false }
}
onMounted(() => { loadHealth(); if (props.isAdmin) loadSettings() })
</script>

<template>
  <view class="panel settings-panel">
    <template v-if="view === 'agent' && isAdmin">
      <view class="subview-bar"><button class="text-button back-button" :disabled="agentSaving" @click="view = 'home'"><AppIcon name="arrow-left" :size="18" /><text>返回设置</text></button><text class="eyebrow">管理员配置</text></view>
      <view class="card stack model-form"><text class="section-title">种植对话助手</text><text class="muted small">启用后仍需实际检查模型状态与工具调用能力。</text><text v-if="agentLoading" class="muted small">正在读取助手配置…</text><text v-if="agentError" class="error">{{ agentError }}</text><template v-if="agentLoaded"><view class="row"><text>启用智能助手</text><button :class="agentForm.agent_enabled?'primary':'secondary'" @click="agentForm.agent_enabled=!agentForm.agent_enabled">{{ agentForm.agent_enabled?'已启用':'未启用' }}</button></view><view class="field"><text class="field-label">供应商</text><picker :range="['Ollama 本地服务','OpenAI 兼容服务']" :value="agentForm.agent_provider==='openai_compatible'?1:0" @change="agentForm.agent_provider=Number($event.detail.value)?'openai_compatible':'ollama'"><view class="input">{{ agentForm.agent_provider==='openai_compatible'?'OpenAI 兼容服务':'Ollama 本地服务' }}</view></picker></view><view class="field"><text class="field-label">服务地址</text><input v-model="agentForm.agent_base_url" class="input" /></view><view class="field"><text class="field-label">模型名称</text><input v-model="agentForm.agent_model" class="input" /></view><view class="field"><text class="field-label">API Key（留空保留）</text><input v-model="agentForm.agent_api_key" class="input" :password="true" /><text class="muted small">{{ agentKeyConfigured?'已有密钥已配置，不回显':'尚未配置密钥' }}</text></view><text v-if="agentSaved" class="success">{{ agentSaved }}</text><button class="primary" :loading="agentSaving" @click="saveAgentSettings">保存助手配置</button></template></view>
    </template>
    <template v-else-if="view === 'models' && isAdmin">
      <view class="subview-bar"><button class="text-button back-button" :disabled="saving" @click="view = 'home'"><AppIcon name="arrow-left" :size="18" /><text>返回设置</text></button><text class="eyebrow">管理员配置</text></view>
      <view class="card stack model-form">
        <view class="form-heading"><view class="icon-tile"><AppIcon name="server" :size="22" /></view><view class="heading-copy"><text class="section-title">模型服务</text><text class="muted small">仅管理员可编辑，配置对所有用户生效</text></view></view>
        <text v-if="settingsLoading" class="muted small">正在读取可编辑配置…</text>
        <view v-if="settingsError" class="error stack"><text>{{ settingsError }}</text><button class="text-button" :disabled="settingsLoading || saving" @click="loadSettings">重试读取配置</button></view>
        <template v-if="settingsLoaded">
          <view class="form-section stack"><text class="eyebrow">生成服务</text><view v-for="field in formFields.slice(0, 2)" :key="field.key" class="field"><text class="field-label">{{ field.label }}</text><input v-model="form[field.key]" class="input" type="text" :maxlength="2000" :disabled="saving" :placeholder="field.placeholder" /></view></view>
          <view class="form-section stack"><text class="eyebrow">向量检索</text><view v-for="field in formFields.slice(2)" :key="field.key" class="field"><text class="field-label">{{ field.label }}</text><input v-model="form[field.key]" class="input" type="text" :maxlength="2000" :disabled="saving" :placeholder="field.placeholder" /></view><text class="muted small">地址与模型需同时填写；同时留空可使用已准备的本地模型。</text></view>
          <view class="advanced-section stack">
            <button class="disclosure" :aria-expanded="advancedOpen" @click="advancedOpen = !advancedOpen"><view class="row-copy"><text class="row-title">高级 · 服务密钥</text><text class="muted small">{{ form.llm_api_key.trim() || form.embedding_api_key.trim() ? '有待保存的新密钥' : '留空保留原值，已有密钥不回显' }}</text></view><text class="disclosure-state">{{ advancedOpen ? '收起' : '编辑' }}</text></button>
            <template v-if="advancedOpen"><view class="field"><text class="field-label">生成服务 API Key</text><input v-model="form.llm_api_key" class="input" type="text" :password="true" :maxlength="2000" :disabled="saving" placeholder="留空保留，仅填写新密钥" /><text class="muted small">{{ configured.llm ? '已有密钥已配置，不回显' : '尚未配置密钥' }}</text></view><view class="field"><text class="field-label">向量服务 API Key</text><input v-model="form.embedding_api_key" class="input" type="text" :password="true" :maxlength="2000" :disabled="saving" placeholder="留空保留，仅填写新密钥" /><text class="muted small">{{ configured.embedding ? '已有密钥已配置，不回显' : '尚未配置密钥' }}</text></view><text class="muted small">留空不提交密钥字段；成功保存后清空输入，失败时保留，离开此模块时清除。</text></template>
          </view>
          <text class="muted small">远程地址使用 HTTPS；本地 HTTP 仅允许 127.0.0.1 或 localhost，且必须填写端口。本地指后端电脑，不是手机。</text>
          <button class="text-button inline-help" :aria-expanded="formHelpOpen" @click="formHelpOpen = !formHelpOpen">{{ formHelpOpen ? '收起地址示例' : '查看地址示例' }}</button>
          <text v-if="formHelpOpen" class="muted small">本地可填写 http://127.0.0.1:端口 或 http://localhost:端口，可附 /v1。这里的模型地址与手机连接服务器的地址不同。</text>
          <text v-if="saveError" class="error">{{ saveError }}</text><text v-if="saved" class="success">{{ saved }}</text>
          <button class="primary" :loading="saving" :disabled="saving || settingsLoading" @click="save">{{ saving ? '正在保存' : '保存模型服务配置' }}</button>
        </template>
      </view>
    </template>
    <template v-else>
      <view class="card health-card stack">
        <view class="section-head"><view class="heading-copy"><text class="section-title">服务状态</text></view><button class="text-button refresh-button" :loading="healthLoading" :disabled="healthLoading || saving" @click="loadHealth"><AppIcon v-if="!healthLoading" name="refresh" :size="16" /><text>刷新状态</text></button></view>
        <text v-if="healthLoading" class="muted small">正在检查服务…</text>
        <view v-if="healthError" class="error stack"><text>{{ healthError }}{{ health ? '；下方为上次成功读取的状态。' : '' }}</text><button class="text-button" :disabled="healthLoading" @click="loadHealth">重试就绪检查</button></view>
        <view v-if="summary.length" class="summary-grid"><view v-for="item in summary" :key="item.label" class="summary-item"><text class="muted small">{{ item.label }}</text><view class="summary-value"><view class="status-dot" :class="{ ready: item.ready }" /><text>{{ item.value }}</text></view></view></view>
        <text v-else-if="!healthLoading && !healthError" class="muted small">暂无就绪状态。</text>
        <button v-if="health" class="disclosure status-disclosure" :aria-expanded="detailsOpen" @click="detailsOpen = !detailsOpen"><text class="small">{{ detailsOpen ? '收起详细状态' : '查看详细状态' }}</text><AppIcon name="chevron" :size="16" /></button>
        <view v-if="detailsOpen && health" class="status-details"><view v-for="item in detailReadiness" :key="item.label" class="status-field"><text class="eyebrow">{{ item.label }}</text><text>{{ item.value }}</text></view><text class="muted small">仅显示能力摘要，不展示目录与完整配置。已配置不代表实际调用成功。</text></view>
      </view>
      <view class="settings-group stack"><text class="eyebrow group-title">连接与服务</text><view class="card settings-list"><button class="settings-row" @click="emit('connection')"><view class="row-icon"><AppIcon name="server" :size="21" /></view><view class="row-copy"><text class="row-title">移动端服务器连接</text><text class="muted small">设置手机连接的业务服务器</text></view><AppIcon name="chevron" :size="18" /></button><button v-if="isAdmin" class="settings-row" @click="openAgentSettings"><view class="row-icon"><AppIcon name="cpu" :size="21" /></view><view class="row-copy"><text class="row-title">种植对话助手配置</text><text class="muted small">启用开关、供应商、地址、模型与密钥</text></view><AppIcon name="chevron" :size="18" /></button><button v-if="isAdmin" class="settings-row" @click="openSettings"><view class="row-icon"><AppIcon name="settings" :size="21" /></view><view class="row-copy"><text class="row-title">模型服务配置</text><text class="muted small">{{ settingsError ? '配置读取失败，点入重试' : settingsLoading ? '正在读取配置' : '生成模型、向量服务与密钥' }}</text></view><AppIcon name="chevron" :size="18" /></button><view v-else class="operator-note"><text class="muted small">模型服务由管理员配置；未就绪请联系管理员。</text></view></view></view>
      <view class="card settings-list help-list">
        <button class="settings-row" :aria-expanded="helpOpen" @click="helpOpen = !helpOpen"><view class="row-icon"><AppIcon name="book" :size="18" /></view><text class="row-copy row-title">使用说明</text><text class="disclosure-state">{{ helpOpen ? '收起' : '展开' }}</text></button>
        <view v-if="helpOpen" class="expanded-copy stack"><text>手机服务器连接用于登录和读取业务数据，与模型服务地址不同；修改连接请进入连接设置。</text><text>App 真机需使用可达的服务器地址；手机上的 localhost 不是后端电脑。H5 跨域需由部署或代理处理。</text><text>模型“已配置”不等于调用成功。向量服务未就绪时，问答可能仅使用关键词证据；实际模式以回答为准。</text>
          <button class="disclosure" :aria-expanded="disclaimerOpen" @click="disclaimerOpen = !disclaimerOpen"><text class="small">数据与能力边界</text><text class="disclosure-state">{{ disclaimerOpen ? '收起' : '查看' }}</text></button>
          <template v-if="disclaimerOpen"><text>模拟、回放、实采和人工数据按原始来源展示，不以模拟结果代替真实种植或设备验收。</text><text>知识回答与报告解释需核验引用，不将文字建议直接作为设备控制指令；统计无样本不等于零值。</text><text>服务状态以实时检查为准。模型精度与硬件实机能力需独立验证，软件入口可用不等于已验收。</text></template>
        </view>
      </view>
    </template>
  </view>
</template>

<style scoped>
.settings-panel { display: flex; flex-direction: column; gap: 14px; color: #132d25; background: #f5f7fa; }
.settings-panel, .settings-panel view, .settings-panel button, .settings-panel input { min-width: 0; max-width: 100%; box-sizing: border-box; }
.settings-panel text { overflow-wrap: anywhere; word-break: break-word; }
.settings-panel .card { background: #fff; border: 1px solid #e4e9e7; border-radius: 16px; padding: 18px; box-shadow: none; }
.settings-panel .stack { display: flex; flex-direction: column; gap: 12px; }
.settings-panel .section-title { color: #132d25; font-size: 16px; font-weight: 650; line-height: 1.5; }
.settings-panel .muted, .settings-panel .eyebrow { color: #6c7974; }
.settings-panel .small, .settings-panel .eyebrow { font-size: 12px; line-height: 1.6; }
.settings-panel button { min-height: 40px; margin: 0; padding: 10px 14px; font-size: 13px; line-height: 1.5; border-radius: 12px; white-space: normal; }
.settings-panel button::after { border: none; }
.settings-panel .primary { background: #132d25; color: #fff; border: 1px solid #132d25; }
.settings-panel .text-button { color: #325f49; background: transparent; padding: 8px; }
.settings-panel button[disabled] { opacity: .48; }
.section-head, .subview-bar, .form-heading { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
.heading-copy { flex: 1; display: flex; flex-direction: column; gap: 3px; }
.refresh-button, .back-button { display: flex; align-items: center; justify-content: center; gap: 6px; }
.refresh-button { flex-shrink: 0; }
.summary-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 18px 14px; padding: 8px 0 4px; }
.summary-item { display: flex; flex-direction: column; gap: 7px; }
.summary-value { display: flex; align-items: flex-start; gap: 7px; font-size: 13px; font-weight: 600; line-height: 1.6; }
.status-dot { width: 6px; height: 6px; border-radius: 50%; background: #9aa7a1; margin-top: 7px; flex-shrink: 0; }
.status-dot.ready { background: #325f49; }
.settings-panel .disclosure { display: flex; align-items: center; justify-content: space-between; gap: 12px; width: 100%; color: #496e55; background: transparent; text-align: left; border-radius: 0; padding: 0; }
.settings-panel .status-disclosure { border-top: 1px solid #e8ede9; padding-top: 10px; margin-top: 4px; }
.status-details { display: flex; flex-direction: column; gap: 14px; border-top: 1px solid #edf0ee; padding-top: 14px; }
.status-field { display: flex; flex-direction: column; gap: 5px; font-size: 13px; line-height: 1.7; }
.group-title { padding-left: 4px; }
.settings-panel .settings-list { padding: 0 16px; overflow: hidden; }
.settings-panel .settings-row { width: 100%; display: flex; align-items: center; gap: 12px; padding: 14px 0; color: #132d25; background: transparent; text-align: left; border-radius: 0; border-bottom: 1px solid #edf0ee; }
.settings-panel .settings-row:last-child { border-bottom: 0; }
.row-icon { flex-shrink: 0; color: #61806a; }
.row-copy { flex: 1; display: flex; flex-direction: column; gap: 4px; }
.row-title { font-size: 14px; font-weight: 600; }
.disclosure-state { font-size: 12px; color: #56725c; flex-shrink: 0; }
.operator-note { padding: 12px 0; }
.expanded-copy { padding: 4px 0 18px; font-size: 12px; line-height: 1.9; color: #64756a; border-bottom: 1px solid #edf0ee; }
.expanded-copy:last-child { border-bottom: none; }
.icon-tile { display: flex; align-items: center; justify-content: center; flex-shrink: 0; width: 44px; height: 44px; border-radius: 14px; color: #132d25; background: #edf6e8; }
.form-heading { justify-content: flex-start; margin-bottom: 4px; }
.settings-panel .model-form { gap: 20px; }
.settings-panel .field { display: flex; flex-direction: column; gap: 8px; }
.settings-panel .field-label { color: #3c5647; font-size: 13px; font-weight: 600; }
.settings-panel .input { display: block; width: 100%; height: 46px; padding: 0 12px; border: 1px solid #e0e7e2; border-radius: 12px; background: #f6f8f7; font-size: 13px; }
.form-section + .form-section { padding-top: 18px; border-top: 1px solid #e8ede9; }
.advanced-section { padding: 14px 0; border-block: 1px solid #e8ede9; }
.settings-panel .inline-help { align-self: flex-start; padding-left: 0; margin-block: -8px; }
.settings-panel .error, .settings-panel .success { padding: 12px; font-size: 12px; line-height: 1.8; border-radius: 12px; }
.settings-panel .error { background: #fff1ed; color: #9b3f35; }
.settings-panel .success { background: #eef6e8; color: #325f49; }
@media (max-width: 360px) { .settings-panel .card { padding: 16px; } .settings-panel .settings-list { padding: 0 14px; } .settings-panel .settings-row { gap: 10px; } .settings-panel .section-title { font-size: 16px; } .summary-grid { column-gap: 10px; } .settings-panel .refresh-button { font-size: 12px; padding-inline: 4px; } }
</style>
