<template>
  <view v-if="answer" class="evidence">
    <view class="answer-heading"><view class="answer-icon"><AppIcon name="book" :size="17" color="#5d8049" /></view><text>回答与依据</text><text class="answer-mode">{{ modes[answer.mode] || answer.mode }}</text></view>
    <text class="answer-body" selectable>{{ answer.answer }}</text>
    <view v-for="(warning,index) in answer.warnings || []" :key="index" class="notice warning">{{ warning }}</view>
    <button v-if="answer.citations?.length" class="references-button" @click="expanded=!expanded"><AppIcon name="file" :size="15" /><text>{{ answer.citations.length }} 份引用依据</text><text>{{ expanded?'收起原文':'查看原文' }}</text><AppIcon name="chevron" :size="13" /></button>
    <text v-else class="no-evidence">未找到可引用资料，请补充文档后再核验。</text>
    <view v-if="expanded" class="references"><view v-for="(citation,index) in answer.citations || []" :key="index" class="citation"><text class="citation-title">[{{ index+1 }}] {{ citation.name || '知识文档' }} · 第 {{ citation.chunk ?? '—' }} 段</text><text class="citation-source">{{ citation.source || '未提供来源' }}</text><text class="citation-text" selectable>{{ citation.text }}</text></view></view>
  </view>
</template>
<script setup>
import { ref, watch } from 'vue'
import AppIcon from './AppIcon.vue'
const props=defineProps({ answer:Object })
const expanded=ref(false)
watch(()=>props.answer,()=>{expanded.value=false})
const modes={lexical_evidence:'关键词证据',vector_evidence:'向量检索证据',rag_generated:'RAG 生成',lexical_generated:'检索增强生成',no_evidence:'依据不足',retrieval_only:'仅检索'}
</script>
<style scoped>
.evidence{padding:17px;background:#f5f8f1;border:1px solid #e4ecd9;border-radius:14px;min-width:0}.answer-heading{display:flex;align-items:center;gap:7px}.answer-heading>text:nth-child(2){font-size:13px;font-weight:650;color:#37513b}.answer-icon{width:27px;height:27px;border-radius:8px;background:#e8f0de;display:flex;align-items:center;justify-content:center}.answer-mode{font-size:9px;margin-left:auto;color:#849975}.answer-body{display:block;white-space:pre-wrap;font-size:13px;line-height:1.85;overflow-wrap:anywhere;margin:15px 0;color:#536b50}.references-button{display:flex;align-items:center;gap:6px;width:100%;padding:11px 0 0;border-top:1px solid #e2e9dc;background:transparent;color:#718769;border-radius:0;text-align:left;min-height:34px;font-size:10px}.references-button>text:nth-child(3){margin-left:auto;color:#93a187;font-size:9px}.citation{border-top:1px solid #e0e8d7;padding:13px 0 2px;margin-top:10px}.citation-title{display:block;font-size:11px;line-height:1.6;font-weight:600;color:#5d7554}.citation-source{display:block;font-size:10px;color:#9aa68e;margin-top:4px;overflow-wrap:anywhere}.citation-text{display:block;font-size:12px;line-height:1.8;color:#6c7c60;margin-top:8px;white-space:pre-wrap;overflow-wrap:anywhere}.no-evidence{font-size:10px;color:#94a085;line-height:1.7;display:block;border-top:1px solid #e2e9dc;padding-top:10px}.notice{margin-bottom:9px}
</style>
