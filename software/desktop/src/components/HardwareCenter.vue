<script setup>
import {onBeforeUnmount,onMounted,reactive,ref,watch} from 'vue'
import {ElMessage} from 'element-plus'
import {label,time} from '../api.mjs'

const props=defineProps({api:{type:Function,required:true},batchId:Number,canWrite:Boolean})
const state=ref(null),busy=ref(false),error=ref(''),simulating=ref('')
const frame=reactive({input:'',result:null,request:null})
let alive=true,revision=0
const metrics=[['temperature','温度','℃'],['humidity','湿度','%RH'],['co2','CO₂','ppm'],['lux','光照','Lux']]
function reading(value){return value==null?'—':Number(value).toFixed(1)}
async function load(){
  const rev=++revision;busy.value=true;error.value=''
  try{const result=await props.api(`/hardware/workbench${props.batchId?`?batch_id=${props.batchId}`:''}`);if(alive&&rev===revision)state.value=result}
  catch(e){if(alive&&e.name!=='AbortError')error.value=e.message}
  finally{if(alive&&rev===revision)busy.value=false}
}
async function loadRequest(){try{frame.request=await props.api('/hardware/rs485/request')}catch(e){ElMessage.error(e.message)}}
async function parseFrame(){
  if(!frame.input.trim()){ElMessage.warning('请粘贴RS485响应帧');return}
  try{frame.result=await props.api('/hardware/rs485/parse',{method:'POST',body:{frame:frame.input.trim()}})}catch(e){ElMessage.error(e.message)}
}
async function simulate(scenario){
  simulating.value=scenario
  try{await props.api('/hardware/simulations',{method:'POST',body:{batch_id:props.batchId,scenario}});ElMessage.success('模拟联调记录已保存');await load()}
  catch(e){ElMessage.error(e.message)}finally{if(alive)simulating.value=''}
}
watch(()=>props.batchId,load)
onMounted(async()=>{await load();await loadRequest()})
onBeforeUnmount(()=>{alive=false;revision++})
</script>

<template>
<div class="hardware-center">
  <el-alert type="warning" :closable="false" show-icon title="硬件联调中心默认展示当前批次的模拟或设备记录。软件模拟、软件回执和实物测量分开标记；未拿到实机证据的指标保持待联调。" class="space-bottom" />
  <el-alert v-if="error" :title="error" type="error" :closable="false" show-icon class="space-bottom" />
  <section v-if="state?.batch" class="panel hardware-summary">
    <div class="section-heading"><div><h2>{{state.batch.code}} · {{state.batch.name}}</h2><p class="muted">当前模式 <el-tag :type="state.mode==='device'?'success':'warning'">{{state.mode==='device'?'设备来源':'软件模拟'}}</el-tag> · {{state.note}}</p></div><div class="button-row"><el-button :loading="busy" @click="load">刷新数据</el-button><el-button @click="$emit('open-devices')">设备台账</el-button></div></div>
    <div class="metrics"><article v-for="[key,name,unit] in metrics" :key="key" class="metric-card"><div class="metric-heading"><span>{{name}}</span><span class="muted">{{unit}}</span></div><div class="metric-value">{{reading(state.latest?.[key])}}</div><div class="metric-caption"><el-tag :type="state.latest?.quality==='VALID'?'success':'warning'">{{label(state.latest?.quality)}}</el-tag><span>{{time(state.latest?.at)}}</span></div></article></div>
    <p class="muted">采样来源：{{label(state.latest?.source)}} · 设备：{{state.latest?.device_code||'未记录'}} · 消息：{{state.latest?.message_id||'—'}}</p>
  </section>
  <el-empty v-else description="当前账号没有可展示批次，请先创建菌房批次" :image-size="70" />

  <div class="hardware-grid">
    <section class="panel"><div class="section-heading"><h2>RS485 采集帧工具</h2><el-tag>ESP32-S3 · 0x03 · 9600 · 8N1</el-tag></div>
      <p class="muted">GPIO10 发送 / GPIO9 接收；读取 0x0000 起 5 个寄存器：湿度、温度、CO₂、光照高16位、光照低16位。温度/湿度除以10，光照32位高16位在前。</p>
      <div class="frame-request"><code>{{frame.request?.frame_hex||'正在读取请求帧…'}}</code><el-button size="small" @click="loadRequest">生成请求帧</el-button></div>
      <el-input v-model="frame.input" type="textarea" :rows="3" placeholder="粘贴15字节响应帧，例如 03 03 0A ..." aria-label="RS485响应帧" />
      <div class="button-row space-top"><el-button type="primary" @click="parseFrame">校验响应帧</el-button><span class="muted">校验地址、功能码、字节数、CRC16和量程；坏帧不覆盖最近有效样本。</span></div>
      <div v-if="frame.result" class="parse-result" :class="{invalid:!frame.result.valid}"><strong>{{frame.result.valid?'帧校验通过':'帧已拒绝'}}</strong><span v-for="item in frame.result.errors" :key="item">{{item}}</span><code v-if="frame.result.metrics">温度 {{frame.result.metrics.temperature}}℃ · 湿度 {{frame.result.metrics.humidity}}% · CO₂ {{frame.result.metrics.co2}}ppm · 光照 {{frame.result.metrics.lux}}Lux</code><small>{{frame.result.note}}</small></div>
    </section>
    <section class="panel"><div class="section-heading"><h2>MQTT 与遥测契约</h2><el-tag :type="state?.mqtt_runtime?.enabled?'success':'info'">{{state?.mqtt_runtime?.enabled?'Broker已启用':'Broker未启用'}}</el-tag></div>
      <el-descriptions :column="1" border size="small"><el-descriptions-item label="平台主题">{{state?.mqtt_contract?.topic_root||'enoki/v1/{org}/{device}'}}</el-descriptions-item><el-descriptions-item label="遥测">telemetry · QoS1 · 不保留 · 5秒</el-descriptions-item><el-descriptions-item label="命令">commands · QoS1 · 不保留 · 15秒过期</el-descriptions-item><el-descriptions-item label="回执">ack · command_id / status / note</el-descriptions-item><el-descriptions-item label="逐字稿固件主题">QF_enoki_test/telemetry、cmd、ack（需网关适配）</el-descriptions-item></el-descriptions>
      <p class="muted">字段：message_id、captured_at、metrics.temperature、metrics.humidity、metrics.co2、metrics.lux。设备凭据不在本页显示。</p>
      <el-alert type="info" :closable="false" title="实物接入时继续使用现有设备级 X-Device-Id / X-Device-Token 或 MQTT 认证；不要将模拟数据标成device。" />
    </section>
  </div>

  <section class="panel space-top"><div class="section-heading"><div><h2>模拟联调与故障演练</h2><p class="muted">仅模拟批次可用；操作会写入 hardware_session，采样还会进入当前批次遥测。</p></div></div>
    <div class="button-row"><el-button :loading="simulating==='normal'" :disabled="!batchId||!canWrite||state?.mode==='device'" @click="simulate('normal')">正常采样</el-button><el-button :loading="simulating==='high_co2'" :disabled="!batchId||!canWrite||state?.mode==='device'" @click="simulate('high_co2')">高 CO₂</el-button><el-button :loading="simulating==='stale'" :disabled="!batchId||!canWrite||state?.mode==='device'" @click="simulate('stale')">过期样本</el-button><el-button :loading="simulating==='no_data'" :disabled="!batchId||!canWrite||state?.mode==='device'" @click="simulate('no_data')">无有效数据</el-button><el-button :loading="simulating==='ack_fault'" :disabled="!batchId||!canWrite||state?.mode==='device'" @click="simulate('ack_fault')">回执主题故障</el-button></div>
    <el-table :data="state?.sessions||[]" size="small"><el-table-column prop="at" label="时间" width="170"><template #default="{row}">{{time(row.at)}}</template></el-table-column><el-table-column prop="scenario" label="场景" width="120" /><el-table-column prop="status" label="状态" width="140" /><el-table-column prop="actor" label="操作人" width="110" /><el-table-column prop="note" label="说明" min-width="280" show-overflow-tooltip /></el-table>
  </section>

  <div class="hardware-grid space-top">
    <section class="panel"><div class="section-heading"><h2>实物联调清单</h2></div><div v-for="item in state?.checklist||[]" :key="item.item" class="check-item"><el-icon :class="{ready:item.ready}"><span>{{item.ready?'✓':'○'}}</span></el-icon><div><strong>{{item.item}}</strong><p class="muted">{{item.detail}}</p></div><el-tag :type="item.ready?'success':'warning'">{{item.ready?'已有证据':'待联调'}}</el-tag></div></section>
    <section class="panel"><div class="section-heading"><h2>设备与最近命令</h2></div><el-table :data="state?.devices||[]" size="small"><el-table-column prop="device_id" label="设备编号" /><el-table-column prop="name" label="名称" /><el-table-column prop="type" label="类型" /><el-table-column label="在线"><template #default="{row}"><el-tag :type="row.online?'success':'info'">{{row.online?'在线':'离线/未验证'}}</el-tag></template></el-table-column></el-table>
      <el-table :data="state?.commands||[]" size="small" class="space-top"><el-table-column prop="id" label="命令ID" width="90" /><el-table-column prop="device" label="设备" /><el-table-column prop="action" label="动作" /><el-table-column prop="status" label="状态" /><el-table-column prop="note" label="回执/原因" min-width="180" show-overflow-tooltip /></el-table>
    </section>
  </div>
</div>
</template>

<style scoped>
.hardware-summary{padding:18px}.hardware-grid{display:grid;grid-template-columns:1fr 1fr;gap:16px;margin-top:16px}.hardware-grid>.panel{padding:18px;min-width:0}.frame-request{display:flex;gap:12px;align-items:center;justify-content:space-between;background:#f3f6f4;padding:10px;border-radius:7px;margin:12px 0}.frame-request code{word-break:break-all}.parse-result{display:flex;flex-direction:column;gap:6px;padding:12px;border-radius:8px;background:#eef8f1;margin-top:12px}.parse-result.invalid{background:#fff1f0}.parse-result code{word-break:break-all}.check-item{display:flex;gap:10px;align-items:flex-start;padding:12px 0;border-bottom:1px solid #edf0ee}.check-item>span{width:22px;color:#a16b16}.check-item .ready{color:#2f7a4f}.check-item>div{flex:1}.check-item p{margin:4px 0 0}.space-top{margin-top:16px}.space-bottom{margin-bottom:14px}@media(max-width:1050px){.hardware-grid{grid-template-columns:1fr}}
</style>
