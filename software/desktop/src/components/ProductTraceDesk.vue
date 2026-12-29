<script setup>
import {computed,onMounted,onBeforeUnmount,reactive,ref,watch} from 'vue'
import QRCode from 'qrcode'
import TraceNodeGraph from './TraceNodeGraph.vue'
const props=defineProps({batchId:Number,role:String,api:Function})
const state=ref(null),error=ref(''),notice=ref(''),busy=ref(false),kind=ref('harvest')
const demoView=ref(true)
const selected=ref(''),qr=ref(''),writeMode=ref('idle')
const stations=['采收登记','质量检验','包装赋码']
const kinds=['harvest','inspection','package'],names={origin:'批次建链',harvest:'采收登记',inspection:'质量检验',package:'包装赋码'}
const today=new Intl.DateTimeFormat('en-CA',{timeZone:'Asia/Shanghai'}).format(new Date())
const form=reactive({date:today,weight_g:null,grade:'',item:'',result:'待复核',lot:'',spec:''})
const playback=ref(null),step=ref(0),playing=ref(false)
let timer,readVersion=0
function stopPlayback(){
  clearTimeout(timer);readVersion++;playing.value=false;playback.value=null
}
watch(selected,stopPlayback)
onBeforeUnmount(stopPlayback)
const sceneMode=computed(()=>playback.value?(playing.value?'auto':step.value<2?'paused':'done'):writeMode.value)
const sceneStep=computed(()=>playback.value?step.value:kinds.indexOf(kind.value))
function clearTimer(){clearTimeout(timer)}
function showStep(i){
  clearTimeout(timer);step.value=i
  if(i===2)playing.value=false
  else if(playing.value)timer=setTimeout(()=>showStep(i+1),2400)
}
async function replay(){
  if(!selected.value)return
  stopPlayback()
  const version=readVersion
  error.value=''
  try{
    const r=await props.api('/product-trace/labels/'+selected.value)
    if(version!==readVersion)return
    if(!r.data_verified||!r.chain_verified)throw new Error('当前包装校验异常，请先打开包装查验页核对。')
    const harvest=r.stages.find(s=>s.kind==='harvest'),inspection=r.stages.find(s=>s.kind==='inspection')
    playback.value=[
      harvest?harvest.date+' 采收，'+harvest.grade+'，'+harvest.weight_g+' 克。':'包装时尚未登记采收记录。',
      inspection?inspection.date+' 检查「'+inspection.item+'」，登记结果为'+inspection.result+'。':'包装时尚未登记人工质检。',
      r.package.lot+' · '+r.package.spec+' · 包装区块 #'+r.block.header.height+'；原始数据与链上登记一致。'
    ]
    playing.value=true;showStep(0)
  }catch(e){if(version===readVersion)error.value=e.message}
}
const labels=computed(()=>state.value?.records.filter(r=>r.kind==='package')??[])
const writable=computed(()=>['admin','operator'].includes(props.role))
const url=computed(()=>{const u=new URL('/desktop/',location.origin);u.searchParams.set('trace',selected.value);return u.href})
const sourceName=s=>({simulated:'模拟批次',manual:'人工记录',device:'设备采集',replay:'回放数据'}[s]||s)
let requestId
function freshId(){requestId=Array.from(crypto.getRandomValues(new Uint8Array(16)),b=>b.toString(16).padStart(2,'0')).join('')}
watch([kind,()=>JSON.stringify(form)],()=>{stopPlayback();freshId();notice.value='';writeMode.value='idle'},{immediate:true})
watch(url,async(value,_,cleanup)=>{
  let current=true;cleanup(()=>{current=false});qr.value=''
  try{if(selected.value){const image=await QRCode.toDataURL(value,{width:168,margin:2});if(current)qr.value=image}}
  catch{if(current)error.value='二维码生成失败，可打开查验链接'}
})
async function load(){
  state.value=await props.api('/product-trace/batches/'+props.batchId)
  if(!selected.value)selected.value=labels.value[0]?.code||''
}
async function refresh(){
  busy.value=true;error.value=''
  try{await load()}catch(e){error.value=e.message}finally{busy.value=false}
}
async function save(){
  if(busy.value||!writable.value)return
  stopPlayback();busy.value=true;error.value='';notice.value='';writeMode.value='auto'
  const k=kind.value
  const fields=k==='harvest'?{grade:form.grade,weight_g:form.weight_g}:k==='inspection'?{item:form.item,result:form.result}:{lot:form.lot,spec:form.spec,weight_g:form.weight_g}
  try{
    const saved=await props.api('/product-trace/batches/'+props.batchId+'/'+k,{method:'POST',body:{request_id:requestId,date:form.date,...fields}})
    if(saved.code)selected.value=saved.code
    await load();freshId()
    notice.value=saved.code?'包装标签已签发，可打开消费者查验页。':'记录已写入批次事件链。'
    writeMode.value='done'
  }catch(e){error.value=e.message;writeMode.value='error'}finally{busy.value=false}
}
onMounted(refresh)
const stepState=computed(()=>({
  harvest:(state.value?.records??[]).some(r=>r.kind==='harvest'),
  inspection:(state.value?.records??[]).some(r=>r.kind==='inspection'),
  package:(state.value?.records??[]).some(r=>r.kind==='package'),
  chain:Boolean(state.value?.chain_length&&!state.value.broken_height),
}))
const demoSteps=[
  {key:'harvest',title:'① 采收登记',line:'把白玉菇采收信息上链留存',done:'采收记录已写入事件链',todo:'待登记采收记录'},
  {key:'inspection',title:'② 质量检验',line:'录入质检结果，和批次绑定',done:'质检结果已与批次绑定',todo:'待录入质检结果'},
  {key:'package',title:'③ 包装赋码',line:'生成溯源二维码，消费者扫码核验',done:'溯源二维码已签发',todo:'待签发包装溯源码'},
  {key:'chain',title:'④ 批次事件链',line:'所有操作依靠哈希串联，防篡改',done:'链完整，可逐块展示哈希证据',todo:'尚未建链'},
]
</script>
<template>
  <div class="trace-desk">
    <el-alert v-if="error" type="error" :title="error" :closable="false"><button @click="refresh" :disabled="busy">重新读取</button></el-alert>
    <template v-if="state">
      <section class="panel demo-guide">
        <div class="section-heading"><div><h2>岗位演示导览 · 白玉菇溯源</h2><p class="muted">按脚本顺序演示；步骤状态由批次真实数据驱动，点击前两步可直接切换登记表单。</p></div>
          <label class="view-toggle"><input type="checkbox" v-model="demoView">精简演示视图</label></div>
        <ol class="demo-steps">
          <li v-for="(s,i) in demoSteps" :key="s.key" :class="{done:stepState[s.key],active:i<3&&kind===s.key}"
              @click="i<3&&(kind=s.key)">
            <b>{{s.title}}</b><span>{{s.line}}</span>
            <i :class="stepState[s.key]?'ok':'todo'">{{stepState[s.key]?s.done:s.todo}}</i>
          </li>
        </ol>
      </section>
      <section class="trace-player">
        <header class="trace-hero"><div><small>{{state.batch.code}} · {{sourceName(state.batch.source)}}</small><h2>{{state.batch.name}}</h2><p>{{state.batch.room}} · 蘑菇产品溯源</p></div>
        <a href="/desktop/?trace=" target="_blank" rel="noopener">消费者查询 ↗</a></header>
      <TraceNodeGraph :stations="stations" :mode="sceneMode" :station="sceneStep" :links="playing&&step<2?[step]:[]"/>
        <div class="playline"><div aria-live="polite"><strong>{{playback?stations[step]:'包装溯源回放'}}</strong>
          <p>{{playback?playback[step]:(selected?'按包装时锁定的档案查看这包菇的采收、质检与赋码记录。':'签发包装码后可回放这包菇的实际记录。')}}</p></div>
          <button v-if="playing" @click="playing=false;clearTimer()">暂停回放</button>
          <button v-else-if="playback&&step<2" @click="playing=true;showStep(step+1)">继续回放</button>
          <button v-else :disabled="!selected||busy" @click="replay">{{playback?'重新回放':'回放所选包装'}}</button></div>
      </section>
      <div class="trace-grid">
        <section class="panel"><h2>生产记录</h2>
          <p v-if="!demoView" class="muted">本批次已有 {{state.counts.telemetry||0}} 条环境采样、{{state.counts.growth||0}} 条生长观察。签发包装码时锁定当时的记录。</p>
          <div class="options"><button v-for="k in kinds" :key="k" :aria-pressed="kind===k" :disabled="busy" @click="kind=k">{{names[k]}}</button></div>
          <form @submit.prevent="save"><fieldset :disabled="!writable||busy">
            <label>业务日期<input v-model="form.date" type="date" required></label>
            <label v-if="kind!=='inspection'">{{kind==='package'?'包装净重':'采收重量'}}（克）<input v-model.number="form.weight_g" type="number" min="1" max="100000000" step="1" required></label>
            <label v-if="kind==='harvest'">采收等级<input v-model.trim="form.grade" maxlength="60" placeholder="如：一级菇" required></label>
            <template v-if="kind==='inspection'"><label>检查项目<input v-model.trim="form.item" maxlength="100" placeholder="如：外观与完整性" required></label>
              <label>人工检查结果<select v-model="form.result"><option>待复核</option><option>合格</option><option>不合格</option></select></label></template>
            <template v-if="kind==='package'"><label>包装批号<input v-model.trim="form.lot" maxlength="80" required></label><label>包装规格<input v-model.trim="form.spec" maxlength="100" placeholder="如：200 克 / 盒" required></label></template>
            <p class="form-hint">{{kind==='package'?'包装批号、规格和本批次采收质检摘要将供扫码查询。':kind==='inspection'?'按实际检查结果登记，包装查询会展示该结果。':'保存采收日期、重量和等级，为后续包装留存依据。'}}</p>
            <button class="action" type="submit">{{busy?'处理中…':kind==='package'?'签发包装溯源码':'保存并写入事件链'}}</button>
          </fieldset></form><p v-if="!writable">当前账号可查看记录。</p><p v-if="notice" role="status">{{notice}}</p>
        </section>
        <section class="panel label-card"><h2>包装标签</h2>
          <template v-if="labels.length"><label>已签发包装<select v-model="selected"><option v-for="r in labels" :key="r.code" :value="r.code">{{r.lot}} · {{r.date}}</option></select></label>
            <div class="label-ticket"><img v-if="qr" :src="qr" alt="包装查验二维码"><div><small>包装溯源码</small><code>{{selected}}</code>
            <div class="options"><a :href="url" target="_blank" rel="noopener">查验此包装 ↗</a><a v-if="qr" :href="qr" :download="selected+'.png'">下载二维码</a></div></div></div></template>
          <el-empty v-else description="签发首个包装后，这里会生成二维码"/>
        </section>
      </div>
      <section class="panel"><div class="section-heading"><h2>批次事件链</h2><el-tag :type="state.broken_height!==null?'danger':state.chain_length?'success':'info'">{{state.broken_height!==null?'异常高度 #'+state.broken_height:state.chain_length?state.chain_length+' 个区块 · 链完整':'尚未建链'}}</el-tag></div>
        <div v-for="b in state.blocks" :key="b.hash" class="block-row"><b>#{{b.header.height}} · {{names[b.header.event]}}</b><span>{{new Date(b.header.at*1000).toLocaleString()}}</span>
          <span v-if="demoView" class="hash-line">前块哈希 <code>{{b.header.previous}}</code> ⟶ 本块 <code>{{b.hash}}</code></span>
          <details v-else><summary>区块证据</summary><p>工作量证明 nonce {{b.nonce}}</p><p>区块哈希 <code>{{b.hash}}</code></p><p>前块哈希 <code>{{b.header.previous}}</code></p></details></div>
      </section>
      <section v-if="!demoView" class="panel"><h2>采收、质检与包装台账</h2><div v-for="r in state.records" :key="r.id" class="block-row"><b>{{names[r.kind]}}</b><span>{{r.date}}</span><span>{{r.kind==='inspection'?r.item+' · '+r.result:r.kind==='harvest'?r.grade+' · '+r.weight_g+' 克':r.lot+' · '+r.spec+' · '+r.weight_g+' 克'}}</span></div><p v-if="!state.records.length" class="muted">尚无登记。</p></section>
    </template><p v-else-if="busy">正在读取批次…</p>
  </div>
</template>
<style scoped>
.trace-desk { display:grid; gap:16px; color:#203d34; }
.demo-guide .section-heading { display:flex; align-items:center; justify-content:space-between; gap:12px; flex-wrap:wrap; margin-bottom:6px; }
.demo-guide h2 { margin:0 0 4px; font-size:17px; color:#1c4233; }
.demo-steps { list-style:none; display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); gap:10px; padding:0; margin:0; }
.demo-steps li { cursor:pointer; border:1px solid #d6e1db; border-radius:10px; padding:12px 14px; background:#f6f9f7; display:grid; gap:5px; }
.demo-steps li b { font-size:14px; color:#1c4233; }
.demo-steps li span { font-size:12px; color:#53695f; line-height:1.5; }
.demo-steps li i { font-style:normal; font-size:12px; color:#8a6d1d; }
.demo-steps li.done { border-color:#64a485; background:#e8f4ec; }
.demo-steps li.done i { color:#286447; }
.demo-steps li.done b::after { content:' ✓'; color:#286447; }
.demo-steps li.active { border-color:#1d7757; box-shadow:0 0 0 2px #daeee2; }
.demo-steps li:last-child { cursor:default; }
.view-toggle { display:inline-flex; align-items:center; gap:7px; font-size:13px; color:#40574c; border:1px solid #c6d6cc; border-radius:6px; padding:7px 12px; background:#fff; cursor:pointer; user-select:none; white-space:nowrap; }
.view-toggle input { accent-color:#1d7757; margin:0; }
.hash-line code { font-size:11px; }
@media(max-width:900px) { .demo-steps { grid-template-columns:repeat(2,minmax(0,1fr)); } }
.trace-player { background:white; border:1px solid #d6e1db; border-radius:14px; overflow:hidden; box-shadow:0 3px 15px #12382708; }
.trace-hero,.playline { display:flex; justify-content:space-between; align-items:center; gap:16px; padding:16px 22px; }
.trace-hero { background:#183e35; color:white; }
.trace-hero h2 { margin:2px 0; font-size:clamp(20px,2vw,28px); color:white; }
.trace-hero p,.trace-hero small { color:#cee2d8; margin:0; font-size:12px; }
.trace-hero small,.label-ticket code,.block-row span { font-variant-numeric:tabular-nums; }
.trace-hero a { color:white; border:1px solid #719487; border-radius:7px; padding:7px 12px; white-space:nowrap; }
.trace-player .trace-graph { border-width:0 0 1px; border-radius:0; }
.playline strong { font-size:16px; }
.playline p,.form-hint { color:#53695f; font-size:13px; line-height:1.6; margin:4px 0 0; }
.playline button,.action { padding:9px 16px; border:0; border-radius:7px; color:white; background:#205c48; cursor:pointer; white-space:nowrap; }
button:disabled { opacity:.55; cursor:default; }
.trace-grid { display:grid; grid-template-columns:minmax(0,1.25fr) minmax(0,1fr); gap:16px; }
.trace-desk .panel { margin:0; padding:18px 22px; }
.trace-desk .panel h2 { margin:0 0 10px; }
.options { display:flex; gap:4px; flex-wrap:wrap; }
.panel > .options { width:fit-content; background:#edf3ef; border-radius:8px; padding:4px; margin:12px 0 16px; }
.options button { border:1px solid transparent; border-radius:5px; padding:6px 11px; background:transparent; color:#456253; cursor:pointer; }
.options [aria-pressed=true] { background:white; color:#19573e; border-color:#d4dfd8; box-shadow:0 1px 3px #173b3014; }
.trace-desk label { display:grid; gap:6px; font-size:13px; color:#405a4d; }
.trace-desk input,.trace-desk select { min-width:0; padding:8px 10px; border:1px solid #bdcfc4; border-radius:6px; color:#233f33; background:white; font:inherit; }
.trace-desk fieldset { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:13px; border:0; padding:0; margin:0; }
.form-hint { grid-column:1/-1; }
.action { justify-self:start; }
.label-ticket { display:flex; align-items:center; flex-wrap:wrap; gap:14px; background:#f6f9f7; border:1px dashed #bccfc4; padding:14px; border-radius:9px; margin-top:16px; }
.label-ticket img { width:106px; height:106px; background:white; border-radius:4px; }
.label-ticket > div { flex:1 1 130px; min-width:0; }
.label-ticket small { display:block; color:#52685b; }
.label-ticket code { display:block; margin:5px 0 14px; overflow-wrap:anywhere; font-size:14px; }
.options a { font-size:13px; color:#1b6247; text-underline-offset:3px; margin-right:8px; }
.block-row { border-top:1px solid #e2e9e4; padding:12px 0; display:grid; grid-template-columns:minmax(125px,.7fr) minmax(150px,.9fr) minmax(0,2fr); gap:8px 16px; font-size:14px; }
.block-row summary { cursor:pointer; color:#286148; }
.block-row code { overflow-wrap:anywhere; }
.block-row span { color:#52695e; }
@media(max-width:780px) {
  .trace-grid { grid-template-columns:1fr; }
  .trace-hero,.playline,.trace-desk .panel { padding:14px; }
  .playline { flex-wrap:wrap; }
  .block-row { grid-template-columns:1fr; }
}
@media(max-width:480px) { .trace-desk fieldset { grid-template-columns:1fr; } }
</style>
