<script setup>
import {onMounted, ref} from 'vue'
import {createClient} from '../api.mjs'
import ProofReceipt from './ProofReceipt.vue'
const props=defineProps({txId:String})
const api=createClient({getToken:()=>null,onUnauthorized:()=>{}})
const receipt=ref(null),error=ref('')
onMounted(async()=>{
  try{
    if(!/^[a-f0-9]{64}$/.test(props.txId))throw new Error('核验链接的交易编号无效')
    receipt.value=await api('/report-proofs/'+props.txId)
  }catch(e){error.value=e.message}
})
</script>
<template><main class="public-proof"><h1>批次报告核验</h1><p>菇智未来 · 单节点许可链</p>
  <ProofReceipt v-if="receipt" :receipt="receipt" :api="api"/>
  <el-alert v-else-if="error" :title="error" type="error" :closable="false"/>
  <p v-else role="status">正在校验签名和区块链接…</p></main></template>
<style scoped>.public-proof{max-width:940px;margin:5vh auto;padding:20px;color:#193d30}.public-proof>p{color:#50675d}.public-proof .panel{background:white;padding:clamp(16px,4vw,34px);border:1px solid #d5e4da;border-radius:16px}</style>
