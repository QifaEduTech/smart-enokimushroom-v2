<script setup>
import { computed, onMounted, onBeforeUnmount, ref, watch } from 'vue'
import { request, chooseFile, upload } from '../services/api.js'
import { timeLabel, listOf } from '../utils/format.mjs'
import EvidenceAnswer from './EvidenceAnswer.vue'
import AppIcon from './AppIcon.vue'
import SectionTabs from './SectionTabs.vue'
import AgentConversation from './AgentConversation.vue'

const props = defineProps({ batchId: [Number, String], overview: Object, isAdmin: Boolean })
const emit = defineEmits(['refresh', 'unauthorized'])
const documents = ref([]), loading = ref(false), listError = ref('')
const source = ref(''), selected = ref(null), importing = ref(false), choosing = ref(false)
const indexing = ref(false), removing = ref(null), actionError = ref(''), notice = ref('')
const question = ref(''), asking = ref(false), answer = ref(null), askError = ref('')
const embedding = ref(null), healthError = ref('')
const retrievalMode = computed(() => {
  if (healthError.value) return '检索状态待重试'
  if (!embedding.value) return '正在检查检索状态'
  if (embedding.value.provider === 'remote_openai') return embedding.value.ready ? '远程向量待验证 · 关键词检索' : '远程向量未就绪 · 关键词检索'
  if (embedding.value.ready) return '向量检索已就绪'
  return embedding.value.provider === 'local_fastembed' ? '本地向量未就绪 · 关键词检索' : '检索状态待确认'
})
const section = ref('ask'), view = ref('list'), helpOpen = ref(false)
const search = ref(''), page = ref(1), documentId = ref(null)
const sections = [{ value: 'ask', label: '检索' }, { value: 'chat', label: '连续对话' }, { value: 'documents', label: '资料' }]
const suggestions = ['如何导入有来源的资料？', '报告中的空统计代表什么？', '模拟采样与真实设备数据有什么区别？']
const filteredDocuments = computed(() => {
  const term = search.value.trim().toLocaleLowerCase()
  return documents.value.filter(item => !term || `${item.name || ''} ${item.source || ''}`.toLocaleLowerCase().includes(term))
})
const pageCount = computed(() => Math.max(1, Math.ceil(filteredDocuments.value.length / 5)))
const currentPage = computed(() => Math.min(page.value, pageCount.value))
const visibleDocuments = computed(() => filteredDocuments.value.slice((currentPage.value - 1) * 5, currentPage.value * 5))
const currentDocument = computed(() => documents.value.find(item => item.id === documentId.value))
watch(search, () => { page.value = 1 })
function openDocument(document) { documentId.value = document.id; view.value = 'document' }
function statusLabel(document) { return ({ parsed: '已解析', archived: '已移出检索' })[document.status] || document.status || '未知' }
let alive = true
onBeforeUnmount(() => { alive = false })
function message(error) {
  if (error?.status === 401 || error?.statusCode === 401) emit('unauthorized')
  return error?.message || '请求失败，请重试'
}
function confirm(content) {
  return new Promise(resolve => uni.showModal({ title: '请确认', content, success: result => resolve(result.confirm), fail: () => resolve(false) }))
}
async function loadDocuments() {
  if (loading.value) return
  loading.value = true; listError.value = ''
  try { documents.value = listOf(await request('/api/knowledge/documents')) }
  catch (error) { listError.value = message(error) }
  finally { loading.value = false }
}
async function loadReadiness() {
  healthError.value = ''
  try { embedding.value = (await request('/api/health')).embedding || null }
  catch (error) { healthError.value = message(error) }
}
async function selectDocument() {
  if (choosing.value || importing.value) return
  choosing.value = true; actionError.value = ''
  try {
    const file = await chooseFile({ kind: 'document', extensions: ['txt', 'md', 'pdf', 'docx'], maxSize: 20 * 1024 * 1024 })
    if (file && alive) selected.value = file
  } catch (error) { actionError.value = message(error) }
  finally { choosing.value = false }
}
async function importDocument() {
  if (importing.value || indexing.value || removing.value !== null) return
  actionError.value = ''; notice.value = ''
  if (!source.value.trim()) { actionError.value = '请填写资料来源，便于核验引用。'; return }
  if (!selected.value) { actionError.value = '请先选择资料文件。'; return }
  if (selected.value.size > 20 * 1024 * 1024) { actionError.value = '文档最多20MB。'; return }
  importing.value = true
  try {
    const imported = selected.value, importedSource = source.value
    await upload('/api/knowledge/documents', imported, { source: importedSource.trim() })
    if (!alive) return
    if (selected.value === imported) selected.value = null
    if (source.value === importedSource) source.value = ''
    notice.value = '资料已解析。导入不等于已建立向量索引，请管理员构建索引；引用仍需人工核验。'
    section.value = 'documents'; view.value = 'list'
    await loadDocuments(); emit('refresh')
  } catch (error) { actionError.value = message(error) }
  finally { importing.value = false }
}
async function buildIndex() {
  if (!props.isAdmin || indexing.value || importing.value || removing.value !== null) return
  indexing.value = true; actionError.value = ''; notice.value = ''
  try {
    if (!await confirm('按当前有效资料重新构建检索索引，可能耗时较长。是否继续？')) return
    if (!alive) return
    const result = await request('/api/knowledge/index', { method: 'POST', timeout: 120000 })
    notice.value = `索引已构建，分段数量：${result.chunks ?? '未返回'}；时间：${timeLabel(result.at)}。`
    emit('refresh')
  } catch (error) { actionError.value = message(error) }
  finally { indexing.value = false }
}
async function removeDocument(document) {
  if (!props.isAdmin || removing.value !== null || importing.value || indexing.value) return
  removing.value = document.id; actionError.value = ''; notice.value = ''
  try {
    if (!await confirm(`将“${document.name}”移出检索？原件和历史引用保留，旧向量索引将失效，需重新构建。`)) return
    if (!alive) return
    await request(`/api/knowledge/documents/${document.id}`, { method: 'DELETE' })
    notice.value = '资料已移出检索；原件和历史引用保留，请重新构建向量索引。'
    view.value = 'list'; documentId.value = null
    await loadDocuments(); emit('refresh')
  } catch (error) { actionError.value = message(error) }
  finally { removing.value = null }
}
async function restoreDocument(document) {
  if (!props.isAdmin || removing.value !== null) return
  removing.value = document.id; actionError.value = ''; notice.value = ''
  try {
    const result = await request(`/api/knowledge/documents/${document.id}/restore`, { method: 'POST' })
    if (!alive) return
    notice.value = result.note || '已恢复收录；请重新构建向量索引。'
    await loadDocuments(); emit('refresh')
  } catch (error) { actionError.value = message(error) }
  finally { removing.value = null }
}
async function ask() {
  if (asking.value) return
  askError.value = ''
  const text = question.value.trim()
  if (text.length < 2) { askError.value = '问题至少填写2个字。'; return }
  const batchId = props.batchId == null || props.batchId === '' ? null : Number(props.batchId)
  if (batchId !== null && (!Number.isInteger(batchId) || batchId <= 0)) { askError.value = '当前批次无效，请重新选择。'; return }
  asking.value = true; answer.value = null
  try {
    answer.value = await request('/api/knowledge/ask', { method: 'POST', data: { question: text, batch_id: batchId }, timeout: 120000 })
    emit('refresh')
  } catch (error) { askError.value = message(error) }
  finally { asking.value = false }
}
onMounted(() => { loadDocuments(); loadReadiness() })
</script>

<template>
  <view class="panel knowledge-panel">
    <SectionTabs v-if="section === 'ask' || section === 'chat' || view === 'list'" v-model="section" :items="sections" />
    <AgentConversation v-if="section === 'chat'" :key="batchId || 'knowledge'" :batch-id="batchId" @unauthorized="emit('unauthorized')" />
    <template v-if="section === 'ask'">
      <view class="mode-bar">
        <view class="mode-copy"><view class="status-dot" :class="{ limited: Boolean(healthError) || !embedding?.ready || embedding?.provider === 'remote_openai' }" /><text>{{ retrievalMode }}</text></view>
        <button class="text-button" :aria-expanded="helpOpen" @click="helpOpen = !helpOpen">{{ helpOpen ? '收起帮助' : '模式说明' }}</button>
      </view>
      <view v-if="helpOpen" class="card stack help-card">
        <text class="muted small">{{ embedding?.reason || '尚未取得向量模型说明。' }} 实际检索和生成模式以回答为准；没有证据时不生成种植结论。资料回答不是农艺标准，引用需结合原文核验。</text>
        <text v-if="healthError" class="error">{{ healthError }}</text>
        <button class="secondary" @click="loadReadiness">重新检查检索状态</button>
      </view>
      <view class="card chat-workspace stack">
        <view class="workspace-heading"><text class="section-title">知识库问答</text><text class="muted small">{{ batchId ? '关联当前批次' : '未关联批次' }}</text></view>
        <view class="field"><textarea v-model="question" class="textarea question-input" maxlength="2000" :disabled="asking" aria-label="知识库问题" placeholder="输入问题…" /></view>
        <view class="composer-footer"><text class="muted small">{{ question.length }}/2000</text><button class="primary send-button" :loading="asking" :disabled="asking || question.trim().length < 2" @click="ask"><AppIcon v-if="!asking" name="send" :size="18" color="#bbef7b" /><text>{{ asking ? '检索中' : '发送问题' }}</text></button></view>
      </view>
      <view v-if="!answer && !asking" class="suggestions stack"><text class="eyebrow">常用问题</text><view class="question-chips"><button v-for="suggestion in suggestions" :key="suggestion" class="question-chip" @click="question = suggestion">{{ suggestion }}</button></view></view>
      <view v-if="askError" class="error stack"><text>{{ askError }}</text><button class="text-button" :disabled="asking" @click="ask">重试问答</button></view>
      <view v-if="asking" class="card answer-pending"><AppIcon name="search" :size="20" /><text class="muted">正在检索…</text></view>
      <EvidenceAnswer v-else-if="answer" :answer="answer" />
    </template>
    <template v-else-if="section === 'documents'">
      <template v-if="view === 'import'">
        <view class="subview-bar"><button class="text-button back-button" :disabled="importing || choosing" @click="view = 'list'"><AppIcon name="arrow-left" :size="18" /><text>返回资料</text></button><text class="eyebrow">上传资料</text></view>
        <view class="card stack import-form">
          <text class="section-title">导入知识文档</text>
          <text class="muted small">TXT / MD / 文字 PDF / DOCX，最多 20MB。</text>
          <view class="field"><text class="field-label">资料来源 · 必填</text><textarea v-model="source" class="textarea source-input" maxlength="500" :disabled="importing" placeholder="作者、机构、版本或原文链接（最多500字）" /></view>
          <view class="field"><text class="field-label">资料文件</text><button class="file-picker" :loading="choosing" :disabled="choosing || importing" @click="selectDocument"><AppIcon name="upload" :size="22" /><text>{{ selected ? '重新选择文档' : '选择文档' }}</text></button><text class="small file-name">{{ selected ? `${selected.name}（${selected.size == null ? '大小未知' : selected.size + ' 字节'}）` : '尚未选择文件' }}</text></view>
          <text class="muted small">至少 20 个有效文字；扫描件需先 OCR。</text>
          <text v-if="actionError" class="error">{{ actionError }}</text>
          <button class="primary" :loading="importing" :disabled="importing || choosing || indexing || removing !== null || !selected || !source.trim()" @click="importDocument">{{ importing ? '正在导入' : '导入资料并返回' }}</button>
        </view>
      </template>
      <template v-else-if="view === 'document' && currentDocument">
        <view class="subview-bar"><button class="text-button back-button" @click="view = 'list'"><AppIcon name="arrow-left" :size="18" /><text>返回资料</text></button><text class="eyebrow">资料详情</text></view>
        <view class="card stack document-detail">
          <view class="icon-tile"><AppIcon name="file" :size="24" /></view><text class="section-title">{{ currentDocument.name }}</text>
          <view class="detail-field"><text class="eyebrow">来源</text><text>{{ currentDocument.source || '来源未标注' }}</text></view>
          <view class="detail-grid"><view class="detail-field"><text class="eyebrow">解析分段</text><text>{{ currentDocument.chunk_count ?? '未返回' }}</text></view><view class="detail-field"><text class="eyebrow">状态</text><text>{{ statusLabel(currentDocument) }}</text></view></view>
          <view class="detail-field"><text class="eyebrow">导入时间</text><text>{{ timeLabel(currentDocument.at) }}</text></view>
          <view v-if="isAdmin" class="danger-zone stack"><template v-if="currentDocument.status !== 'archived'"><text class="muted small">移出后保留原件和历史引用，旧索引失效，需重新构建。</text><button class="danger" :loading="removing === currentDocument.id" :disabled="removing !== null || indexing || importing" @click="removeDocument(currentDocument)">移出检索</button></template><template v-else><text class="muted small">该资料已移出检索；恢复后需重新构建向量索引才能参与问答。</text><button class="secondary" :loading="removing === currentDocument.id" :disabled="removing !== null || indexing || importing" @click="restoreDocument(currentDocument)">恢复收录</button></template></view>
          <text v-if="actionError" class="error">{{ actionError }}</text>
        </view>
      </template>
      <template v-else>
        <view class="list-toolbar"><text class="eyebrow">{{ documents.length }} 份资料</text><button class="primary compact-button" :disabled="importing || choosing" @click="view = 'import'"><AppIcon name="upload" :size="18" color="#bbef7b" /><text>上传资料</text></button></view>
        <view class="search-field"><AppIcon name="search" :size="18" /><input v-model="search" class="search-input" maxlength="500" placeholder="搜索名称或来源" aria-label="搜索资料名称或来源" /></view>
        <view class="secondary-toolbar"><button class="text-button" :loading="loading" :disabled="loading" @click="loadDocuments">刷新列表</button><button v-if="isAdmin" class="text-button" :loading="indexing" :disabled="indexing || importing || removing !== null || !documents.length" @click="buildIndex">构建向量索引</button></view>
        <text v-if="actionError" class="error">{{ actionError }}</text><text v-if="notice" class="success small">{{ notice }}</text>
        <view v-if="listError" class="error stack"><text>{{ listError }}</text><button class="text-button" :disabled="loading" @click="loadDocuments">重试列表</button></view>
        <text v-if="loading" class="muted loading-copy">正在读取资料…</text>
        <view v-else-if="!filteredDocuments.length && !listError" class="card empty-state stack"><AppIcon name="book" :size="28" /><text class="section-title">{{ search.trim() ? '没有匹配的资料' : '还没有可检索资料' }}</text><text class="muted small">{{ search.trim() ? '请修改名称或来源关键词。' : '请先导入文档并填写来源信息。' }}</text><button v-if="!search.trim()" class="primary" @click="view = 'import'">上传资料</button><button v-else class="secondary" @click="search = ''">清除搜索</button></view>
        <view v-else-if="visibleDocuments.length" class="card document-list"><button v-for="document in visibleDocuments" :key="document.id" class="list-row" @click="openDocument(document)"><view class="row-icon"><AppIcon name="file" :size="20" /></view><view class="row-copy"><text class="row-title">{{ document.name }}</text><text class="muted small row-source">{{ document.source || '来源未标注' }}</text><text class="muted small">{{ statusLabel(document) }} · {{ document.chunk_count ?? '—' }} 段</text></view><AppIcon name="chevron" :size="18" /></button></view>
        <view v-if="filteredDocuments.length > 5" class="pagination"><button class="secondary" :disabled="currentPage <= 1" @click="page = currentPage - 1">上一页</button><text class="muted small">{{ currentPage }} / {{ pageCount }}</text><button class="secondary" :disabled="currentPage >= pageCount" @click="page = currentPage + 1">下一页</button></view>
      </template>
    </template>
  </view>
</template>

<style scoped>
.knowledge-panel { display: flex; flex-direction: column; gap: 12px; background: #f5f7fa; color: #132d25; font-size: 14px; line-height: 1.6; }
.knowledge-panel, .knowledge-panel view, .knowledge-panel button, .knowledge-panel input, .knowledge-panel textarea { min-width: 0; max-width: 100%; box-sizing: border-box; }
.knowledge-panel text { overflow-wrap: anywhere; word-break: break-word; }
.knowledge-panel .card { background: #fff; border: 1px solid #e4e9e7; border-radius: 16px; padding: 18px; box-shadow: none; }
.knowledge-panel .stack { display: flex; flex-direction: column; gap: 12px; }
.knowledge-panel .section-title { font-size: 17px; font-weight: 650; line-height: 1.5; color: #132d25; }
.knowledge-panel .muted, .knowledge-panel .eyebrow { color: #6c7974; }
.knowledge-panel .small, .knowledge-panel .eyebrow { font-size: 12px; line-height: 1.6; }
.knowledge-panel .field { display: flex; flex-direction: column; gap: 8px; }
.knowledge-panel .field-label { font-size: 13px; font-weight: 600; }
.knowledge-panel button { min-height: 40px; margin: 0; font-size: 13px; line-height: 1.5; padding: 10px 14px; white-space: normal; border-radius: 12px; }
.knowledge-panel button::after { border: none; }
.knowledge-panel .primary { background: #132d25; color: #bbef7b; border: 1px solid #132d25; }
.knowledge-panel .secondary { background: #fff; color: #132d25; border: 1px solid #dce5df; }
.knowledge-panel .text-button { background: transparent; color: #325f49; padding: 8px; }
.knowledge-panel button[disabled] { opacity: .48; }
.mode-bar, .mode-copy, .workspace-heading, .composer-footer, .list-toolbar, .secondary-toolbar, .subview-bar, .pagination { display: flex; align-items: center; justify-content: space-between; gap: 10px; }
.mode-bar { gap: 4px; font-size: 12px; color: #596b62; }
.mode-copy { justify-content: flex-start; flex: 1; gap: 7px; }
.mode-bar .text-button { flex-shrink: 0; font-size: 12px; padding-inline: 4px; }
.status-dot { width: 6px; height: 6px; border-radius: 50%; background: #5f963b; flex-shrink: 0; }
.status-dot.limited { background: #af9063; }
.workspace-heading { flex-wrap: wrap; gap: 4px 10px; }
.knowledge-panel .chat-workspace { gap: 10px; padding: 16px; }
.knowledge-panel button:focus-visible, .knowledge-panel input:focus-visible, .knowledge-panel textarea:focus-visible { outline: 2px solid #78a34f; outline-offset: 3px; }
.icon-tile { display: flex; align-items: center; justify-content: center; width: 44px; height: 44px; flex-shrink: 0; border-radius: 14px; color: #132d25; background: #edf6e8; }
.knowledge-panel .textarea { width: 100%; padding: 12px; background: #f5f7fa; border: 1px solid #e6ebe8; border-radius: 12px; font-size: 14px; line-height: 1.7; }
.knowledge-panel .question-input { height: 110px; min-height: 110px; }
.knowledge-panel .source-input { height: 112px; }
.send-button, .compact-button, .back-button, .answer-pending { display: flex; align-items: center; justify-content: center; gap: 8px; }
.composer-footer .send-button { margin-left: auto; }
.question-chips { display: flex; flex-wrap: wrap; gap: 8px; }
.knowledge-panel .question-chip { text-align: left; font-size: 12px; padding: 10px 12px; color: #496254; background: #edf1ee; border: 1px solid #e0e7e1; }
.knowledge-panel .answer-pending { justify-content: flex-start; font-size: 13px; }
.knowledge-panel .error, .knowledge-panel .success { padding: 12px; font-size: 12px; line-height: 1.7; border-radius: 12px; }
.knowledge-panel .error { color: #9b3f35; background: #fff1ed; }
.knowledge-panel .success { color: #325f49; background: #eef6e8; }
.search-field { display: flex; align-items: center; gap: 9px; background: #fff; border: 1px solid #e1e8e4; border-radius: 12px; padding: 0 12px; color: #7e8b83; }
.search-input { flex: 1; height: 44px; font-size: 13px; }
.secondary-toolbar { margin-top: -8px; flex-wrap: wrap; }
.knowledge-panel .document-list { padding: 0 14px; overflow: hidden; }
.knowledge-panel .list-row { display: flex; align-items: center; gap: 12px; width: 100%; padding: 16px 0; text-align: left; border-radius: 0; background: #fff; border-bottom: 1px solid #edf0ee; color: #132d25; }
.knowledge-panel .list-row:last-child { border-bottom: 0; }
.row-icon { color: #60836b; flex-shrink: 0; }
.row-copy { flex: 1; display: flex; flex-direction: column; gap: 4px; }
.row-title { font-weight: 600; font-size: 14px; }
.row-source { display: -webkit-box; -webkit-line-clamp: 1; -webkit-box-orient: vertical; overflow: hidden; }
.pagination { justify-content: center; }
.pagination button { padding: 9px 12px; }
.knowledge-panel .empty-state { align-items: center; text-align: center; padding: 28px 18px; }
.knowledge-panel .file-picker { display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 8px; padding: 22px 12px; background: #f5f7fa; border: 1px dashed #b8cbbb; color: #325f49; }
.file-name { color: #526b5c; }
.detail-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px; }
.detail-field { display: flex; flex-direction: column; gap: 6px; font-size: 14px; line-height: 1.6; }
.danger-zone { border-top: 1px solid #e9eeeb; margin-top: 8px; padding-top: 16px; }
.knowledge-panel .danger { background: #fff; color: #a34c3e; border: 1px solid #ebd5cf; }
.loading-copy { padding: 12px 4px; font-size: 13px; }
@media (max-width: 360px) { .knowledge-panel .card { padding: 16px; } .knowledge-panel .document-list { padding: 0 12px; } .workspace-heading { gap: 10px; } .knowledge-panel .section-title { font-size: 16px; } }
</style>
