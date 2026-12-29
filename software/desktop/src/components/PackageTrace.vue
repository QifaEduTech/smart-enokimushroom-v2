<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { time, label } from '../api.mjs'

const props = defineProps({api: Function, batchId: Number, canWrite: Boolean})
const emit = defineEmits(['open-analysis'])
const path = computed(() => `/batches/${props.batchId}/trace`)
const rows = ref({}), busy = ref(false), detail = ref(null), qr = ref('')
const mode = ref('harvests'), product = ref('白灵菇'), mock = ref(true), weight = ref(1), passed = ref(true), note = ref('')
const analysisId = ref(undefined), commandId = ref(undefined), transactionId = ref('')
const origin = ref(window.location.origin)
let revision = 0, pending = null
const counts = computed(() => ({harvest: rows.value.trace_harvest?.length || 0, inspection: rows.value.trace_inspection?.length || 0, packages: rows.value.trace_package?.length || 0}))
const kinds = {telemetry: '遥测', growth: '生长记录', trace_harvest: '采收', trace_inspection: '质检'}
const evidenceTimes = entry => entry.kind === 'sample' ? `${time(entry.captured_at)} · ${label(entry.source)} · ${label(entry.quality)}` : `${time(entry.start_time)} 至 ${time(entry.end_time)} · 已读取 ${entry.loaded_records ?? '—'} 条`

function clearQR() { if (qr.value) URL.revokeObjectURL(qr.value); qr.value = '' }
onBeforeUnmount(clearQR)
watch(() => props.batchId, id => {
  ++revision
  pending = null
  busy.value = false
  rows.value = {}
  detail.value = null
  analysisId.value = undefined
  commandId.value = undefined
  transactionId.value = ''
  clearQR()
  if (id) perform(refresh)
}, {immediate: true})

async function perform(action) {
  const current = revision
  busy.value = true
  try { await action(current) }
  catch (error) { if (current === revision && error.name !== 'AbortError') ElMessage.error(error.message) }
  finally { if (current === revision) busy.value = false }
}
async function refresh(current) {
  const result = await props.api(path.value)
  if (current === revision) rows.value = result
}
async function loadPackage(code, current) {
  clearQR()
  const result = await props.api(`${path.value}/packages/${code}`)
  if (current === revision) detail.value = result
}
function register() {
  if (busy.value || !props.batchId || !props.canWrite) return
  const slot = mode.value
  const data = slot === 'harvests' ? {weight_kg: weight.value, note: note.value} : slot === 'inspections'
    ? {passed: passed.value, note: note.value} : {product: product.value.trim(), mock: mock.value, analysis_id: analysisId.value,
      command_id: commandId.value, transaction_id: transactionId.value.trim() || null}
  const fingerprint = JSON.stringify({slot, data})
  if (fingerprint !== pending?.fingerprint) {
    // Some classroom installations are opened over plain HTTP on the LAN.
    const requestId = [...window.crypto.getRandomValues(new Uint8Array(16))].map(byte => byte.toString(16).padStart(2, '0')).join('')
    pending = {fingerprint, requestId}
  }
  perform(async current => {
    const row = await props.api(`${path.value}/${slot}`, {method: 'POST', body: {...data, request_id: pending.requestId}})
    if (current !== revision) return
    pending = null
    await refresh(current)
    if (slot === 'packages') await loadPackage(row.label.code, current)
    if (current === revision) ElMessage.success(slot === 'packages' ? '包装已发布' : '登记已保存')
  })
}
function makeQR() {
  perform(async current => {
    const code = detail.value.label.code
    const blob = await props.api(`${path.value}/packages/${code}/qr?${new URLSearchParams({origin: origin.value})}`, {blob: true})
    if (current === revision && code === detail.value?.label.code) { clearQR(); qr.value = URL.createObjectURL(blob) }
  })
}
</script>

<template>
  <el-empty v-if="!batchId" description="请选择种植批次" />
  <div v-else class="trace-workspace">
    <header class="trace-heading"><div><h2>包装溯源</h2><p>登记采收与质检，发布包装码并核对关联记录。</p></div><div class="trace-actions"><el-button :loading="busy" @click="perform(refresh)">刷新登记</el-button><a class="consumer-link" href="/trace" target="_blank" rel="noopener">消费者查询 <span aria-hidden="true">↗</span></a></div></header>
    <div class="trace-counts"><article><span>近期采收登记</span><strong>{{ counts.harvest }}<small> 条</small></strong></article><article><span>近期质检登记</span><strong>{{ counts.inspection }}<small> 条</small></strong></article><article><span>近期发布包装</span><strong>{{ counts.packages }}<small> 个</small></strong></article></div>
    <section v-if="canWrite" class="trace-panel registration-panel"><div class="panel-heading"><div><h3>生产登记</h3><p>先登记采收及合格质检，再发布包装码。</p></div><span class="step-label">01 / 登记与发布</span></div>
      <el-radio-group v-model="mode" :disabled="busy" aria-label="登记类型" class="registration-tabs"><el-radio-button value="harvests">采收登记</el-radio-button><el-radio-button value="inspections">质量检验</el-radio-button><el-radio-button value="packages">包装发布</el-radio-button></el-radio-group>
      <el-form class="trace-form" label-position="top" @submit.prevent="register"><fieldset class="trace-fields" :disabled="busy" :inert="busy || undefined" aria-label="生产登记参数">
        <el-form-item v-if="mode === 'harvests'" label="采收重量（kg）"><el-input-number v-model="weight" :min="0.001" :precision="3" /></el-form-item>
        <el-form-item v-if="mode === 'inspections'" label="质检结论"><el-select v-model="passed"><el-option label="合格" :value="true"/><el-option label="不合格" :value="false"/></el-select></el-form-item>
        <el-form-item v-if="mode !== 'packages'" label="内部备注" class="note-field"><el-input v-model="note" maxlength="400" placeholder="填写本次登记的补充信息（可选）" /></el-form-item>
        <template v-else>
          <el-form-item label="产品名称"><el-input v-model="product" maxlength="80" /></el-form-item>
          <el-form-item label="标签来源"><div class="demo-field"><el-switch v-model="mock" /><span>{{ mock ? '演示标签' : '按生产记录核定' }}</span></div></el-form-item>
          <el-form-item label="分析编号（可选）"><el-input-number v-model="analysisId" :min="1" /></el-form-item>
          <el-form-item label="指令记录编号（可选）"><el-input-number v-model="commandId" :min="1" /></el-form-item>
          <el-form-item label="报告交易 ID（可选）" class="transaction-field"><el-input v-model="transactionId" maxlength="64" placeholder="与指令记录配套的报告交易 ID" /></el-form-item>
        </template>
        <div class="registration-footer"><p>{{ mode === 'packages' ? '联合验收时，同时填写指令记录编号和报告交易 ID。' : '内部备注仅供管理人员回查，不在消费者页面公开。' }}</p><el-button type="primary" @click="register" :loading="busy">{{mode === 'packages' ? '发布包装码' : '保存登记'}}</el-button></div>
      </fieldset></el-form>
    </section>
    <section class="trace-panel records-panel"><div class="panel-heading"><div><h3>已发布包装</h3><p>选择包装，核对赋码时的数据与事件链。</p></div><span class="step-label">02 / 包装档案</span></div>
      <el-table :data="rows.trace_package || []" empty-text="暂无包装登记，完成采收与合格质检后可发布包装码" highlight-current-row>
        <el-table-column label="包装码" min-width="245"><template #default="{row}"><span class="table-code">{{ row.label.code }}</span></template></el-table-column><el-table-column label="产品" prop="label.product" min-width="120" />
        <el-table-column label="来源" width="100"><template #default="{row}"><el-tag :type="row.label.source === 'demo' ? 'warning' : 'info'" size="small" effect="plain">{{ row.label.source === 'demo' ? '演示数据' : '生产登记' }}</el-tag></template></el-table-column>
        <el-table-column label="截止记录" min-width="110"><template #default="{row}">#{{ row.scope.cutoff }}</template></el-table-column><el-table-column label="记录数" prop="scope.total" min-width="90" />
        <el-table-column label="操作" width="108"><template #default="{row}"><el-button :disabled="busy" link type="primary" @click="perform(current => loadPackage(row.label.code, current))">核验详情</el-button></template></el-table-column>
      </el-table>
    </section>
    <section v-if="detail" class="trace-panel detail-panel"><div class="panel-heading"><div><h3>包装核验详情</h3><p class="detail-code">{{detail.label.code}}</p></div><el-tag :type="detail.verified ? 'success' : 'danger'" effect="plain">{{detail.verified ? '核验通过' : '核验异常'}}</el-tag></div>
      <div class="detail-layout"><div class="detail-main">
        <div class="verification-cards"><article :class="{invalid:!detail.data_valid}"><span>原始记录</span><strong>数据摘要{{detail.data_valid ? '一致' : '异常'}}</strong></article><article :class="{invalid:!detail.chain_valid}"><span>包装事件链</span><strong>事件链{{detail.chain_valid ? '通过' : '异常'}}</strong></article></div>
        <p class="scope-caption">截止记录 #{{detail.scope.cutoff}} · 共 {{detail.scope.total}} 条</p>
        <div class="trace-actions"><el-tag v-for="(name, key) in kinds" :key="key" type="info" effect="plain">{{name}} {{detail.scope.counts[key] || 0}}</el-tag></div>
        <div v-if="detail.links.analysis_id || detail.links.command_id || detail.handoff" class="linked-records"><h4>关联业务记录</h4>
          <template v-if="detail.links.command_id"><p>指令记录 #{{detail.links.command_id}} · {{detail.command?.command_id}} · {{label(detail.command?.status)}}</p><p>报告交易 <code>{{detail.links.transaction_id}}</code></p></template>
          <template v-if="detail.handoff"><p>AI 交接 #{{detail.links.handoff_id}} · 本轮消息 #{{detail.handoff.turn_id}}</p><ul><li v-for="entry in detail.handoff.evidence" :key="entry.evidence_id">{{entry.evidence_id}} · {{evidenceTimes(entry)}}</li></ul></template>
          <template v-if="detail.links.history_evidence"><p>本次分析使用 {{detail.links.history_evidence.evidence_id}} 的 {{detail.links.history_evidence.loaded_records}} 条原始明细</p><p>输入摘要 <code>{{detail.links.history_evidence.input_digest}}</code></p></template>
          <p v-if="detail.links.analysis_id"><el-button link type="primary" @click="emit('open-analysis', detail.links.analysis_id)">查看分析 #{{detail.links.analysis_id}}</el-button> <span>{{detail.analysis?.digest_valid ? '摘要一致' : '摘要异常'}}</span></p>
        </div>
        <details class="digest-details"><summary>查看数据摘要</summary><code>{{detail.digest}}</code></details>
      </div><aside class="share-panel"><h4>消费者查询与分享</h4><p>生成包装二维码，供消费者查询对应档案。</p><a class="consumer-link" :href="`/trace/${detail.label.code}`" target="_blank" rel="noopener">打开消费者页面 <span aria-hidden="true">↗</span></a>
        <label for="trace-origin">手机访问地址</label><el-input id="trace-origin" v-model="origin" aria-label="手机访问地址" placeholder="手机可访问的系统地址"/><p class="address-help">扫码设备需能访问此地址。</p><el-button :loading="busy" @click="makeQR">{{ qr ? '重新生成二维码' : '生成二维码' }}</el-button><div v-if="qr" class="qr-preview"><img :src="qr" width="168" height="168" alt="包装溯源二维码" /><span>扫码查看此包装档案</span></div>
      </aside></div>
    </section>
    <section class="trace-panel registration-history"><el-collapse><el-collapse-item title="采收与质检记录" name="records">
      <h4>采收登记</h4><el-table :data="rows.trace_harvest || []" empty-text="暂无采收登记"><el-table-column label="采收编号" prop="id"/><el-table-column label="重量（kg）" prop="request.weight_kg"/><el-table-column label="备注" prop="request.note"/></el-table>
      <h4>质量检验</h4><el-table :data="rows.trace_inspection || []" empty-text="暂无质检登记"><el-table-column label="质检编号" prop="id"/><el-table-column label="质检结论"><template #default="{row}"><el-tag :type="row.request.passed ? 'success' : 'danger'" size="small" effect="plain">{{row.request.passed ? '合格' : '不合格'}}</el-tag></template></el-table-column><el-table-column label="备注" prop="request.note"/></el-table>
    </el-collapse-item></el-collapse></section>
  </div>
</template>
<style scoped>
.trace-workspace{display:grid;gap:18px;min-width:0;color:#283e33}.trace-heading{display:flex;justify-content:space-between;align-items:center;gap:16px;flex-wrap:wrap}.trace-heading h2{font-size:19px;margin:0}.trace-heading p,.panel-heading p{margin:6px 0 0;font-size:12px;color:#7b8c80;line-height:1.8}.trace-actions{display:flex;flex-wrap:wrap;align-items:center;gap:10px 12px}.consumer-link{display:inline-flex;align-items:center;gap:12px;color:#2b6e50;font-size:13px;text-decoration:none;padding:8px 12px;border:1px solid #d5e4da;border-radius:8px;background:#f9fcfa}.consumer-link:hover{background:#edf5ef;border-color:#a8c8b4}.consumer-link span{font-size:16px}.trace-counts{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:15px}.trace-counts article{border:1px solid #e0e8e2;border-radius:12px;background:#fff;padding:18px 22px;display:flex;justify-content:space-between;align-items:center;gap:10px}.trace-counts span{font-size:12px;color:#708476}.trace-counts strong{font-size:26px;font-weight:600;color:#2d5f46;font-variant-numeric:tabular-nums}.trace-counts small{font-size:11px;font-weight:400;color:#8a9a8e}.trace-panel{padding:22px 24px;border:1px solid #e0e8e2;border-radius:14px;background:#fff;min-width:0}.panel-heading{display:flex;align-items:center;justify-content:space-between;gap:14px;margin-bottom:20px;flex-wrap:wrap}.panel-heading h3{margin:0;font-size:16px}.step-label{font-size:11px;color:#8b9e8e}.registration-tabs{margin-bottom:22px}.trace-fields{border:0;padding:0;margin:0;min-width:0;display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:18px 20px}.trace-form :deep(.el-form-item){margin:0;min-width:0}.trace-form :deep(.el-form-item__label){font-size:12px;color:#63796b;line-height:1.5;margin-bottom:8px}.trace-form :deep(.el-input-number),.trace-form :deep(.el-select){width:100%}.note-field,.transaction-field{grid-column:span 2}.registration-footer{grid-column:1/-1;border-top:1px solid #edf1ee;padding-top:17px;display:flex;align-items:center;justify-content:space-between;gap:15px}.registration-footer p{font-size:12px;color:#8a998d;line-height:1.7;margin:0}.demo-field{display:flex;align-items:center;gap:10px;color:#809185;font-size:12px}.trace-panel :deep(.el-table){--el-table-header-bg-color:#f5f8f6;--el-table-row-hover-bg-color:#f5f9f6;font-size:13px}.trace-panel :deep(.el-table th.el-table__cell){font-size:12px;color:#6c8072;font-weight:500;padding:11px 0}.trace-panel :deep(.el-table td.el-table__cell){padding:12px 0}.table-code,.detail-code{font-family:Consolas,monospace;font-size:12px;overflow-wrap:anywhere}.detail-panel{border-top:3px solid #4e8565}.detail-layout{display:grid;grid-template-columns:minmax(0,1fr) 290px;gap:26px}.detail-main{min-width:0}.verification-cards{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}.verification-cards article{border:1px solid #dce9df;border-radius:10px;padding:17px;background:#f6faf7;display:grid;gap:8px}.verification-cards span{font-size:11px;color:#809686}.verification-cards strong{font-size:16px;font-weight:600;color:#387451}.verification-cards .invalid{border-color:#e8ccbc;background:#fff8f2}.verification-cards .invalid strong{color:#a46c3d}.scope-caption{font-size:12px;color:#7d9081;line-height:1.8;margin:18px 0 10px}.linked-records{padding-top:18px;margin-top:20px;border-top:1px solid #e8eee9}.trace-workspace h4{font-size:13px;font-weight:600;margin:0 0 12px;color:#4a6855}.linked-records p,.linked-records li{font-size:12px;line-height:1.85;color:#75897c;overflow-wrap:anywhere}.linked-records ul{padding-left:20px}.trace-workspace code{overflow-wrap:anywhere;font-size:11px}.digest-details{font-size:12px;padding:14px 0 0;color:#78917f;margin-top:18px;border-top:1px solid #e8eee9}.digest-details summary{cursor:pointer}.digest-details code{display:block;padding:12px;background:#f7f9f7;border-radius:6px;margin-top:10px}.share-panel{background:#f8faf8;border:1px solid #e5ece6;border-radius:12px;padding:20px;min-width:0}.share-panel p{font-size:12px;line-height:1.8;color:#809285;margin:0 0 14px}.share-panel .consumer-link{margin-bottom:20px;background:white}.share-panel label{display:block;font-size:12px;color:#6f8476;margin-bottom:8px}.share-panel .address-help{font-size:11px;margin:7px 0 14px}.qr-preview{display:grid;justify-items:center;padding:16px 0 0;gap:8px}.qr-preview img{border:1px solid #e1e9e2;border-radius:8px;max-width:100%;height:auto}.qr-preview span{font-size:11px;color:#7a907f}.registration-history{padding-top:5px;padding-bottom:5px}.registration-history :deep(.el-collapse){border:0}.registration-history :deep(.el-collapse-item__header){border:0;font-weight:600;color:#506c59}.registration-history :deep(.el-collapse-item__wrap){border:0}.registration-history h4{margin:18px 0 12px}
@media(max-width:1050px){.trace-fields{grid-template-columns:repeat(2,minmax(0,1fr))}.note-field{grid-column:auto}.detail-layout{grid-template-columns:minmax(0,1fr)}.share-panel{display:block}.qr-preview{justify-items:start}.trace-counts article{padding:16px}}
@media(max-width:600px){.trace-panel{padding:18px 16px}.trace-counts{gap:8px}.trace-counts article{padding:12px;display:grid;gap:7px}.trace-counts span{font-size:11px}.trace-counts strong{font-size:24px}.trace-fields{grid-template-columns:minmax(0,1fr)}.note-field,.transaction-field{grid-column:auto}.step-label{display:none}.registration-footer{align-items:flex-start;flex-direction:column}.verification-cards article{padding:13px}.verification-cards strong{font-size:14px}.trace-heading .trace-actions{width:100%}.registration-tabs :deep(.el-radio-button__inner){padding:9px 12px}.registration-history{padding-top:5px;padding-bottom:5px}}
</style>
