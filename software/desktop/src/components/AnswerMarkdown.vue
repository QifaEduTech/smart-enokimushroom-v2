<script setup>
import { computed, defineComponent, h } from 'vue'
import { answerBlocks, inlineTokens } from '../answer-format.mjs'
const props = defineProps({ text: String, evidence: Array })
const emit = defineEmits(['citation'])
const blocks = computed(() => answerBlocks(props.text))
const Inline = defineComponent({
  props: { tokens: Array },
  setup: p => () => p.tokens.map(token => {
    if (token.type === 'citation' && props.evidence?.some(e => `[${e.id}]` === token.text)) {
      return h('button', {class:'citation', 'aria-label':`查看依据 ${token.text}`, onClick:() => emit('citation', token)}, token.text)
    }
    if (token.type === 'link') return h('a', {href:token.href, target:'_blank', rel:'noopener noreferrer'}, token.text)
    if (token.type === 'strong') return h('strong', {}, inlineTokens(token.text).map(t => t.type === 'citation'
      ? h(Inline, {tokens:[t]}) : t.text))
    return h(({code:'code', em:'em'})[token.type] || 'span', {}, token.text)
  })
})
</script>

<template>
  <div class="markdown-answer">
    <template v-for="(block, index) in blocks" :key="index">
      <component :is="`h${block.level}`" v-if="block.type === 'heading'"><Inline :tokens="block.tokens" /></component>
      <p v-else-if="block.type === 'paragraph'"><Inline :tokens="block.tokens" /></p>
      <component :is="block.ordered ? 'ol' : 'ul'" v-else-if="block.type === 'list'" :start="block.ordered ? block.start : undefined">
        <li v-for="(item, i) in block.items" :key="i" :style="{marginLeft: `${Math.min(item.depth, 4) * 16}px`}"><Inline :tokens="item.tokens" /></li>
      </component>
      <blockquote v-else-if="block.type === 'quote'"><Inline :tokens="block.tokens" /></blockquote>
      <div v-else-if="block.type === 'table'" class="table-scroll" tabindex="0" role="region" aria-label="回答数据表格">
        <table><thead><tr><th v-for="(cell, i) in block.headers" :key="i"><Inline :tokens="cell" /></th></tr></thead>
          <tbody><tr v-for="(row, i) in block.rows" :key="i"><td v-for="(cell, j) in row" :key="j"><Inline :tokens="cell" /></td></tr></tbody>
        </table>
      </div>
      <figure v-else-if="block.type === 'code'" class="code-block"><figcaption>{{ block.language || '纯文本' }}</figcaption><pre><code>{{ block.text }}</code></pre></figure>
      <hr v-else-if="block.type === 'rule'">
    </template>
  </div>
</template>

<style scoped>
.markdown-answer {font-size:15px;line-height:1.85;color:#283832;overflow-wrap:anywhere}
.markdown-answer > :first-child {margin-top:0}.markdown-answer > :last-child {margin-bottom:0}
.markdown-answer :is(h1,h2,h3,h4) {color:#172e26;font-weight:650;line-height:1.5;margin:26px 0 10px;letter-spacing:0}
.markdown-answer h1 {font-size:22px}.markdown-answer h2 {font-size:19px}.markdown-answer h3 {font-size:17px}.markdown-answer h4 {font-size:15px}
p {margin:12px 0;white-space:pre-line}ul,ol {padding-left:24px;margin:12px 0}li {padding-left:3px;margin:7px 0}li::marker {color:#4e7463;font-weight:600}
:deep(strong) {font-weight:650;color:#172e26}:deep(a) {color:#226f57;text-underline-offset:3px}
:deep(code) {font-family:Consolas,monospace;font-size:.88em;background:#f0f3f2;padding:2px 5px;border-radius:4px;color:#3d5d50}
:deep(.citation) {display:inline-flex;align-items:center;vertical-align:baseline;margin:0 3px;padding:0 5px;border:1px solid #dce9e2;border-radius:5px;background:#f0f7f3;color:#296b50;font-family:inherit;font-size:11px;font-weight:600;line-height:1.65;cursor:pointer}
:deep(.citation:hover) {background:#e0eee6}:deep(.citation:focus-visible),.table-scroll:focus-visible {outline:2px solid #398361;outline-offset:2px}
blockquote {margin:16px 0;padding:10px 16px;border-left:3px solid #91b6a4;background:#f6f8f7;color:#52675e;border-radius:0 8px 8px 0}
.table-scroll {max-width:100%;overflow:auto;margin:18px 0;border:1px solid #dfe7e2;border-radius:10px}
table {border-collapse:collapse;width:100%;font-size:13px;line-height:1.7;text-align:left}th,td {padding:11px 14px;border-bottom:1px solid #e7ece9;min-width:100px}th {background:#f3f7f5;font-weight:600;color:#3a5146}tr:last-child td {border-bottom:0}tbody tr:nth-child(even) {background:#fafcfb}
.code-block {margin:18px 0;border:1px solid #e0e6e3;border-radius:10px;overflow:hidden;background:#f6f8f7}.code-block figcaption {padding:6px 14px;background:#edf1ef;font-size:11px;color:#66786d}.code-block pre {margin:0;padding:14px 16px;overflow:auto;line-height:1.7}.code-block code {background:transparent;padding:0;color:#30463a;font-size:13px}
hr {margin:24px 0;border:0;border-top:1px solid #e6ece8}
@media(max-width:650px){.markdown-answer {font-size:14px}.markdown-answer h2 {font-size:18px}th,td {padding:9px 11px}}
</style>
