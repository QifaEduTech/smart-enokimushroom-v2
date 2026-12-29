<script setup>
import {computed,onBeforeUnmount,reactive,ref,watch} from 'vue'
import {DocumentChecked,Connection,Files} from '@element-plus/icons-vue'
import ProofNodeMonitor from './ProofNodeMonitor.vue'
import ProofReceipt from './ProofReceipt.vue'
import {createProofDemo,proofSamples} from '../proof-node.mjs'
const proofDemo=createProofDemo()
const sample=ref(proofSamples[0]),activeSample=ref(null)
const demoActive=computed(()=>activeSample.value!==null)
const props=defineProps({api:Function,reports:Array,role:String,initialId:Number})
const emit=defineEmits(['reports'])
const id=ref(null),fmt=ref('html'),history=ref([]),selected=ref(null),reissue=ref(false)
const demoFlags=reactive({dedupe:false,version:false,tamper:false})
const demoView=ref(true),monitorOpen=ref(false)
const busy=ref(false),loading=ref(false),error=ref(''),note=ref(''),stage=ref(-1),checks=ref([])
const nodeBusy=ref(false),nodeSession=ref(0)
let revision=0
const writable=computed(()=>['admin','operator'].includes(props.role))
const receipt=computed(()=>history.value.find(r=>r.header.tx_id===selected.value))
const sceneBadges=computed(()=>[
  {key:'dedupe',on:demoFlags.dedupe,title:'① 重复提交',line:'相同内容不重复存证，复用既有凭证'},
  {key:'version',on:demoFlags.version||history.value.length>1,title:'② 版本管理',line:'内容更新自动生成新版本，历史完整保留'},
  {key:'sign',on:!!receipt.value,title:'③ 签名校验',line:'Ed25519 区块签名，动态节点可现场验证'},
  {key:'tamper',on:demoFlags.tamper,title:'④ 篡改识别',line:'修改版核验不一致，精准定位篡改痕迹'},
])
const endpoint=computed(()=>'/reports/'+id.value+'/proofs?format='+fmt.value)
const steps=[{title:'签发区块',icon:Connection},{title:'核验原件',icon:DocumentChecked},{title:'核验修改版',icon:Files}]
function startDemo(){
  if(busy.value||nodeBusy.value)return
  clearDemo();activeSample.value=sample.value;nodeSession.value++
}
function returnToFormal(){activeSample.value=null;nodeSession.value++;clearDemo()}
watch(()=>props.reports,rows=>{
  if(!rows?.some(r=>r.id===id.value))id.value=(rows?.find(r=>r.id===props.initialId)??rows?.[0])?.id??null
},{immediate:true})
function clearDemo(){stage.value=-1;checks.value=[];error.value='';note.value=''}
watch([id,fmt],async()=>{
  const current=++revision
  clearDemo();activeSample.value=null;history.value=[];selected.value=null;busy.value=false;loading.value=!!id.value
  if(!id.value)return
  try{const rows=await props.api(endpoint.value)
    if(current===revision){history.value=rows;selected.value=rows[0]?.header.tx_id}
  }catch(e){if(current===revision)error.value=e.message}
  finally{if(current===revision)loading.value=false}
},{immediate:true})
onBeforeUnmount(()=>{revision++})
function currentRun(n){if(n!==revision)throw new DOMException('上下文已切换','AbortError')}
function choose(tx){selected.value=tx;returnToFormal()}
async function issue(n){
  const result=await props.api(endpoint.value+(reissue.value?'&reissue=1':''),{method:'POST'})
  currentRun(n)
  return remember(result)
}
function remember(result){
  const block=result.receipt,tx=block.header.tx_id
  history.value=[block,...history.value.filter(b=>b.header.tx_id!==tx)]
  selected.value=tx
  if(!result.created)demoFlags.dedupe=true
  else if(tx.version>1)demoFlags.version=true
  note.value=result.created?`已写入新区块 v${tx.version}`:'文件内容相同，已复用现有凭证（勾选演示模式可强制重签）'
  return block
}
async function sign(){
  returnToFormal()
  const n=revision;busy.value=true
  try{await issue(n);nodeSession.value++}catch(e){if(n===revision)error.value=e.message}
  finally{if(n===revision)busy.value=false}
}
async function demo(){
  const n=revision;busy.value=true;clearDemo();stage.value=0
  try{
    const block=await issue(n),base='/report-proofs/'+block.header.tx_id
    nodeSession.value++
    checks.value.push({title:note.value,detail:'区块 #'+block.header.height+' · 交易 '+block.header.tx_id})
    await pause(n);stage.value=1
    const file=await props.api(base+'/file',{blob:true})
    currentRun(n)
    const original=await props.api(base+'/verify',{method:'POST',body:file})
    currentRun(n)
    if(!original.matched)throw new Error('原始快照核验失败，演示已停止')
    checks.value.push({title:'原件与存证一致',detail:'SHA-256 '+original.actual})
    await pause(n);stage.value=2
    // Append one newline to a copy. The original snapshot remains byte-exact.
    const modified=await props.api(base+'/verify',{method:'POST',body:new Blob([file,'\n'])})
    currentRun(n)
    if(modified.matched)throw new Error('修改版意外通过核验')
    checks.value.push({title:'修改版与存证不一致',detail:'副本末尾增加一个换行符 · SHA-256 '+modified.actual})
    demoFlags.tamper=true
    stage.value=3
  }catch(e){if(n===revision)error.value=e.message}
  finally{if(n===revision)busy.value=false}
}
async function pause(n){await new Promise(resolve=>setTimeout(resolve,650));currentRun(n)}
async function download(){
  const n=revision,block=receipt.value
  busy.value=true;error.value=''
  try{
    const file=await props.api('/report-proofs/'+block.header.tx_id+'/file',{blob:true});currentRun(n)
    const url=URL.createObjectURL(file),a=document.createElement('a'),tx=block.transaction
    a.href=url;a.download='report-'+tx.report_id+'-v'+tx.version+'.'+tx.format;a.click()
    setTimeout(()=>URL.revokeObjectURL(url),1000)
  }catch(e){if(n===revision)error.value=e.message}
  finally{if(n===revision)busy.value=false}
}
</script>
<template>
  <div class="chain-desk">
    <section class="panel demo-script">
      <div class="section-heading"><div><h2>岗位演示导览 · 报告存证四大核心场景</h2><p class="muted">徽章随真实操作逐一点亮，方便投屏时向评委展示验证结果。</p></div>
        <label class="view-toggle"><input type="checkbox" v-model="demoView">精简演示视图</label></div>
      <div class="scene-badges">
        <div v-for="b in sceneBadges" :key="b.key" :class="{on:b.on}"><b>{{b.title}}</b><span>{{b.line}}</span><i>{{b.on?'已验证 ✓':'待演示'}}</i></div>
      </div>
      <details class="script-notes"><summary>展开演示台词</summary>
        <ol>
          <li><b>报告存证：</b>点「签发存证」或启动「动态核验节点」，可以看到报告成功存证（已写入新区块）。</li>
          <li><b>重复提交相同数据：</b>不勾选演示模式，再次提交相同内容——系统不会重复存证，提示复用现有凭证。</li>
          <li><b>更新报告内容：</b>勾选「演示模式」重新签发——系统自动生成新版本（v2、v3…），历史版本完整保留、可随时回放。</li>
          <li><b>文件被篡改：</b>点「运行正式对照」——修改版上传核验时提示与存证不一致，精准识别篡改痕迹。</li>
        </ol>
      </details>
      <p class="boundary">技术边界：区块链保障<b>存证后</b>的数据完整性，但<b>不保证原始数据录入的真实性</b>；上述演示覆盖重复提交、版本管理、签名校验和权限控制四大核心场景（只读账号仅可查看、下载与核验，无法签发）。</p>
    </section>
    <section class="panel settings-row"><div><h2>报告与版本</h2><p v-if="!writable">只读账号可下载已签发版本并核验文件。</p></div>
      <template v-if="reports?.length"><div class="selectors">
        <label>批次报告<select v-model="id" :disabled="busy||nodeBusy"><option v-for="r in reports" :key="r.id" :value="r.id">{{r.date}} · {{r.period==='week'?'七日报告':'日报'}} · #{{r.id}}</option></select></label>
        <label>文件格式<select v-model="fmt" :disabled="busy||nodeBusy"><option value="html">HTML</option><option value="csv">CSV</option></select></label>
        <el-button type="primary" :disabled="!writable||busy||loading||nodeBusy" @click="sign">签发存证</el-button>
        <label class="reissue" :class="{on:reissue}" title="演示模式：即使报告内容相同，也会生成新版本存证，方便反复演示">
          <input type="checkbox" v-model="reissue" :disabled="busy||loading||nodeBusy">演示模式 · 每次生成新存证</label>
      </div><p v-if="note&&!checks.length" role="status">{{note}}</p>
      <div v-if="history.length" class="versions"><label>已签发版本<select :value="selected" :disabled="busy||nodeBusy" @change="choose($event.target.value)"><option v-for="b in history" :key="b.header.tx_id" :value="b.header.tx_id">v{{b.transaction.version}} · 区块 #{{b.header.height}}</option></select></label>
        <el-button :disabled="busy||nodeBusy" @click="download">下载此版本原件</el-button></div>
      <p v-else>{{loading?'正在读取存证记录…':'此格式尚无已签发版本。'}}</p></template>
      <el-empty v-else description="当前批次暂无报告"><el-button @click="emit('reports')">前往报告与档案</el-button></el-empty>
    </section>
    <section class="panel settings-row demo-row" aria-label="演示样例">
      <div><h2>演示签发</h2><p>内置样例 · 仅在当前页面生成演示凭证，不写入正式链。</p></div>
      <div class="selectors">
        <label>示例报告<select v-model="sample" :disabled="nodeBusy||busy"><option v-for="item in proofSamples" :key="item.id" :value="item">{{item.label}}</option></select></label>
        <el-button type="success" plain :disabled="busy||nodeBusy" @click="startDemo">{{demoActive?'再签发一次':'演示签发'}}</el-button>
        <el-button v-if="demoActive" @click="returnToFormal">返回正式核验</el-button>
      </div>
    </section>
    <ProofNodeMonitor v-if="demoActive" :key="'demo-'+nodeSession" :format="activeSample.format" :sample="activeSample" :demo="proofDemo"
      @busy="nodeBusy=$event"/>
    <div v-if="demoView&&!monitorOpen&&!demoActive" class="panel monitor-collapsed">
      <span>签名校验演示（动态核验节点）已收起，保持演示画面干净。</span>
      <el-button text type="primary" @click="monitorOpen=true">展开动态核验节点</el-button>
    </div>
    <div v-show="!demoView||monitorOpen">
      <ProofNodeMonitor :key="id+'-'+fmt+'-'+nodeSession" :api="api" :report-id="id" :format="fmt" :receipt="receipt"
        :reissue="reissue" :writable="writable" :disabled="busy||loading" @busy="nodeBusy=$event" @issued="remember"/>
    </div>
    <section v-if="!demoActive" class="chain-stage">
      <div class="stage-head"><div><p>单节点许可链 · Ed25519 签名</p><h2>批次报告存证与核验</h2></div>
        <el-button :disabled="!id||!writable||busy||loading||nodeBusy" @click="demo">运行正式对照</el-button></div>
      <ol class="flow" aria-label="动态核验流程"><li v-for="(step,i) in steps" :key="step.title" :class="{active:stage===i,done:stage>i}">
        <el-icon><component :is="step.icon"/></el-icon><div><strong>{{step.title}}</strong><small>{{checks[i]?.title||(stage===i?(error?'已中断':'处理中…'):'待执行')}}</small></div></li></ol>
      <div v-if="checks.length" class="observations" aria-live="polite"><div v-for="item in checks" :key="item.title"><b>{{item.title}}</b><code>{{item.detail}}</code></div></div>
    </section>
    <el-alert v-if="error" :title="error" type="error" show-icon :closable="false"/>
    <ProofReceipt v-if="receipt&&!demoActive&&(!demoView||monitorOpen)" :key="receipt.header.tx_id" :api="api" :receipt="receipt"/>
  </div>
</template>
<style scoped>
.chain-desk{display:grid;gap:16px}
.demo-script .section-heading{margin-bottom:10px}
.section-heading{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}
.demo-script h2{margin:0 0 4px;font-size:17px;color:#1c4233}
.scene-badges{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px}
.scene-badges div{border:1px solid #d6e1db;border-radius:10px;background:#f6f9f7;padding:12px 14px;display:grid;gap:5px}
.scene-badges div b{font-size:14px;color:#1c4233}
.scene-badges div span{font-size:12px;color:#53695f;line-height:1.5}
.scene-badges div i{font-style:normal;font-size:12px;color:#8a6d1d}
.scene-badges div.on{border-color:#64a485;background:#e8f4ec}
.scene-badges div.on b::after{content:' ✓';color:#286447}
.scene-badges div.on i{color:#286447}
.script-notes{margin-top:12px;border-top:1px dashed #dbe5df;padding-top:10px}
.script-notes summary{cursor:pointer;color:#286148;font-size:13px}
.script-notes ol{margin:10px 0 0;padding-left:20px;display:grid;gap:7px;font-size:13px;color:#355744;line-height:1.6}
.script-notes b{color:#1c4233}
.boundary{margin:12px 0 0;font-size:13px;color:#53695f;line-height:1.7;background:#f0f6f1;border:1px solid #d5e4d8;border-radius:8px;padding:10px 14px}
.boundary b{color:#1c4233}
.view-toggle{display:inline-flex;align-items:center;gap:7px;font-size:13px;color:#40574c;border:1px solid #c6d6cc;border-radius:6px;padding:7px 12px;background:#fff;cursor:pointer;user-select:none;white-space:nowrap}
.view-toggle input{accent-color:#1d7757;margin:0}
.monitor-collapsed{display:flex;align-items:center;justify-content:space-between;gap:10px;color:#53695f;font-size:13px;background:#f6f9f7;border:1px dashed #bccfc4;border-radius:9px;padding:12px 16px}
.settings-row label.reissue{display:inline-flex;align-items:center;gap:7px;height:34px;padding:0 12px;border:1px solid #c6d6cc;border-radius:6px;background:#fff;color:#40574c;font-size:13px;cursor:pointer;user-select:none}
.reissue.on{border-color:#1d7757;color:#1c4233;background:#e8f4ec}
.reissue input{accent-color:#1d7757;margin:0}
@media(max-width:900px){.scene-badges{grid-template-columns:repeat(2,minmax(0,1fr))}}.chain-stage{color:#244638;background:#fff;border:1px solid #d5e2da;border-radius:12px;padding:20px 22px}.stage-head,.selectors,.versions{display:flex;align-items:center;gap:14px;flex-wrap:wrap}.stage-head{justify-content:space-between}.stage-head h2{font-size:19px;color:#1c4233;margin:5px 0 0}.stage-head p{color:#4f715e;font-size:13px;margin:0}.flow{list-style:none;display:grid;grid-template-columns:repeat(3,minmax(0,1fr));padding:0;gap:14px;margin:24px 0 0}.flow li{position:relative;display:flex;align-items:center;gap:12px;border-top:2px solid #599381;background:#f4f7f5;padding:17px 12px;border-radius:0 0 8px 8px}.flow li.active{border-color:#1d7757;animation:pulse 1.15s ease-in-out infinite alternate}.flow li.done{border-color:#64a485;background:#e8f4ec}.flow small{display:block;color:#4a6957;margin-top:4px}.flow .el-icon{font-size:23px}.observations{border-top:1px solid #dbe6df;margin-top:18px;padding-top:12px;display:grid;gap:8px}.observations div{display:grid;grid-template-columns:180px minmax(0,1fr);gap:8px;font-size:13px}.observations code{color:#315744;overflow-wrap:anywhere}.settings-row h2{margin:0 0 12px}.settings-row p{color:#53665d;margin:10px 0}.selectors,.versions{align-items:end}.versions{margin-top:15px;border-top:1px solid #e0e7e1;padding-top:12px}.settings-row label{font-size:13px;color:#40574c;display:grid;gap:6px}.settings-row select{border:1px solid #c6d6cc;border-radius:6px;padding:6px 10px;height:34px;background:#fff;color:#223f32;font:inherit}.chain-desk .panel{margin:0}@keyframes pulse{to{background:#daeee2}}@media(prefers-reduced-motion:reduce){.flow li.active{animation:none}}@media(max-width:720px){.flow{grid-template-columns:1fr;gap:6px}.flow li{padding:8px 12px}.observations div{grid-template-columns:1fr}.selectors{align-items:stretch}}
@media(min-width:1050px) {
  .settings-row { display:flex; flex-wrap:wrap; align-items:end; gap:12px 24px; }
  .settings-row h2 { margin:0; align-self:center; }
  .settings-row > div:first-child { align-self:center; }
  .versions { margin:0; border:0; border-left:1px solid #dbe5df; padding:0 0 0 18px; }
  .settings-row > p { flex-basis:100%; margin:0; }
}
</style>
