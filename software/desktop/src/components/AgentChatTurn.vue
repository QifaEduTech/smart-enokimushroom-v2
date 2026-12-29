<script setup>
import { time, label } from '../api.mjs'
import { ref } from 'vue'
import AnswerMarkdown from './AnswerMarkdown.vue'
const copyStatus = ref('')
async function copyAnswer(text) {
  try {
    if (navigator.clipboard?.writeText) await navigator.clipboard.writeText(text || '')
    else {
      const field = document.createElement('textarea')
      field.value = text || ''
      field.style.cssText = 'position:fixed;opacity:0;pointer-events:none'
      document.body.appendChild(field)
      try {
        field.select()
        if (!document.execCommand('copy')) throw new Error('copy failed')
      } finally { field.remove() }
    }
    copyStatus.value = '已复制'
  } catch { copyStatus.value = '复制失败，请选中文字复制' }
}

defineProps({ turn: { type: Object, required: true }, canRetry: Boolean, canHandoff: Boolean })
defineEmits(['retry', 'handoff', 'open-analysis'])
const tools = { read_current_batch: '批次与最新环境', read_environment: '环境统计', read_events: '事件记录', read_batch_analysis: '批次分析结果', search_knowledge: '知识资料' }
const metrics = [['temperature', '温度', '℃'], ['humidity', '湿度', '%RH'], ['co2', 'CO₂', 'ppm'], ['lux', '光照', 'Lux']]
const root = ref(null)
function showEvidence(token) {
  const record = [...root.value.querySelectorAll('.record')].find(el => `[${el.dataset.evidenceId}]` === token.text)
  if (!record) return
  record.parentElement.open = true
  record.open = true
  record.scrollIntoView({ behavior: 'smooth', block: 'nearest' })
}
</script>

<template>
  <article ref="root" class="turn">
    <div class="question"><header>我 <time>{{ time(turn.at) }}</time></header><p>{{ turn.message }}</p></div>
    <div class="reply">
      <header><b>种植助手</b><span>{{ turn.answer_origin === 'system_evidence' ? '基于系统数据' : turn.model }}</span><span v-if="turn.status !== 'succeeded'" class="state">{{ label(turn.status) }}</span></header>
      <AnswerMarkdown v-if="turn.status === 'succeeded'" :text="turn.answer" :evidence="turn.evidence" @citation="showEvidence" />
      <p v-else role="status">{{ turn.status === 'running' ? '正在查询与分析…' : turn.error || '本轮未完成' }}</p>
      <button v-if="canHandoff && turn.status === 'succeeded' && turn.evidence?.some(item => ['read_current_batch', 'read_environment'].includes(item.tool))" class="retry" @click="$emit('handoff', turn.id)">交接到批次分析</button>
      <button v-if="['failed', 'interrupted'].includes(turn.status)" class="retry" :disabled="!canRetry" @click="$emit('retry', turn.message)">重新填写此问题</button>
      <p v-for="(warn, i) in turn.warnings" :key="i" class="warning">{{ warn }}</p>
      <div v-if="turn.status === 'succeeded'" class="reply-actions"><button class="copy-answer" @click="copyAnswer(turn.answer)">{{ copyStatus || '复制回答' }}</button><span>回答需结合实际情况与证据核对</span></div>
      <details v-if="turn.evidence?.length" class="sources">
        <summary>查询证据 <small>{{ turn.evidence.length }} 项</small></summary>
        <details v-for="e in turn.evidence" :key="e.id" class="record" :data-evidence-id="e.id">
          <summary><b>[{{ e.id }}]</b> {{ tools[e.tool] || e.tool }} <small>{{ time(e.retrieved_at) }}</small></summary>
          <div class="record-body">
            <template v-if="e.tool === 'read_current_batch'">
              <strong>{{ e.data.batch.room }} / {{ e.data.batch.name }}</strong>
              <p>{{ e.data.batch.stage }} · {{ label(e.data.batch.source) }}<br>采样时间：{{ time(e.data.latest?.at) }} · {{ label(e.data.latest?.quality) }} · {{ e.data.sample_is_fresh ? '有效新鲜采样' : '非实时有效采样' }}</p>
              <dl><div v-for="[key, name, unit] in metrics" :key="key"><dt>{{ name }}</dt><dd>{{ e.data.latest?.[key] ?? '—' }} {{ unit }}</dd></div></dl>
              <p>{{ e.data.note }}</p>
            </template>
            <template v-else-if="e.tool === 'read_environment'">
              <p>{{ time(e.data.start_time) }} 至 {{ time(e.data.end_time) }}<br>共 {{ e.data.total_records }} 条，载入 {{ e.data.loaded_records }} 条 · {{ e.data.sources.map(label).join('、') || '无数据来源' }}</p>
              <table><thead><tr><th>指标</th><th>最小</th><th>最大</th><th>平均</th></tr></thead><tbody><tr v-for="[key, name, unit] in metrics" :key="key"><th>{{ name }} ({{ unit }})</th><td v-for="field in ['min','max','avg']" :key="field">{{ e.data.statistics[key]?.[field] ?? '—' }}</td></tr></tbody></table>
              <p>{{ e.data.note }}</p>
            </template>
            <template v-else-if="e.tool === 'read_batch_analysis'">
              <button class="retry" @click="$emit('open-analysis', {id: e.data.analysis_id, batchId: e.data.batch_id})">查看分析 #{{ e.data.analysis_id }}</button>
              <p>{{ time(e.data.start_time) }} 至 {{ time(e.data.end_time) }} · {{ e.data.source === 'demo_fixture' ? '教学模拟样本' : label(e.data.source) }}</p>
              <p>原始 {{ e.data.counts.input }} 条 · 排除 {{ e.data.counts.excluded }} 条 · 可判定 {{ e.data.counts.eligible }} / {{ e.data.counts.windows }} 窗</p>
              <dl><div v-for="metric in e.data.metrics" :key="metric.name"><dt>{{ metric.name }}</dt><dd>{{ metric.flagged_count }} 个异常窗口</dd></div></dl>
            </template>
            <template v-else-if="e.tool === 'read_events'">
              <p>{{ time(e.data.start_time) }} 至 {{ time(e.data.end_time) }} · 共 {{ e.data.total_records }} 条{{ e.data.truncated ? '，仅显示最近 20 条' : '' }}</p>
              <p v-for="item in e.data.items" :key="item.id">#{{ item.id }} · {{ time(item.at) }} · {{ label(item.status) }}<br>{{ item.reason || item.note || item.type || item.stage || '识别记录' }} {{ item.risk_level ? label(item.risk_level) : '' }}</p>
            </template>
            <template v-else-if="e.tool === 'search_knowledge'">
              <p v-if="!e.data.citations.length">没有检索到匹配资料。</p>
              <blockquote v-for="c in e.data.citations" :key="`${c.document_id}:${c.chunk}`"><strong>{{ c.name }} · 第 {{ c.chunk }} 段</strong><p>{{ c.text }}</p><small>来源：{{ c.source }}</small></blockquote>
              <p v-for="(warn,i) in e.data.warnings" :key="i" class="warning">{{ warn }}</p>
            </template>

          </div>
        </details>
      </details>
    </div>
  </article>
</template>

<style scoped>
.turn {display:grid;gap:20px;min-width:0;color:#293b33;overflow-wrap:anywhere}
.turn + .turn {margin-top:42px;padding-top:30px;border-top:1px solid #edf1ee}
.turn header {display:flex;align-items:baseline;flex-wrap:wrap;gap:8px;font-size:12px;color:#536b60}
.turn header b {font-size:13px;color:#244f40}
.turn time,.turn small {font-size:11px;color:#64786c}
.turn p,.turn pre {white-space:pre-wrap;overflow-wrap:anywhere}
.turn p {font-size:14px;line-height:1.85;margin:7px 0 0}

.question {justify-self:end;min-width:0;max-width:88%;border-radius:16px 16px 4px 16px;padding:12px 17px;background:#e8f3ec}
.question header {justify-content:flex-end}.question p {margin-top:4px}
.reply {min-width:0}.reply header {margin-bottom:16px;gap:10px}.reply header b {font-size:14px;color:#214f3e}.reply header b::before {content:"✦";display:inline-grid;place-items:center;width:26px;height:26px;margin-right:9px;border:1px solid #dce9e1;border-radius:9px;background:#edf5f0;color:#286a4c}.state {font-size:11px}
.reply .warning {border-left:2px solid #c9a25a;padding:5px 10px;color:#7c5721;background:#faf6ec;font-size:12px}
.sources {margin-top:14px;border:1px solid #e1e8e3;border-radius:10px;padding:0 14px;background:#fafcfb;font-size:13px}
summary {padding:12px 0;cursor:pointer;color:#365d49}summary small {margin-left:5px}
.record {border:1px solid #dce5de;border-radius:9px;background:#fafcf9;margin:4px 0}.record>summary,.record-body {padding:9px 12px}
.record-body {padding-top:0}.record-body p {font-size:13px}.record-body dl {display:flex;flex-wrap:wrap;gap:8px 24px}.record-body dt {font-size:12px;color:#5c7064}.record-body dd {margin:3px 0}
table {width:100%;border-collapse:collapse;margin-top:8px;table-layout:fixed;font-size:12px}th,td {padding:6px 3px;text-align:left;border-bottom:1px solid #dce5de}
blockquote {margin:8px 0;padding-left:10px;border-left:2px solid #a8c5b1}
.retry {border:0;background:transparent;color:#276447;cursor:pointer;padding:5px 0;text-decoration:underline}.retry:disabled {opacity:.5;cursor:not-allowed}
.reply-actions {display:flex;align-items:center;gap:12px;margin-top:18px;color:#8a968e;font-size:11px}.copy-answer {border:1px solid #e1e7e3;background:#fff;border-radius:6px;padding:4px 8px;color:#62776a;font:inherit;cursor:pointer}.copy-answer:hover {background:#f3f7f4}.reply-actions span {line-height:1.5}
@media(max-width:650px){.question {max-width:95%}.record-body dl {display:grid;grid-template-columns:repeat(2,minmax(0,1fr))}}
</style>
