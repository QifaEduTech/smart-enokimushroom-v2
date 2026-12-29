<script setup>
import {computed,reactive,ref,watch} from 'vue'
import {ElMessage} from 'element-plus'

const props=defineProps({
  api:{type:Function,required:true},
  batchId:Number,
  mode:String,
  archived:Boolean,
  recipe:{type:Object,default:null},
  lux:{type:Number,default:null},
  outputs:{type:Object,default:null},
  sending:{type:Boolean,default:false},
})
const emit=defineEmits(['refresh'])

// 补光阈值默认：下限 300 lux 开灯、恢复值 400 lux 关灯（回差 100 lux）。
const DEFAULT_LUX_MIN=300,DEFAULT_LUX_RECOVER=400
const form=reactive({enabled:false,luxMin:DEFAULT_LUX_MIN,luxRecover:DEFAULT_LUX_RECOVER,brightness:80})
const saving=ref(false)
const syncedFrom=ref('')
const dirty=ref(false)

const lightOn=computed(()=>Number(props.outputs?.light_upper??0)>0||Number(props.outputs?.light_lower??0)>0)
const oscillationRisk=computed(()=>lightOn.value&&props.lux!=null&&Number(props.recipe?.lux_recover)>0&&props.lux>=Number(props.recipe.lux_recover))

const RECIPE_FIELDS=['temperature_max','humidity_min','humidity_recover','co2_max','co2_recover',
                     'hold_seconds','cooldown_seconds','note','lux_min','lux_recover','light_brightness']

watch(()=>props.recipe,(r)=>{
  // 版本变化或表单未编辑时，强制与当前配方保持一致；避免用表单旧默认值覆盖既有配置。
  if(!r)return
  const key=`v${r.version}`
  if(dirty.value&&syncedFrom.value===key)return
  syncedFrom.value=key
  form.enabled=Number(r.lux_min)>0
  form.luxMin=Number(r.lux_min)||DEFAULT_LUX_MIN
  form.luxRecover=Number(r.lux_recover)||DEFAULT_LUX_RECOVER
  form.brightness=Number(r.light_brightness)||80
  dirty.value=false
},{immediate:true})

const autoActive=computed(()=>props.mode==='AUTO'&&Number(props.recipe?.lux_min)>0)
const statusText=computed(()=>{
  if(props.archived)return'批次已归档'
  if(props.mode!=='AUTO')return'自动补光需要自动模式，开启开关后自动切换'
  if(!props.recipe||Number(props.recipe.lux_min)<=0)return'补光未启用：设置阈值后保存即可'
  const lux=props.lux
  if(lux==null)return`已启用（下限 ${Number(props.recipe.lux_min)} lux）· 暂无实时光照`
  const min=Number(props.recipe.lux_min),recover=Number(props.recipe.lux_recover)
  if(lux<min)return`实时光照 ${lux} lux，低于下限 ${min}：补光灯保持/即将开启`
  if(lux<recover)return`实时光照 ${lux} lux，处于回差区间：维持现状`
  return`实时光照 ${lux} lux，高于恢复值 ${recover}：补光灯保持/即将关闭`
})

async function saveRecipe({luxMin,luxRecover,brightness}){
  const base=props.recipe||{}
  const body={}
  for(const key of RECIPE_FIELDS)body[key]=base[key]
  body.lux_min=luxMin
  body.lux_recover=luxRecover
  body.light_brightness=brightness
  if(!body.note)body.note='人工配置'
  await props.api(`/batches/${props.batchId}/recipe`,{method:'POST',body})
  dirty.value=false
}
async function toggleAuto(value){
  if(!props.batchId)return
  saving.value=true
  try{
    if(value){
      if(!(form.luxRecover>form.luxMin)){ElMessage.warning('关灯恢复值须大于开灯下限');form.enabled=false;return}
      await props.api(`/batches/${props.batchId}`,{method:'PATCH',body:{mode:'AUTO'}})
      await saveRecipe({luxMin:Number(form.luxMin),luxRecover:Number(form.luxRecover),brightness:Number(form.brightness)})
      ElMessage.success('自动补光已开启：弱光自动开灯，强光自动关灯')
    }else{
      await saveRecipe({luxMin:0,luxRecover:0,brightness:Number(form.brightness)})
      ElMessage.success('自动补光已关闭')
    }
    emit('refresh')
  }catch(e){ElMessage.error(e.message);form.enabled=autoActive.value}
  finally{saving.value=false}
}
async function saveSettings(){
  if(!(form.luxRecover>form.luxMin)){ElMessage.warning('关灯恢复值须大于开灯下限');return}
  saving.value=true
  try{
    await saveRecipe({luxMin:Number(form.luxMin),luxRecover:Number(form.luxRecover),brightness:Number(form.brightness)})
    ElMessage.success('补光参数已保存')
    emit('refresh')
  }catch(e){ElMessage.error(e.message)}
  finally{saving.value=false}
}
</script>
<template>
  <section class="panel lux-card">
    <div class="section-heading">
      <div><h2>光照自动补光</h2><p class="muted">独立开关：弱光自动开灯、强光自动关灯。仅控制上下排灯，不影响其他自动规则。</p></div>
      <el-switch v-model="form.enabled" size="large" :disabled="archived||saving||!batchId" active-text="自动补光开" inactive-text="关闭" @change="v=>toggleAuto(v)" />
    </div>
    <el-alert v-if="autoActive" title="自动补光运行中：批次处于自动模式，光照低于下限自动开灯，高于恢复值自动关灯" type="success" :closable="false" show-icon />
    <el-alert v-else-if="!archived" title="自动补光未运行" type="info" :closable="false" show-icon />
    <div class="lux-status"><span class="muted">实时光照</span><strong>{{lux!=null?`${lux} lux`:'暂无采样'}}</strong><span class="muted">{{statusText}}</span></div>
    <el-alert v-if="lightOn&&lux!=null" :title="`补光灯当前开启，传感器实测 ${lux} lux —— 「关灯恢复值」必须高于这个读数，否则灯会被自己的光照触发反复开关`" type="warning" :closable="false" show-icon />
    <el-alert v-if="oscillationRisk" title="检测到振荡风险：灯开着但读数已达到恢复值，灯将被自动关闭——请上调「关灯恢复值」或下调「补光亮度」" type="error" :closable="false" show-icon />
    <div class="lux-form">
      <div class="lux-field"><span class="muted">开灯下限（lux）</span><el-input-number v-model="form.luxMin" :min="1" :max="20000" :step="50" style="width:100%" :disabled="saving" @change="dirty=true" /></div>
      <div class="lux-field"><span class="muted">关灯恢复值（lux，须大于下限）</span><el-input-number v-model="form.luxRecover" :min="2" :max="20000" :step="50" style="width:100%" :disabled="saving" @change="dirty=true" /></div>
      <div class="lux-field"><span class="muted">补光亮度（%）</span><el-slider v-model="form.brightness" :min="0" :max="100" :step="1" show-input :show-input-controls="false" :disabled="saving" @change="dirty=true" /></div>
      <el-button type="primary" plain :loading="saving" :disabled="archived||!batchId" @click="saveSettings">保存阈值与亮度</el-button>
      <p class="muted">保存后立即生效；下限与恢复值之间为回差区间，防止光照在阈值附近反复开关。关闭开关仅停用补光自动化。</p>
    </div>
  </section>
</template>
<style scoped>
.lux-card .muted{font-size:12px}
.lux-status{display:flex;align-items:center;gap:10px;margin:10px 0;padding:8px 12px;background:#f6faf8;border:1px solid #e3efe9;border-radius:8px}
.lux-status strong{color:#2e7d5b;font-size:15px;font-variant-numeric:tabular-nums}
.lux-form{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:14px;align-items:end;margin-top:10px}
.lux-field{display:flex;flex-direction:column;gap:4px}
@media(max-width:1000px){.lux-form{grid-template-columns:1fr}}
</style>
