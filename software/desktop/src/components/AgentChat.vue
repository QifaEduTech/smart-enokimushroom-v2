<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Plus, Search, Refresh, Setting, Fold, Expand, Position } from '@element-plus/icons-vue'
import { time } from '../api.mjs'
import AgentChatTurn from './AgentChatTurn.vue'

const props = defineProps({ api: Function, batchId: Number, batchName: String, isAdmin: Boolean, canWrite: Boolean })
const emit = defineEmits(['open-analysis'])
const handedOff = ref([]), chosenAnalysis = ref(null)
const sessions = ref([]), selected = ref(null), conversation = ref(null), status = ref(null)
const query = ref(''), sidebarOpen = ref(false), history = ref(null), editor = ref(null)
const initializing = ref(true), reading = ref(false), checking = ref(false), writing = ref(false), sending = ref(false)
const error = ref(''), detailError = ref(''), listError = ref(''), composing = ref(false)
const liveFollow = ref(false)
const settingsOpen = ref(false), saving = ref(false), settingsError = ref(''), config = reactive({})
// Keep unsent text and transport retries local to their session, including the initial empty workspace.
const drafts = reactive(new Map()), requests = new Map(), pending = ref(null)
const draft = computed({ get: () => drafts.get(selected.value) || '', set: v => drafts.set(selected.value, v) })
const session = computed(() => conversation.value?.session || sessions.value.find(s => s.id === selected.value))
const turns = computed(() => conversation.value?.turns || [])
const running = computed(() => turns.value.some(t => t.status === 'running'))
const busy = computed(() => writing.value || sending.value || initializing.value)
const editable = computed(() => !busy.value && !reading.value && !running.value && !session.value?.archived && (!selected.value || !!conversation.value))
const canSend = computed(() => editable.value && !checking.value && status.value?.ready === true && !!draft.value.trim())
const filtered = computed(() => sessions.value.filter(s => s.title.toLocaleLowerCase().includes(query.value.trim().toLocaleLowerCase())))
const scope = computed(() => props.batchId ? props.batchName || `批次 #${props.batchId}` : '知识问答')
const suggestions = computed(() => props.batchId ? ['最近 24 小时的 CO₂ 范围是多少？', '当前批次最近有哪些告警？', '最新一次环境采样是否有效？'] : ['知识库里有哪些关于环境监测的资料？', '检索与金针菇栽培有关的资料，并列出来源。'])
const pendingVisible = computed(() => pending.value && !turns.value.some(t => t.request_id === pending.value.id))
let alive = true, listVersion = 0, readVersion = 0, statusVersion = 0, pollTimer, liveTimer, liveVersion = 0
async function handoffTurn(turnId) {
  try {
    const row = await props.api(`/batches/${props.batchId}/handoffs/turns/${turnId}`, {method:'POST'})
    if (alive) ElMessage.success(`已保存交接 #${row.id}，可在数据统计 → 批次分析选择`)
  } catch(error) {
    if (alive && error.name !== 'AbortError') ElMessage.error(error.message)
  }
}
const messageOf = e => e?.name === 'AbortError' ? '' : e?.message || '请求失败，请重试'
function bottom() { if (history.value) history.value.scrollTop = history.value.scrollHeight }
function nearBottom() { const el = history.value; return !el || el.scrollHeight - el.scrollTop - el.clientHeight < 48 }
async function list() {
  const rev = ++listVersion
  try {
    const result = await props.api(`/agent/sessions${props.batchId ? `?batch_id=${props.batchId}` : ''}`)
    if (alive && rev === listVersion) { sessions.value = result; listError.value = '' }
  } catch (e) { if (alive && rev === listVersion) listError.value = messageOf(e) }
}
async function liveTick(version) {
  await list()
  if (!alive || !liveFollow.value || version !== liveVersion) return
  const latest = sessions.value.find(s => !s.archived)
  if (latest && latest.id !== selected.value && !busy.value && !draft.value.trim()) await select(latest.id)
  else if (selected.value && !busy.value) await read(selected.value)
  if (alive && liveFollow.value && version === liveVersion) liveTimer = setTimeout(() => liveTick(version), 3000)
}
function toggleLive() {
  liveFollow.value = !liveFollow.value
  ++liveVersion
  clearTimeout(liveTimer)
  if (liveFollow.value) liveTick(liveVersion)
}
async function check() {
  const rev = ++statusVersion
  checking.value = true
  try {
    const result = await props.api('/agent/status')
    if (alive && rev === statusVersion) status.value = result
  } catch (e) {
    if (alive && rev === statusVersion) status.value = { ready: false, reason: messageOf(e) || '未取得模型状态' }
  } finally { if (alive && rev === statusVersion) checking.value = false }
}
async function read(id, follow = false) {
  if (!id || id !== selected.value) return
  const rev = ++readVersion
  clearTimeout(pollTimer)
  reading.value = !conversation.value
  try {
    const result = await props.api(`/agent/sessions/${id}`)
    if (!alive || rev !== readVersion) return
    const pin = follow || nearBottom()
    conversation.value = result
    detailError.value = ''
    // Read paths (including polling and parent refresh) never consume drafts or retry IDs.
    await nextTick()
    if (alive && rev === readVersion && pin) bottom()
  } catch (e) { if (alive && rev === readVersion) detailError.value = messageOf(e) }
  finally {
    if (alive && rev === readVersion) {
      reading.value = false
      if (running.value) pollTimer = setTimeout(() => read(id), 3000)
    }
  }
}
function select(id) {
  sidebarOpen.value = false
  if (id !== selected.value) conversation.value = null
  selected.value = id; detailError.value = ''; error.value = ''
  return read(id, true)
}
async function refresh() { await Promise.all([list(), check(), read(selected.value)]) }
defineExpose({ refresh })
async function refreshAnalyses() {
  if (!props.batchId) return
  try {
    const rows = await props.api(`/batches/${props.batchId}/analysis/runs`)
    if (alive) handedOff.value = rows.filter(row => row.assistant_handoff)
  } catch (e) { if (alive) error.value = messageOf(e) }
}
async function create(analysisId = null) {
  const body = { batch_id: props.batchId ?? null }
  if (analysisId) body.analysis_id = analysisId
  const result = await props.api('/agent/sessions', { method: 'POST', body })
  if (!alive) return
  ++readVersion; clearTimeout(pollTimer); reading.value = false
  selected.value = result.id; conversation.value = { session: result, turns: [] }
  sessions.value = [result, ...sessions.value.filter(s => s.id !== result.id)].slice(0, 100)
  ++listVersion; query.value = ''; sidebarOpen.value = false; error.value = ''; detailError.value = ''
  return result.id
}
async function newChat(analysisId = null) {
  if (busy.value) return
  writing.value = true
  try {
    await create(analysisId)
    if (alive && analysisId) draft.value = '这段时间哪项环境指标需要关注？请给出依据和对应时间窗。'
  } catch (e) { if (alive) error.value = messageOf(e) }
  finally { if (alive) { writing.value = false; await nextTick(); editor.value?.focus() } }
}
function fill(text, retry = false) {
  if (!editable.value) return
  if (retry) requests.delete(selected.value)
  draft.value = text; editor.value?.focus()
}
async function send() {
  if (!canSend.value || composing.value) return
  const message = draft.value.trim()
  let id = selected.value
  sending.value = true; error.value = ''
  try {
    if (!id) {
      id = await create()
      if (!alive) return
      drafts.delete(null); draft.value = message
    }
    let attempt = requests.get(id)
    if (attempt?.message !== message) {
      attempt = { message, id: globalThis.crypto?.randomUUID?.() || `${Date.now()}-${Math.random().toString(36).slice(2)}` }
      requests.set(id, attempt)
    }
    pending.value = attempt
    await nextTick(); if (!alive) return
    bottom()
    const turn = await props.api(`/agent/sessions/${id}/messages`, { method: 'POST', body: { message, request_id: attempt.id } })
    if (!alive || selected.value !== id) return
    requests.delete(id); draft.value = ''; pending.value = null
    // Render the actual POST result even if the follow-up history GET fails.
    conversation.value.turns = [...turns.value.filter(t => t.id !== turn.id), turn]
    await Promise.all([read(id, true), list()])
  } catch (e) {
    if (alive) { error.value = messageOf(e); if (id) await Promise.all([read(id), list()]) }
  } finally { if (alive) { sending.value = false; pending.value = null } }
}
function keydown(e) {
  if (e.key !== 'Enter' || !e.ctrlKey || e.isComposing || composing.value || e.keyCode === 229) return
  e.preventDefault(); if (!e.repeat) send()
}
async function archive() {
  const id = selected.value
  if (!id || !editable.value) return
  writing.value = true
  try {
    await ElMessageBox.confirm('归档后仍可查阅记录，但不能继续发送消息。', '归档当前会话？', { confirmButtonText: '归档', cancelButtonText: '取消' })
    if (!alive || selected.value !== id || running.value) return
    const result = await props.api(`/agent/sessions/${id}/archive`, { method: 'POST' })
    if (!alive) return
    conversation.value.session = result
    await Promise.all([read(id), list()])
  } catch (e) { if (alive && e instanceof Error) error.value = messageOf(e) }
  finally { if (alive) writing.value = false }
}
async function openSettings() {
  if (!props.isAdmin) return
  try {
    const result = await props.api('/agent/settings')
    if (!alive || !props.isAdmin) return
    Object.assign(config, result, { agent_api_key: '' }); settingsError.value = ''; settingsOpen.value = true
  } catch (e) { if (alive) error.value = messageOf(e) }
}
async function saveSettings() {
  if (!props.isAdmin || !settingsOpen.value || saving.value) return
  saving.value = true; settingsError.value = ''
  try {
    const keys = ['agent_enabled','agent_provider','agent_base_url','agent_model','agent_api_key']
    await props.api('/agent/settings', { method: 'PUT', body: Object.fromEntries(keys.map(k => [k, config[k]])) })
    if (!alive) return
    settingsOpen.value = false; ElMessage.success('助手配置已保存'); await check()
  } catch (e) { if (alive) settingsError.value = messageOf(e) }
  finally { if (alive) saving.value = false }
}
onMounted(async () => {
  check(); refreshAnalyses(); await list()
  if (!alive) return
  initializing.value = false
  const first = sessions.value.find(s => !s.archived) || sessions.value[0]
  if (first) await select(first.id)
})
onBeforeUnmount(() => { alive = false; ++liveVersion; clearTimeout(pollTimer); clearTimeout(liveTimer) })
</script>

<template>
  <section class="chatdesk" aria-label="种植对话助手" @keydown.esc="sidebarOpen = false">
    <aside class="shelf" :class="{ opened: sidebarOpen }" aria-label="会话列表">
      <div class="shelf-head"><h2>我的会话</h2><button class="mobile-toggle icon-btn" aria-label="收起会话列表" @click="sidebarOpen = false"><el-icon><Fold /></el-icon></button></div>
      <button class="new-chat" :disabled="busy" @click="newChat()"><el-icon><Plus /></el-icon>新对话</button>
      <el-input v-model="query" clearable placeholder="搜索会话标题" aria-label="搜索会话标题" :prefix-icon="Search" />
      <div class="list-label">历史会话 <span>{{ sessions.length }}</span></div>
      <div class="session-list">
        <div v-if="listError" role="alert">{{ listError }} <button class="link" @click="list">重试</button></div>
        <button v-for="s in filtered" :key="s.id" class="session-row" :class="{active:s.id === selected}" :aria-current="s.id === selected ? 'true' : undefined" :disabled="busy" :title="s.title" @click="select(s.id)"><strong>{{ s.title }}</strong><small>{{ time(s.updated_at) }} <i v-if="s.archived">已归档</i></small></button>
        <p v-if="!filtered.length && !listError" class="list-empty">{{ initializing ? '正在读取…' : query ? '没有匹配的会话' : '暂无历史会话' }}</p>
      </div>
    </aside>
    <button v-if="sidebarOpen" class="scrim" tabindex="-1" aria-label="关闭会话列表" @click="sidebarOpen = false" />
    <div class="room">
      <header class="room-head">
        <button class="mobile-toggle icon-btn" :aria-expanded="sidebarOpen" aria-label="展开会话列表" @click="sidebarOpen = true"><el-icon><Expand /></el-icon></button>
        <div class="heading"><div class="scope" :title="scope">种植助手 <span>/</span> {{ scope }}</div><h2 :title="session?.title">{{ session?.title || '新对话' }}</h2></div>
        <div class="model-actions"><button class="live-follow" :aria-pressed="liveFollow" @click="toggleLive">{{ liveFollow ? '停止现场跟随' : '现场展示跟随' }}</button><span class="model" :class="{ready:status?.ready}" :title="status?.reason"><i />{{ checking ? '检查中' : status?.ready ? '服务可访问' : '未就绪' }}<b v-if="status?.agent_model">{{ status.agent_model }}</b></span><button class="icon-btn" title="检查模型" aria-label="检查模型" :disabled="checking" @click="check"><el-icon><Refresh /></el-icon></button><button v-if="isAdmin" class="icon-btn" title="模型配置" aria-label="模型配置" @click="openSettings"><el-icon><Setting /></el-icon></button></div>
      </header>
      <div class="notices">
        <div v-if="batchId" class="analysis-handoffs">
          <el-select v-model="chosenAnalysis" aria-label="待解读的批次分析" placeholder="选择待解读的批次分析" clearable>
            <el-option v-for="entry in handedOff" :key="entry.id" :value="entry.id" :label="`分析 #${entry.id}`" />
          </el-select>
          <el-button :disabled="busy" @click="refreshAnalyses">刷新分析交接</el-button>
          <el-button :disabled="busy || !chosenAnalysis" @click="newChat(chosenAnalysis)">解读分析</el-button>
          <el-button v-if="session?.analysis_id" link @click="emit('open-analysis', {id: session.analysis_id, batchId})">查看分析 #{{ session.analysis_id }}</el-button>
        </div>
        <div v-if="status && !status.ready" class="notice" role="status">{{ status.reason }}</div>
        <div v-if="error || detailError" class="notice failure" role="alert">{{ [error, detailError].filter(Boolean).join('；') }} <button v-if="detailError" class="link" @click="read(selected)">重新读取</button></div>
      </div>
      <div ref="history" class="stream" tabindex="0" aria-label="对话记录">
        <div v-if="!turns.length && !pendingVisible" class="empty">
          <p v-if="reading || initializing">正在读取会话…</p>
          <template v-else-if="!detailError"><h3>{{ session?.archived ? '此会话没有消息' : '常用问题' }}</h3>
            <template v-if="!session?.archived"><p>选择问题填入草稿，或直接输入。</p><div class="suggestions"><button v-for="s in suggestions" :key="s" :disabled="!editable" @click="fill(s)">{{ s }}</button></div></template>
          </template>
        </div>
        <div v-else class="thread"><AgentChatTurn v-for="turn in turns" :key="turn.id" :turn="turn" :can-retry="editable" :can-handoff="!!batchId && canWrite" @handoff="handoffTurn" @retry="fill($event, true)" @open-analysis="emit('open-analysis', $event)" />
          <div v-if="pendingVisible" class="pending" role="status"><small>我 · 等待模型响应</small><p>{{ pending.message }}</p></div>
        </div>
      </div>
      <footer class="compose"><div class="composer-wrap">
        <div v-if="session?.archived" class="archived">此会话已归档，只能查阅记录。<button class="link" :disabled="busy" @click="newChat()">新对话</button></div>
        <template v-else><div class="input-box"><textarea ref="editor" v-model="draft" rows="2" maxlength="2000" :disabled="!editable" placeholder="输入你的问题…" aria-label="助手消息" @compositionstart="composing = true" @compositionend="composing = false" @blur="composing = false" @keydown="keydown" />
          <div class="input-bar"><span>{{ draft.length }} / 2000 <kbd>Ctrl + Enter</kbd></span><button class="send" :disabled="!canSend" @click="send"><el-icon><Position /></el-icon>{{ sending || running ? '处理中' : '发送' }}</button></div></div>
          <div class="footnote"><span>{{ sending || running ? '单次请求最长等待 150 秒' : '仅查询与分析，回答请结合证据复核' }}</span><button v-if="selected" class="link" :disabled="!editable" @click="archive">归档会话</button></div>
        </template>
      </div></footer>
    </div>
    <el-dialog v-if="isAdmin" v-model="settingsOpen" title="模型服务配置" width="min(540px, 94vw)" :close-on-click-modal="false" @closed="config.agent_api_key = ''">
      <el-form label-position="top" :disabled="saving" @submit.prevent="saveSettings"><el-form-item label="启用智能助手"><el-switch v-model="config.agent_enabled" /></el-form-item><el-form-item label="模型服务"><el-select v-model="config.agent_provider"><el-option value="ollama" label="Ollama 本地模型服务" /><el-option value="openai_compatible" label="OpenAI 兼容服务" /></el-select></el-form-item><el-form-item label="服务地址"><el-input v-model="config.agent_base_url" /></el-form-item><el-form-item label="模型名称"><el-input v-model="config.agent_model" /></el-form-item><el-form-item v-if="config.agent_provider === 'openai_compatible'" label="密钥（留空保留）"><el-input v-model="config.agent_api_key" type="password" show-password /></el-form-item>
        <p>Ollama 填写服务根地址，不含 /v1。保存配置不会部署模型。</p><p v-if="settingsError" role="alert" class="notice failure">{{ settingsError }}</p><el-button type="primary" native-type="submit" :loading="saving">保存配置</el-button>
      </el-form>
    </el-dialog>
  </section>
</template>

<style scoped>
.live-follow {border:1px solid #bfd2c4;border-radius:8px;background:#fff;color:#204f40;padding:6px 9px;white-space:nowrap}.live-follow[aria-pressed="true"] {background:#204f40;color:#fff}
.analysis-handoffs {display:flex;flex-wrap:wrap;align-items:center;gap:8px;padding:6px 12px}
.analysis-handoffs .el-select {width:min(230px,100%)}
.analysis-handoffs .el-button {margin-left:0}
.chatdesk {--line:#dce5dc;--ink:#253b30;--muted:#607368;position:relative;display:grid;grid-template-columns:clamp(195px,18vw,255px) minmax(0,1fr);height:calc(100vh - 116px);height:calc(100dvh - 116px);min-height:330px;overflow:hidden;border:1px solid var(--line);border-radius:16px;background:#fff;color:var(--ink);text-align:left}
.chatdesk button,.chatdesk textarea {font:inherit}.chatdesk button:not(:disabled) {cursor:pointer}.chatdesk button:focus-visible,.stream:focus-visible {outline:2px solid #3a8668;outline-offset:-2px}.chatdesk button:disabled {cursor:not-allowed;opacity:.55}
.shelf {display:flex;flex-direction:column;min-height:0;gap:13px;padding:20px 14px;background:#f6f8f6;border-right:1px solid var(--line)}
.shelf-head,.input-bar,.footnote,.archived,.list-label {display:flex;align-items:center;justify-content:space-between;gap:8px}.shelf-head h2 {font-size:16px;margin:0}
.new-chat,.send {display:inline-flex;align-items:center;justify-content:center;gap:8px;border:0;border-radius:10px;background:#204f40;color:#fff}.new-chat {min-height:38px}.new-chat:hover:not(:disabled),.send:hover:not(:disabled) {background:#326b54}
.shelf :deep(.el-input__wrapper) {border-radius:9px}.list-label {font-size:12px;color:var(--muted);padding:5px 5px 0}.list-label span {font-variant-numeric:tabular-nums}
.session-list {min-height:0;overflow:auto;scrollbar-width:thin}.session-row {width:100%;min-width:0;display:block;text-align:left;border:1px solid transparent;background:transparent;color:var(--ink);border-radius:10px;padding:11px 10px;margin-bottom:3px}.session-row:hover:not(:disabled) {background:#eaf0e7}.session-row.active {background:#e0eee2;border-color:#c2d9c7}.session-row strong,.heading h2,.scope,.model b {display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.session-row strong {font-size:13px;font-weight:600}.session-row small {display:flex;align-items:center;justify-content:space-between;gap:3px;margin-top:5px;font-size:10px;color:var(--muted)}.session-row i {font-style:normal}.list-empty {text-align:center;color:var(--muted);font-size:13px}
.room {display:flex;flex-direction:column;min-height:0;min-width:0}.room-head {display:flex;align-items:center;gap:12px;padding:18px clamp(14px,2vw,30px);border-bottom:1px solid var(--line);background:#fff}.heading {flex:1;min-width:0}.scope {font-size:11px;color:var(--muted)}.scope span {margin:0 4px;color:#96a79b}.heading h2 {font-size:19px;line-height:1.4;margin:4px 0 0}.model-actions {display:flex;align-items:center;gap:5px}.model {display:flex;align-items:center;gap:5px;padding:5px 8px;border-radius:7px;background:#f4f1e9;font-size:11px;color:#755e34}.model i {width:6px;height:6px;border-radius:50%;background:currentColor}.model.ready {background:#edf5ed;color:#346a4d}.model b {font-weight:500;max-width:12ch}.icon-btn {display:inline-grid;place-items:center;width:32px;height:32px;border:1px solid var(--line);background:#fff;border-radius:9px;color:var(--ink)}.icon-btn:hover {background:#eff5ed}
.notices {max-height:24%;overflow:auto}.notice {padding:8px clamp(14px,2vw,30px);background:#fbf4e6;color:#78591e;font-size:12px;overflow-wrap:anywhere}.failure {background:#fbefeb;color:#8e4735}
.stream {flex:1;min-height:0;min-width:0;overflow:auto;overscroll-behavior:contain;scrollbar-width:thin}.thread,.composer-wrap,.empty {width:min(100%,920px);margin-inline:auto;box-sizing:border-box}.thread {padding:30px clamp(20px,3vw,48px) 38px}.empty {min-height:100%;display:flex;flex-direction:column;align-items:flex-start;justify-content:center;padding:24px clamp(20px,4vw,60px)}.empty h3 {font-size:clamp(20px,2vw,27px);letter-spacing:-.03em;margin:0}.empty p {font-size:13px;color:var(--muted);margin:8px 0 18px}.suggestions {display:flex;gap:8px;flex-wrap:wrap}.suggestions button {border:1px solid var(--line);border-radius:10px;background:#fff;color:#385c4a;padding:8px 11px;text-align:left;font-size:13px}.suggestions button:hover {border-color:#8cb39c;background:#f4f8f2}
.pending {margin:20px 0 0 auto;max-width:88%;width:fit-content;background:#e8f3ec;border-radius:16px;padding:12px 17px;overflow-wrap:anywhere}.pending small {color:var(--muted)}.pending p {margin:6px 0 0;white-space:pre-wrap}
.compose {border-top:1px solid var(--line);background:#fff}.composer-wrap {padding:12px clamp(12px,2.5vw,32px) 10px}.input-box {border:1px solid #bfd2c4;border-radius:16px;padding:10px 12px 8px;background:#fbfdf9}.input-box:focus-within {border-color:#669a7d;box-shadow:0 0 0 2px #e4eee5}.input-box textarea {display:block;width:100%;resize:none;box-sizing:border-box;border:0;outline:none;background:transparent;color:var(--ink);line-height:1.5;font-size:14px}.input-bar {font-size:11px;color:var(--muted);margin-top:4px}.input-bar kbd {font:inherit;margin-left:9px}.send {padding:7px 13px;font-size:13px!important}.send:disabled {background:#dbe6dc;color:#53695b;opacity:1!important}.footnote {margin-top:6px;font-size:11px;color:var(--muted)}.link {padding:2px;border:0;background:transparent;color:inherit;text-decoration:underline;text-underline-offset:3px}.archived {font-size:13px;padding:8px 0}.scrim,.mobile-toggle {display:none}
@media(max-width:950px){.chatdesk {grid-template-columns:minmax(0,1fr)}.mobile-toggle {display:inline-grid;flex-shrink:0}.shelf {display:none}.shelf.opened {display:flex;position:absolute;inset:0 auto 0 0;width:min(265px,86%);box-sizing:border-box;z-index:3}.scrim {display:block;position:absolute;inset:0;border:0;background:#152d232b;z-index:2}}
@media(max-width:650px){.chatdesk {height:calc(100dvh - 146px)}.room-head {flex-wrap:wrap;padding:10px;gap:6px}.model-actions {margin-left:auto}.heading h2 {font-size:16px}.model {gap:4px}.model b {max-width:8ch}.empty {padding:15px}.thread {padding:16px 12px}.composer-wrap {padding:8px}.footnote {font-size:10px}}
@media(max-width:460px){.chatdesk {height:calc(100dvh - 170px)}.model-actions {width:100%;justify-content:flex-end}.model {margin-right:auto}.input-bar kbd {display:none}}
.analysis-handoffs {display:flex;align-items:center;flex-wrap:wrap;gap:8px;padding:12px clamp(14px,2vw,30px);border-bottom:1px solid #edf1ed;background:#fafcfb}.analysis-handoffs .el-select {width:235px;max-width:100%}.analysis-handoffs .el-button + .el-button {margin-left:0}.input-box {background:#fff;box-shadow:0 3px 14px #203c2907}.compose {border-top-color:transparent}.shelf-head {margin-bottom:2px}
</style>
