<script setup>
import {computed, ref, watch} from 'vue'
import QRCode from 'qrcode'
import {time} from '../api.mjs'

const props=defineProps({receipt:{type:Object,required:true},api:{type:Function,required:true},})
const tx=computed(()=>props.receipt.transaction)
const header=computed(()=>props.receipt.header)
const proofUrl=computed(()=>{
  const url=new URL('index.html',new URL('/desktop/',location.origin))
  url.searchParams.set('proof',header.value.tx_id)
  return url.href
})
const qr=ref(''),qrError=ref(''),result=ref(null),busy=ref(false),error=ref(''),filename=ref('')
watch(proofUrl,async (url,_,onCleanup)=>{
  let active=true
  onCleanup(()=>{active=false})
  qr.value='';qrError.value=''
  try {const png=await QRCode.toDataURL(url,{width:144,margin:2})
    if(active)qr.value=png
  }catch{if(active)qrError.value='二维码生成失败，请使用核验链接'}
},{immediate:true})

async function verify(event){
  const file=event.target.files?.[0]
  if(!file)return
  event.target.value=''
  result.value=null;error.value='';filename.value=file.name
  if(file.size>8*1024*1024){error.value='请选择 8 MiB 以内的文件';return}
  busy.value=true
  try{result.value=await props.api('/report-proofs/'+header.value.tx_id+'/verify',{method:'POST',body:file})}
  catch(e){error.value=e.message}
  finally{busy.value=false}
}
function downloadReceipt(){
  const url=URL.createObjectURL(new Blob([JSON.stringify(props.receipt,null,2)],{type:'application/json'}))
  const a=document.createElement('a');a.href=url;a.download='receipt-'+header.value.tx_id+'.json';a.click()
  setTimeout(()=>URL.revokeObjectURL(url),1000)
}
</script>
<template>
  <section class="receipt panel">
    <div class="section-heading"><h2>区块凭证</h2><el-tag type="success">节点签名已验证</el-tag></div>
    <div class="receipt-columns">
      <div>
        <p><strong>{{tx.batch_code}}</strong> · {{tx.date}} · {{tx.period==='week'?'七日报告':'日报'}} · {{tx.format.toUpperCase()}} v{{tx.version}}</p>
        <dl><dt>区块高度</dt><dd>#{{header.height}}</dd><dt>签发时间</dt><dd>{{time(tx.issued_at)}}</dd>
          <dt>交易编号</dt><dd><code>{{header.tx_id}}</code></dd>
          <dt>文件 SHA-256</dt><dd><code>{{tx.file_sha256}}</code></dd></dl>
        <details><summary>签名与前块链接</summary><dl><dt>本区块哈希</dt><dd><code>{{receipt.block_hash}}</code></dd>
          <dt>前块哈希</dt><dd><code>{{header.previous}}</code></dd><dt>节点公钥</dt><dd><code>{{header.authority}}</code></dd>
          <dt>Ed25519 签名</dt><dd><code>{{receipt.signature}}</code></dd></dl></details>
      </div>
      <div class="share"><img v-if="qr" :src="qr" alt="此版本报告的核验二维码" width="132" height="132"><small v-if="qrError">{{qrError}}</small>
        <a :href="proofUrl" target="_blank" rel="noopener">打开独立核验页 ↗</a>
        <a v-if="qr" :href="qr" :download="'proof-'+header.tx_id+'.png'">下载随报告附送的二维码</a>
        <el-button size="small" @click="downloadReceipt">下载签名凭证</el-button></div>
    </div>
    <div class="file-check"><div><h3>核验手中的文件</h3><p>选择收到的原始文件，与此版本的链上摘要逐字节比对。上限 8 MiB。</p></div>
      <label :class="['pick',{disabled:busy}]">{{busy?'核验中…':'选择文件核验'}}<input type="file" :disabled="busy" @change="verify"></label></div>
    <el-alert v-if="error" :title="error" type="error" :closable="false"/>
    <div v-if="result" :class="['verdict',result.matched?'match':'different']" role="status">
      <strong>{{result.matched?'文件与存证一致':'文件与存证不一致'}}</strong><span>{{filename}} · {{result.size}} 字节</span>
      <code>{{result.actual}}</code></div>
  </section>
</template>
<style scoped>
.receipt-columns{display:grid;grid-template-columns:minmax(0,1fr) 156px;gap:24px}.receipt h3{margin:0}.receipt p{color:#486359}.receipt dl{display:grid;grid-template-columns:100px minmax(0,1fr);gap:9px;margin:14px 0;font-size:13px}.receipt dd{margin:0}.receipt dt,.file-check p{color:#53665d}.receipt code{font-family:Consolas,monospace;overflow-wrap:anywhere}.share{display:flex;align-items:center;flex-direction:column;gap:8px}.share a{font-size:13px;color:#12634b}.receipt summary{cursor:pointer;color:#246149;font-weight:600}.file-check{display:flex;align-items:center;justify-content:space-between;gap:12px;border-top:1px solid #dce6df;margin-top:20px;padding:18px 0 8px}.file-check p{margin:5px 0;font-size:13px}.pick{position:relative;display:inline-flex;border:1px solid #487c64;color:#175a41;padding:8px 15px;border-radius:7px;white-space:nowrap;cursor:pointer}.pick input{position:absolute;inset:0;width:100%;opacity:0;cursor:pointer}.pick:focus-within{outline:2px solid #246149}.disabled{opacity:.6}.verdict{display:grid;gap:5px;padding:13px;border-radius:8px;margin-top:8px}.match{background:#e5f4eb;color:#165739}.different{background:#fff1e3;color:#814214}.verdict span,.verdict code{font-size:12px}@media(max-width:650px){.receipt-columns{grid-template-columns:1fr}.share{align-items:flex-start}.file-check{align-items:flex-start;flex-direction:column}.receipt dl{grid-template-columns:82px minmax(0,1fr)}}
</style>
