<script setup>
import {computed,onBeforeUnmount,onMounted,ref} from 'vue'
const props=defineProps({api:{type:Function,required:true}})
const summary=ref(null)
let timer=null
async function poll(){
  try{summary.value=await props.api('/stats/summary')}catch{}
}
onMounted(()=>{poll();timer=setInterval(poll,5000)})
onBeforeUnmount(()=>clearInterval(timer))
const latest=computed(()=>summary.value?.latest?.[0])
const cards=computed(()=>[
  {name:'批次总数',value:summary.value?.batches?.total??'—'},
  {name:'最新温度',value:latest.value?.reading?.temperature!=null?`${latest.value.reading.temperature}℃`:'—'},
  {name:'最新CO₂',value:latest.value?.reading?.co2!=null?`${latest.value.reading.co2}ppm`:'—'},
  {name:'采样质量',value:latest.value?.quality||'—'},
])
</script>
<template>
  <section class="s-card">
    <h3><i></i>现场编码指标卡 <small class="s-sub-inline">LiveStatsCard · 5秒刷新</small></h3>
    <div class="demo-grid">
      <div v-for="c in cards" :key="c.name" class="demo-item">
        <span>{{c.name}}</span><strong>{{c.value}}</strong>
      </div>
    </div>
  </section>
</template>
<style scoped>
.demo-grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:8px}
.demo-item{background:rgba(6,18,40,.65);border:1px solid rgba(0,200,255,.18);border-radius:8px;padding:8px 6px;text-align:center}
.demo-item span{display:block;font-size:11px;color:#7d9cc4}
.demo-item strong{display:block;margin-top:4px;font-size:17px;color:#45f5a8;font-variant-numeric:tabular-nums}
</style>
