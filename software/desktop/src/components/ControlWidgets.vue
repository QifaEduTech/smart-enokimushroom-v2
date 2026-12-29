<script setup>
import {computed,reactive,ref} from 'vue'
import {ElMessage} from 'element-plus'
import {label,time} from '../api.mjs'

const props=defineProps({
  api:{type:Function,required:true},
  batchId:Number,
  mode:String,
  archived:Boolean,
  commands:{type:Array,default:()=>[]},
})
const emit=defineEmits(['refresh'])
const reason=ref('人工操作'),sending=ref(false)
const lightColors=[['white','白光'],['red','红光'],['blue','蓝光'],['mixed','混合光']]
const lights=reactive({
  light_upper:{enabled:false,color:'white',brightness:80},
  light_lower:{enabled:false,color:'white',brightness:80},
})
const switchState=reactive({fan_upper:false,fan_lower:false,irrigation:false})
const switchCards=[
  {key:'fan_upper',name:'上层风机',hint:'种植架上层通风'},
  {key:'fan_lower',name:'下层风机',hint:'种植架下层通风'},
  {key:'irrigation',name:'灌溉水泵',hint:'开启灌溉后请及时关闭'},
]
const lightCards=[
  {key:'light_upper',name:'上排灯'},
  {key:'light_lower',name:'下排灯'},
]
const manual=computed(()=>props.mode==='MANUAL')
const blocked=computed(()=>!manual.value||props.archived)
const pending=computed(()=>props.commands.filter(c=>c.status==='dispatched'))
const recent=computed(()=>[...props.commands].sort((a,b)=>(b.at??0)-(a.at??0)).slice(0,8))

async function send(device,action,params={}){
  sending.value=true
  try{
    await props.api(`/batches/${props.batchId}/commands/v2`,{method:'POST',body:{device,action,params,reason:reason.value.trim()||'人工操作'}})
    ElMessage.success('指令已下发')
    emit('refresh')
    return true
  }catch(e){ElMessage.error(e.message);return false}
  finally{sending.value=false}
}
async function toggleSwitch(card,value){
  if(await send(card.key,value?'on':'off')) switchState[card.key]=value
}
async function toggleLight(card,value){
  const s=lights[card.key]
  if(await send(card.key,'set',{enabled:value,color:s.color,brightness:s.brightness})) s.enabled=value
}
async function applyLight(card){
  const s=lights[card.key]
  if(!Number.isInteger(s.brightness)||s.brightness<0||s.brightness>100){
    ElMessage.warning('亮度须为 0–100 的整数')
    return
  }
  await send(card.key,'set',{enabled:s.enabled,color:s.color,brightness:s.brightness})
}
function describe(c){
  const p=c.params||{}
  if(c.action==='set')return p.enabled?`开启 · ${lightColors.find(([key])=>key===p.color)?.[1]??p.color} · ${p.brightness}%`:'关闭'
  if(c.action==='on')return '开启'
  if(c.action==='off')return '关闭'
  return label(c.action)
}
const statusTag=s=>s==='succeeded'?'success':s==='failed'?'danger':s==='timed_out'?'warning':s==='cancelled'?'info':'primary'
</script>
<template>
  <section class="panel control-v2">
    <div class="section-heading">
      <div><h2>种植架控制</h2><p class="muted">仅保留已联调设备：上下排灯、上下层风机、灌溉水泵。执行结果以设备回执为准。</p></div>
      <el-tag v-if="pending.length" type="warning" effect="plain">待执行命令 {{pending.length}} 条</el-tag>
    </div>
    <el-alert v-if="!manual" title="控制须在手动模式下执行：请在上方「控制状态」中切换到手动模式" type="info" :closable="false" show-icon />
    <el-alert v-else-if="archived" title="批次已归档或暂停，不能下发指令" type="warning" :closable="false" show-icon />
    <div class="control-grid">
      <div class="cards">
        <div class="control-reason">
          <span class="muted">操作理由（写入决策依据）</span>
          <el-input v-model="reason" maxlength="200" placeholder="人工操作" />
        </div>
        <el-card v-for="card in switchCards" :key="card.key" class="control-card" shadow="never">
          <div class="card-head"><strong>{{card.name}}</strong><small class="muted">{{card.key}}</small></div>
          <p class="muted">{{card.hint}}</p>
          <div class="card-actions">
            <el-switch :model-value="switchState[card.key]" size="large" :disabled="blocked||sending" active-text="开" inactive-text="关" @change="v=>toggleSwitch(card,v)" />
          </div>
        </el-card>
        <el-card v-for="card in lightCards" :key="card.key" class="control-card" shadow="never">
          <div class="card-head"><strong>{{card.name}}</strong><small class="muted">{{card.key}}</small></div>
          <div class="light-row">
            <el-switch :model-value="lights[card.key].enabled" :disabled="blocked||sending" active-text="开" inactive-text="关" @change="v=>toggleLight(card,v)" />
            <el-select v-model="lights[card.key].color" style="width:110px" :disabled="blocked||sending" aria-label="光色"><el-option v-for="[value,name] in lightColors" :key="value" :label="name" :value="value" /></el-select>
          </div>
          <div class="light-slider"><span class="muted">亮度 {{lights[card.key].brightness}}%</span><el-slider v-model="lights[card.key].brightness" :min="0" :max="100" :step="1" :disabled="blocked||sending" style="flex:1" /></div>
          <el-button size="small" type="primary" plain :disabled="blocked||sending" :loading="sending" @click="applyLight(card)">应用灯光设置</el-button>
        </el-card>
      </div>
      <div class="command-list">
        <h3>最近命令 <small>最多8条 · 含待执行</small></h3>
        <el-empty v-if="!recent.length" description="暂无命令记录" :image-size="60" />
        <ol v-else class="command-items">
          <li v-for="c in recent" :key="c.command_id??c.id" :class="{pending:c.status==='dispatched'}">
            <div class="command-line"><strong>{{label(c.device)}}</strong><span>{{describe(c)}}</span><el-tag size="small" effect="plain" :type="statusTag(c.status)">{{label(c.status)}}</el-tag></div>
            <small class="muted">{{time(c.at)}} · {{c.reason||'—'}}</small>
          </li>
        </ol>
        <p class="muted">同一设备已有待执行命令时会拒绝重复下发（409）。</p>
      </div>
    </div>
  </section>
</template>
<style scoped>
.control-v2 .muted{font-size:12px}
.control-grid{display:grid;grid-template-columns:minmax(0,1fr) minmax(260px,1fr);gap:24px;margin-top:6px}
.cards{display:grid;grid-template-columns:repeat(auto-fill,minmax(240px,1fr));gap:14px;align-content:start}
.control-card :deep(.el-card__body){padding:14px 16px}
.card-head{display:flex;align-items:baseline;justify-content:space-between;gap:8px}
.card-head strong{font-size:15px}
.card-head small{color:#8aa09a;font-family:monospace}
.control-card p{margin:6px 0 10px}
.control-reason{grid-column:1/-1;display:flex;flex-direction:column;gap:4px;margin-bottom:2px}
.light-row{display:flex;align-items:center;gap:12px;margin-bottom:8px}
.light-slider{display:flex;align-items:center;gap:10px;margin-bottom:10px}
.command-list .muted{font-size:12px}
.command-items{list-style:none;margin:0;padding:0}
.command-items li{padding:9px 2px;border-bottom:1px dashed #edf1ef}
.command-items li.pending{background:#fdf6ec;margin:0 -8px;padding-inline:10px;border-radius:6px}
.command-line{display:flex;align-items:center;gap:8px;font-size:13px}
.command-line strong{color:#253430;flex:none}
.command-line span{flex:1;min-width:0;overflow-wrap:anywhere}
.command-items small{display:block;margin-top:3px;font-size:11px}
@media(max-width:1000px){.control-grid{grid-template-columns:1fr}}
</style>
