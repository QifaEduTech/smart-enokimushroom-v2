<script setup>
import { ref, watch } from 'vue'
import { ElMessage } from 'element-plus'

const props = defineProps({api: Function, reports: Array, canWrite: Boolean, batchId: Number})
const report = ref(null), receipts = ref([]), active = ref(null), busy = ref(false), status = ref(null)
const format = ref('html')
watch(() => props.batchId, () => { report.value = null; receipts.value = []; active.value = null; status.value = null })

async function perform(action) {
  busy.value = true
  try { await action() } catch (error) { if (error.name !== 'AbortError') ElMessage.error(error.message) }
  finally { busy.value = false }
}
function resetVerification() { active.value = null; status.value = null }
async function load() { receipts.value = await props.api(`/reports/${report.value}/seals`) }
function changeReport() { resetVerification(); receipts.value = []; if (report.value) perform(load) }
function issue() {
  perform(async () => {
    const receipt = await props.api(`/reports/${report.value}/seals`, {method: 'POST', body: {format: format.value}})
    await load()
    active.value = receipt.transaction_id
    status.value = null
    ElMessage.success(receipt.created ? '报告已签发' : '已复用现有凭证')
  })
}
function verify() {
  perform(async () => { status.value = await props.api(`/public/report-seals/${active.value}`) })
}
function checkFile(event) {
  const file = event.target.files[0]
  event.target.value = ''
  if (!file) return
  perform(async () => {
    const form = new FormData()
    form.append('file', file)
    status.value = await props.api(`/public/report-seals/${active.value}/verify`, {method: 'POST', body: form})
  })
}
function download() {
  perform(async () => {
    const item = receipts.value.find(row => row.transaction_id === active.value)
    const blob = await props.api(`/report-seals/${active.value}/file`, {blob: true})
    const url = URL.createObjectURL(blob)
    const anchor = document.createElement('a')
    anchor.href = url
    anchor.download = `report-${report.value}-v${item.transaction.version}.${item.transaction.format}`
    anchor.click()
    URL.revokeObjectURL(url)
  })
}
</script>

<template>
  <section class="panel">
    <h2>报告存证</h2>
    <el-form inline @submit.prevent>
      <el-form-item label="事实报告"><el-select v-model="report" :disabled="busy" aria-label="事实报告" style="width:240px" @change="changeReport">
        <el-option v-for="row in reports" :key="row.id" :value="row.id" :label="`#${row.id} · ${row.date} · ${row.period === 'day' ? '日报' : '七日报告'}`" />
      </el-select></el-form-item>
      <el-form-item v-if="canWrite" label="签发格式"><el-select v-model="format" :disabled="busy" style="width:100px"><el-option label="HTML" value="html"/><el-option label="CSV" value="csv"/></el-select></el-form-item>
      <el-button v-if="canWrite" type="primary" :disabled="!report || busy" @click="issue">签发凭证</el-button>
    </el-form>
    <el-table :data="receipts" empty-text="请选择一份报告查看签发记录">
      <el-table-column label="版本" prop="transaction.version" width="80" />
      <el-table-column label="格式" prop="transaction.format" width="85" />
      <el-table-column label="交易 ID" prop="transaction_id" min-width="190" show-overflow-tooltip />
      <el-table-column label="关联指令" min-width="125"><template #default="{row}">{{row.transaction.command_ids.join(', ') || '—'}}</template></el-table-column>
      <el-table-column width="105"><template #default="{row}"><el-button link type="primary" :disabled="busy" @click="active = row.transaction_id; status = null">核验入口</el-button></template></el-table-column>
    </el-table>
    <div v-if="active" class="receipt-detail">
      <p>交易 ID <code>{{active}}</code></p>
      <div class="button-row">
        <el-button :loading="busy" @click="verify">核验凭证</el-button>
        <el-button :disabled="busy" @click="download">下载签发原件</el-button>
        <label v-if="!busy" class="file-button secondary">上传文件核验<input type="file" @change="checkFile" /></label>
      </div>
      <el-alert v-if="status" :type="status.verified ? 'success' : 'error'" :closable="false" show-icon :title="status.verified ? '核验通过' : '核验失败'" />
      <p v-if="status">文件 {{status.file_valid ? '一致' : '异常'}} · 签名 {{status.signature_valid ? '通过' : '异常'}} · 报告链 {{status.chain_valid ? '通过' : '异常'}}</p>
    </div>
  </section>
</template>
<style scoped>
.receipt-detail{margin-top:16px}.receipt-detail code{overflow-wrap:anywhere}.receipt-detail .el-alert{margin-top:10px}
</style>
