<script setup>
import { computed, ref, watch } from 'vue'

const props = defineProps({api: {type: Function, required: true}, batchId: Number, canWrite: Boolean, requestedRun: Object})
const metrics = {temperature: '温度', humidity: '湿度', co2: 'CO₂', lux: '光照'}
const units = {temperature: '℃', humidity: '%RH', co2: 'ppm', lux: 'Lux'}
const metricSummary = computed(() => Object.entries(metrics).map(([key, name]) => ({key, name, count: (run.value?.result.windows ?? []).filter(row => row.flags?.[key] === true).length})))
const events = {temperature: '温度偏高', humidity: '湿度偏高', co2: 'CO₂偏高', lux: '光照偏低'}
const sources = {device: '设备上报', simulated: '平台模拟', replay: '历史回放', demo_fixture: '教学模拟样本'}
const reasons = {quality: '采样质量异常', malformed: '格式错误或缺值', range: '超量程', duplicate: '重复消息', conflict: '同编号内容冲突'}
const source = ref('device')
const end = new Date()
const dateRange = ref([new Date(end.getTime() - 3600000), end])
const device = ref('')
const width = ref(10)
const interval = ref(undefined)
const busy = ref(false)
const error = ref('')
const history = ref([]), handoffs = ref([]), handoff = ref(null), evidenceId = ref(null)
const preparedHistory = ref(null)
const run = ref(null), preparedSnapshot = ref(null)
const terminalInput = ref(null), terminalStatus = ref('')
const terminalCommand = computed(() => {
  const snapshot = preparedSnapshot.value
  if (!snapshot) return ''
  return `.\\scripts\\show-data.cmd --batch-id ${snapshot.batch_id} --snapshot-id ${snapshot.id} --url ${window.location.origin} --ask-username --spark-sql`
})
watch(terminalCommand, () => { terminalStatus.value = '' })
watch([handoff, evidenceId, source, dateRange, device, width, interval], () => {
  preparedSnapshot.value = null
})

async function copyTerminalCommand() {
  const command = terminalCommand.value
  const field = terminalInput.value
  field?.select()
  try {
    if (navigator.clipboard?.writeText) await navigator.clipboard.writeText(command)
    else if (!document.execCommand('copy')) throw new Error('复制失败')
    if (terminalCommand.value === command) terminalStatus.value = '已复制，粘贴到工位项目根目录的 PowerShell。'
  } catch {
    if (terminalCommand.value === command) terminalStatus.value = '命令已选中，按 Ctrl+C 复制。'
  }
}
const windowsPage = ref(1)
const dialog = ref(false)
const detail = ref([])
const detailPage = ref(1)
const detailTitle = ref('')
const detailBusy = ref(false)
const selectedRule = ref(null)
const handoffDetails = computed(() => handoffs.value.find(row => row.id === handoff.value))
const historyOptions = computed(() => (handoffDetails.value?.evidence ?? []).filter(item => item.kind === 'history'))
const selectedEvidence = computed(() => historyOptions.value.find(item => item.evidence_id === evidenceId.value))
const path = computed(() => `/batches/${props.batchId}/analysis`)
const windows = computed(() => {
  const rows = run.value?.result.windows ?? []
  if (!selectedRule.value) return rows
  const hits = new Set(selectedRule.value.hit_windows)
  return rows.filter(row => hits.has(row.start))
})
const windowRows = computed(() => windows.value.slice((windowsPage.value - 1) * 10, windowsPage.value * 10))
const detailRows = computed(() => detail.value.slice((detailPage.value - 1) * 10, detailPage.value * 10))
const date = value => new Date(value * 1000).toLocaleString('zh-CN', {hour12: false})
const percent = value => value == null ? '—' : `${(value * 100).toFixed(1)}%`
let revision = 0

async function refreshHistory() {
  const current = revision
  const rows = await props.api(`${path.value}/runs`)
  if (current === revision) history.value = rows
}
async function refreshTerminalResult(current) {
  await refreshHistory()
  if (current !== revision || !preparedSnapshot.value) return
  const submitted = history.value.find(entry => entry.snapshot_id === preparedSnapshot.value.id && entry.terminal_verified)
  if (!submitted) {
    terminalStatus.value = '等待终端提交。看到分析编号后再刷新。'
    return
  }
  const result = await props.api(`${path.value}/runs/${submitted.id}`)
  if (current === revision && preparedSnapshot.value?.id === submitted.snapshot_id) {
    showResult(result)
    terminalStatus.value = `已打开终端提交的分析 #${result.id}`
  }
}
watch(() => props.batchId, async id => {
  const current = ++revision
  run.value = null
  preparedSnapshot.value = null
  selectedRule.value = null
  history.value = []
  handoffs.value = []
  handoff.value = null
  evidenceId.value = null
  preparedHistory.value = null
  error.value = ''
  busy.value = false
  dialog.value = false
  detailBusy.value = false
  if (id) {
    try { await Promise.all([refreshHistory(), refreshHandoffs()]) } catch (failure) {
      if (current === revision) error.value = failure.message
    }
  }
}, {immediate: true})

async function refreshHandoffs() {
  const current = revision
  const rows = await props.api(`/batches/${props.batchId}/handoffs`)
  if (current === revision) handoffs.value = rows
}
function chooseHandoff() {
  evidenceId.value = historyOptions.value.find(item => item.input_digest && item.loaded_records)?.evidence_id ?? null
  preparedSnapshot.value = null
}
async function prepareHistory() {
  await perform(async current => {
    const result = await props.api(`${path.value}/demo-history`, {method: 'POST'})
    if (current === revision) {
      preparedHistory.value = result
      width.value = result.window_minutes
    }
  })
}
watch(() => props.requestedRun, request => {
  if (request && request.batchId === props.batchId) openRun(request.id)
}, {immediate: true})

async function perform(operation) {
  const current = revision
  error.value = ''
  busy.value = true
  try { await operation(current) } catch (failure) {
    if (current === revision && failure.name !== 'AbortError') error.value = failure.message
  } finally {
    if (current === revision) busy.value = false
  }
}
function showResult(result) {
  run.value = result
  selectedRule.value = null
  windowsPage.value = 1
}
async function startRun(snapshotOnly = false) {
  if (busy.value) return
  preparedSnapshot.value = null
  await perform(async current => {
    const base = path.value
    const [left, right] = dateRange.value ?? []
    const body = handoff.value ? {source: 'ai_history', handoff_id: handoff.value, evidence_id: evidenceId.value,
      window_minutes: width.value, expected_interval: interval.value || null} : source.value === 'demo_fixture' ? {source: source.value} : {
      source: source.value, device_code: device.value.trim() || null, window_minutes: width.value,
      expected_interval: interval.value || null,
      start: left ? Math.floor(left.getTime() / 1000) : null,
      end: right ? Math.floor(right.getTime() / 1000) : null,
    }
    const snapshot = await props.api(`${base}/snapshots`, {method: 'POST', body: snapshotOnly ? {...body, terminal: true} : body})
    if (current !== revision) return
    if (snapshotOnly) {
      preparedSnapshot.value = snapshot
      run.value = null
      return
    }
    const result = await props.api(`${base}/runs`, {method: 'POST', body: {snapshot_id: snapshot.id}})
    if (current !== revision) return
    showResult(result)
    await refreshHistory()
  })
}
async function sendToAssistant() {
  const id = run.value.id
  await perform(async current => {
    await props.api(`${path.value}/runs/${id}/assistant-handoff`, {method: 'POST'})
    if (current === revision && run.value?.id === id) {
      run.value = {...run.value, assistant_handoff: true}
    }
  })
}
async function openRun(id) {
  await perform(async current => {
    const result = await props.api(`${path.value}/runs/${id}`)
    if (current === revision) showResult(result)
    await refreshHistory()
  })
}
async function openSamples(window = null) {
  const current = revision
  const selectedRun = run.value.id
  detailBusy.value = true
  try {
    const query = window ? `?window_start=${window.start}` : ''
    const rows = await props.api(`${path.value}/runs/${selectedRun}/samples${query}`)
    if (current !== revision || selectedRun !== run.value?.id) return
    detail.value = rows
    detailTitle.value = window ? `${date(window.start)} 采样明细` : '已排除采样'
    detailPage.value = 1
    dialog.value = true
  } catch (failure) {
    if (current === revision) error.value = failure.message
  } finally {
    if (current === revision) detailBusy.value = false
  }
}
function filterWindows(rule) {
  selectedRule.value = rule
  windowsPage.value = 1
}
</script>

<template>
  <el-empty v-if="!batchId" description="请选择种植批次" />
  <div v-else class="analysis">
    <section v-if="canWrite" class="analysis-config">
      <div class="analysis-panel-head"><div><h3>分析设置</h3><p>选择采样范围，生成可回查的批次环境分析。</p></div><span class="section-kicker">01 / 数据准备</span></div>
    <el-form class="analysis-form" label-position="top" :disabled="busy" @submit.prevent="startRun()">
      <el-form-item label="AI交接（可选）">
        <el-select v-model="handoff" aria-label="AI交接" placeholder="选择同批次交接" clearable style="width:200px" @change="chooseHandoff">
          <el-option v-for="item in handoffs" :key="item.id" :value="item.id" :label="`交接 #${item.id} · 消息 #${item.turn_id}`" />
        </el-select>
        <el-button link type="primary" :disabled="busy" @click="perform(refreshHandoffs)">刷新交接</el-button>
      </el-form-item>
      <el-form-item v-if="handoff" label="历史证据">
        <el-select v-model="evidenceId" aria-label="历史证据" placeholder="请选择历史证据" style="width: 210px" @change="preparedSnapshot = null">
          <el-option v-for="entry in historyOptions" :key="entry.evidence_id" :label="`${entry.evidence_id} · ${entry.loaded_records ?? 0} 条`" :value="entry.evidence_id" :disabled="!entry.input_digest || !entry.loaded_records" />
        </el-select>
      </el-form-item>
      <el-form-item v-else label="数据来源">
        <el-select v-model="source" style="width: 160px">
          <el-option v-for="(name,value) in sources" :key="value" :label="name" :value="value" />
        </el-select>
      </el-form-item>
      <template v-if="!handoff && source !== 'demo_fixture'">
        <el-form-item class="date-field" label="采集时间范围"><el-date-picker v-model="dateRange" type="datetimerange" start-placeholder="开始" end-placeholder="结束" /></el-form-item>
        <el-form-item label="设备编号"><el-input v-model="device" placeholder="单设备可留空" style="width: 144px" /></el-form-item>
      </template>
      <template v-if="handoff || source !== 'demo_fixture'">
        <el-form-item label="窗口（分钟）"><el-input-number v-model="width" :min="1" :max="1440" /></el-form-item>
        <el-form-item label="上报间隔（秒，可选）"><el-input-number v-model="interval" :min="1" :max="86400" /></el-form-item>
      </template>
      <el-form-item class="run-actions" label="执行分析"><el-button type="primary" :disabled="busy || (!!handoff && !selectedEvidence?.loaded_records)" @click="startRun()">运行并保存</el-button><el-button :disabled="busy || (!!handoff && !selectedEvidence?.loaded_records)" @click="startRun(true)">准备终端快照</el-button></el-form-item>
    </el-form>
    </section>
    <details v-if="canWrite" class="analysis-demo"><summary>联排与模拟数据</summary><div class="analysis-actions">
      <el-popconfirm title="向当前演示批次写入 243 条模拟历史记录？" confirm-button-text="准备" cancel-button-text="取消" @confirm="prepareHistory">
        <template #reference><el-button :disabled="busy">准备联排模拟历史</el-button></template>
      </el-popconfirm>
      <span v-if="preparedHistory" class="muted">已准备 {{preparedHistory.count}} 条模拟采样。在智能助手询问本批次的 CO₂ 情况并交接历史证据。</span>
    </div></details>
    <p v-if="handoff && selectedEvidence" class="muted">{{selectedEvidence.evidence_id}} · {{date(selectedEvidence.start_time)}} 至 {{date(selectedEvidence.end_time)}} · {{selectedEvidence.loaded_records}} 条 · {{(selectedEvidence.sources || []).map(item => sources[item] || item).join('、')}}{{selectedEvidence.truncated ? ' · AI 查询已截取最近记录' : ''}}</p>
    <p v-else-if="handoff" class="muted">该交接没有可用的历史明细。请在智能助手重新查询并交接。</p>
    <p v-if="canWrite && !handoff && source === 'demo_fixture'" class="muted">使用固定的教学模拟样本。样本保留重复和无效读数供清洗核对。</p>
    <el-alert v-if="preparedSnapshot" type="info" :closable="false">
      <template #title>批次 {{batchId}} · 输入快照 #{{preparedSnapshot.id}}{{preparedSnapshot.history_evidence ? ` · ${preparedSnapshot.history_evidence.evidence_id} · ${preparedSnapshot.rows.length} 条` : ''}}</template>
      <p v-if="preparedSnapshot.hdfs" class="analysis-evidence-digest muted">HDFS 快照 <code>{{preparedSnapshot.hdfs.uri}}</code></p>
      <div class="terminal-command">
        <input ref="terminalInput" :value="terminalCommand" aria-label="现场运行命令" readonly @focus="$event.target.select()" />
        <el-button size="small" @click="copyTerminalCommand">复制运行命令</el-button>
      </div>
      <p class="muted" aria-live="polite">{{terminalStatus || '在工位运行命令，出现分析编号后点击「刷新历史」。'}}</p>
    </el-alert>
    <div class="history-toolbar"><div><h3>分析结果</h3><span class="muted">{{ history.length }} 条近期记录</span></div><div class="analysis-actions">
      <el-select aria-label="选择历史分析" placeholder="选择历史分析" :model-value="run?.id" :disabled="busy" @change="openRun" style="width: 280px">
        <el-option v-for="entry in history" :key="entry.id" :value="entry.id" :label="`#${entry.id} ${sources[entry.source]} · ${date(entry.at)}`" />
      </el-select>
      <el-button :disabled="busy" @click="perform(refreshTerminalResult)">刷新历史</el-button>
    </div></div>
    <el-alert v-if="error" :title="error" type="error" show-icon :closable="false" />
    <el-empty v-if="!run" description="运行分析或选择已保存的结果" />
    <template v-else>
      <section class="analysis-section analysis-overview">
        <p v-if="run.scope.history_evidence">AI 消息 #{{run.scope.history_evidence.turn_id}} · {{run.scope.history_evidence.evidence_id}} · {{run.scope.history_evidence.loaded_records}} 条原始明细</p>
        <p v-else-if="run.scope.handoff_id">关联 AI 交接 #{{run.scope.handoff_id}}（历史结果，未核对原始明细）</p>
        <p v-if="run.scope.history_evidence" class="analysis-evidence-digest muted">输入摘要 <code>{{run.scope.history_evidence.input_digest}}</code></p>
        <div class="result-heading"><div><span class="section-kicker">批次环境分析</span><h3>分析 #{{run.id}} <span class="muted">输入快照 #{{run.snapshot_id}}</span> <el-tag v-if="run.terminal_verified" type="success" effect="plain">终端提交已校验</el-tag></h3></div><div>
        <el-button v-if="canWrite && !run.assistant_handoff" :disabled="busy" @click="sendToAssistant">交给智能助手</el-button>
        <el-tag v-if="run.assistant_handoff" type="success" effect="plain">已交给智能助手</el-tag></div></div>
        <p class="result-scope">{{run.scope.batch_code}} · {{sources[run.scope.source]}} · {{run.scope.device_code || '设备编号缺失'}} · {{date(run.scope.settings.start)}} 至 {{date(run.scope.settings.end)}}</p>
        <p v-if="run.scope.hdfs" class="analysis-evidence-digest muted">HDFS 输入快照 <code>{{run.scope.hdfs.uri}}</code></p>
        <p class="muted">窗口 {{run.scope.settings.window_seconds / 60}} 分钟。异常按窗口均值与分析阈值比较。</p>
        <div class="analysis-actions">
          <el-tag v-for="(value,key) in run.scope.settings.thresholds" :key="key" type="info">{{events[key]}} {{key === 'lux' ? '<' : '>'}} {{value}}</el-tag>
        </div>
      </section>
      <div class="metric-summary"><article v-for="metric in metricSummary" :key="metric.key" class="anomaly-card" :class="{flagged:metric.count > 0}"><div><span>{{ metric.name }}</span><el-tag :type="metric.count ? 'warning' : 'info'" size="small" effect="plain">{{ metric.count ? '存在异常' : '无异常窗口' }}</el-tag></div><p><strong>{{ metric.count }}</strong><span> / {{ run.result.counts.eligible }} 个可判定窗</span></p><small>分析阈值 {{ metric.key === 'lux' ? '低于' : '高于' }} {{ run.scope.settings.thresholds[metric.key] }} {{ units[metric.key] }}</small></article></div>
      <section class="analysis-section cleaning-section">
        <div class="analysis-panel-head"><h3>数据清洗</h3><span class="section-kicker">02 / 采样质量</span></div>
        <div class="analysis-actions">
          <div class="clean-stat"><span>原始采样</span><strong>{{run.result.counts.input}} <small>条</small></strong></div>
          <div class="clean-stat kept"><span>有效采样</span><strong>{{run.result.counts.kept}} <small>条</small></strong></div>
          <div class="clean-stat"><span>已排除</span><strong>{{run.result.counts.excluded}} <small>条</small></strong></div>
          <el-button :disabled="!run.result.counts.excluded" :loading="detailBusy" @click="openSamples()">查看排除明细</el-button>
        </div>
      </section>
      <section class="analysis-section">
        <div class="analysis-panel-head"><h3>异常关联</h3><span class="section-kicker">03 / 共同出现的异常</span></div>
        <p class="muted">至少 {{run.scope.settings.min_windows}} 个共同有效窗口、{{run.scope.settings.min_matches}} 次共同出现才展示。点击记录查看命中时间窗。</p>
        <el-table :data="run.result.rules" empty-text="没有达到展示条件的异常组合">
          <el-table-column label="异常组合" min-width="205"><template #default="{row}">{{events[row.left]}} → {{events[row.right]}}</template></el-table-column>
          <el-table-column label="共同出现 / 有效窗口" min-width="151"><template #default="{row}">{{row.matches}} / {{row.windows}}</template></el-table-column>
          <el-table-column label="支持度" width="98"><template #default="{row}">{{percent(row.support)}}</template></el-table-column>
          <el-table-column label="置信度" width="98"><template #default="{row}">{{percent(row.confidence)}}</template></el-table-column>
          <el-table-column label="提升度" prop="lift" width="98" />
          <el-table-column label="明细" width="110"><template #default="{row}"><el-button link type="primary" @click="filterWindows(row)">查看命中</el-button></template></el-table-column>
        </el-table>
      </section>
      <section class="analysis-section">
        <div class="analysis-panel-head"><h3>时间窗分析</h3><span class="section-kicker">04 / 明细回查</span></div>
        <div class="analysis-actions">
          <span>总计 {{run.result.counts.windows}} 窗 · 可判定 {{run.result.counts.eligible}} 窗 · 无采样 {{run.result.counts.empty}} 窗</span>
          <template v-if="selectedRule">
            <span>{{events[selectedRule.left]}} → {{events[selectedRule.right]}}</span>
            <el-button link type="primary" @click="filterWindows(null)">查看全部</el-button>
          </template>
        </div>
        <el-table :data="windowRows" empty-text="当前范围内暂无窗口">
          <el-table-column label="窗口开始" min-width="166"><template #default="{row}">{{date(row.start)}}</template></el-table-column>
          <el-table-column label="有效样本" prop="samples" width="95" />
          <el-table-column label="覆盖率" width="91"><template #default="{row}">{{percent(row.coverage)}}</template></el-table-column>
          <el-table-column v-for="(name,key) in metrics" :key="key" :label="`${name}均值`" min-width="91"><template #default="{row}">{{row.means[key] ?? '—'}} <el-tag v-if="row.flags[key]" size="small" type="warning">{{key === 'lux' ? '偏低' : '偏高'}}</el-tag></template></el-table-column>
          <el-table-column label="状态" width="107"><template #default="{row}">{{row.eligible ? '可判定' : (row.samples ? '样本不足' : '无采样')}}</template></el-table-column>
          <el-table-column label="明细" width="88"><template #default="{row}"><el-button link type="primary" :disabled="!row.samples" :loading="detailBusy" @click="openSamples(row)">采样</el-button></template></el-table-column>
        </el-table>
        <el-pagination v-model:current-page="windowsPage" layout="prev, pager, next" :page-size="10" :total="windows.length" />
      </section>
    </template>
    <el-dialog v-model="dialog" :title="detailTitle" width="min(900px, 95vw)">
      <el-table :data="detailRows">
        <el-table-column label="记录" prop="key" min-width="130" />
        <el-table-column label="采集时间" min-width="160"><template #default="{row}">{{date(row.captured_at)}}</template></el-table-column>
        <el-table-column v-for="(name,key) in metrics" :key="key" :label="name" :prop="key" min-width="82" />
        <el-table-column label="处理原因" min-width="150"><template #default="{row}">{{reasons[row.reason] ?? '有效采样'}}</template></el-table-column>
      </el-table>
      <el-pagination v-model:current-page="detailPage" layout="prev, pager, next" :page-size="10" :total="detail.length" />
    </el-dialog>
  </div>
</template>

<style scoped>
.analysis {display:grid;gap:18px;min-width:0;color:#273e34}
.analysis-config,.analysis-section {padding:22px 24px;background:#fff;border:1px solid #e0e7e3;border-radius:14px;min-width:0;box-shadow:0 2px 6px #18372b03}
.analysis-panel-head,.result-heading {display:flex;align-items:center;justify-content:space-between;gap:14px;margin-bottom:20px;flex-wrap:wrap}
.analysis h3 {margin:0;font-size:16px;font-weight:650}.analysis-panel-head p {margin:6px 0 0;font-size:12px;color:#748077}.section-kicker {font-size:11px;color:#7b8e82;letter-spacing:.04em}
.analysis-form {display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:18px 20px}
.analysis-form :deep(.el-form-item) {margin:0;min-width:0}.analysis-form :deep(.el-form-item__content) {gap:8px;min-width:0}.analysis-form :deep(.el-form-item__label) {font-size:12px;color:#576b5e;margin-bottom:7px;line-height:1.5}
.analysis-form :deep(.el-select),.analysis-form :deep(.el-input),.analysis-form :deep(.el-input-number) {width:100%!important;min-width:0}.analysis-form :deep(.el-range-editor) {width:100%;box-sizing:border-box;min-width:0}
.date-field {grid-column:span 2}.run-actions {grid-column:span 2;align-self:end}.analysis-form :deep(.el-form-item__content > .el-button + .el-button) {margin-left:0}.analysis-form :deep(.el-select:has(+ .el-button)) {flex:1;width:0!important}
.analysis-demo {padding:0 4px;color:#728278;font-size:12px}.analysis-demo summary {cursor:pointer;width:fit-content;padding:0 0 6px}.analysis-demo .analysis-actions {padding:10px 0}
.history-toolbar {display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;padding:6px 2px 0}.history-toolbar>div:first-child {display:flex;align-items:baseline;gap:10px}.history-toolbar .analysis-actions {margin:0}
.analysis-overview {background:linear-gradient(115deg,#f5faf7,#fff 80%);border-color:#d5e4da;border-top:3px solid #35765b}.result-heading {margin-bottom:14px}.result-heading h3 {font-size:21px;display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin-top:5px}.analysis h3 .muted {font-size:12px;font-weight:400}
.result-scope {font-size:13px;line-height:1.8;color:#4f6759}.analysis-section p {margin:10px 0}.analysis-actions {display:flex;flex-wrap:wrap;align-items:center;gap:10px 16px;margin:12px 0 0}
.metric-summary {display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:14px}.anomaly-card {background:#fff;border:1px solid #e0e7e3;border-radius:12px;padding:18px 20px;min-width:0}.anomaly-card>div {display:flex;justify-content:space-between;gap:8px;align-items:center;font-size:13px;font-weight:600}.anomaly-card p {margin:16px 0 10px;line-height:1.3}.anomaly-card strong {font-size:30px;font-weight:650;letter-spacing:-.03em;color:#254c38}.anomaly-card p span {font-size:11px;color:#7b8a80}.anomaly-card small {font-size:11px;color:#7b8a80}.anomaly-card.flagged {border-color:#eadfc9}.anomaly-card.flagged strong {color:#a77524}
.cleaning-section .analysis-actions {gap:24px}.clean-stat {min-width:130px;padding-right:24px;border-right:1px solid #e8eeea;display:grid;gap:8px}.clean-stat>span {font-size:12px;color:#75847a}.clean-stat strong {font-size:25px;line-height:1.3;font-weight:600;font-variant-numeric:tabular-nums}.clean-stat small {font-size:11px;font-weight:400;color:#75847a}.clean-stat.kept strong {color:#2e7451}.cleaning-section .el-button {margin-left:auto}
.analysis-section :deep(.el-table) {margin-top:16px;--el-table-header-bg-color:#f5f8f6;--el-table-row-hover-bg-color:#f4f9f6;font-size:13px}.analysis-section :deep(.el-table th.el-table__cell) {font-size:12px;color:#6b7c71;font-weight:500;padding:12px 0}.analysis-section :deep(.el-table td.el-table__cell) {padding:13px 0}.analysis-section :deep(.el-pagination) {justify-content:flex-end;margin-top:18px}
.analysis-evidence-digest {border:1px solid #e6ece8;background:#f7f9f8;padding:9px 12px;border-radius:6px}.analysis-evidence-digest code {overflow-wrap:anywhere;font-size:11px}
.terminal-command {display:flex;flex-wrap:wrap;gap:8px;margin-top:8px}.terminal-command input {flex:1 1 28rem;min-width:0;padding:8px 10px;border:1px solid var(--el-border-color);border-radius:6px;background:#fff;color:var(--el-text-color-primary);font-family:Consolas,monospace}
@media(max-width:1200px){.analysis-form {grid-template-columns:repeat(2,minmax(0,1fr))}.metric-summary {grid-template-columns:repeat(2,minmax(0,1fr))}.date-field {order:1}.run-actions {order:2}}
@media(max-width:650px){.analysis-config,.analysis-section {padding:16px}.analysis-form {grid-template-columns:minmax(0,1fr)}.date-field,.run-actions {grid-column:auto}.analysis-panel-head {margin-bottom:16px}.analysis-panel-head>.section-kicker {display:none}.anomaly-card {padding:14px 12px}.anomaly-card>div {flex-wrap:wrap}.anomaly-card strong {font-size:26px}.clean-stat {min-width:80px;padding-right:12px}.cleaning-section .analysis-actions {gap:14px}.history-toolbar .el-select {max-width:100%;flex:1}.history-toolbar .analysis-actions {width:100%}.result-heading h3 {font-size:18px}.cleaning-section .el-button {margin-left:0}}
</style>
