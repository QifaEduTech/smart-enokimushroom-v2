<script setup>
import {computed,ref,watch,onMounted,onBeforeUnmount,nextTick} from 'vue'
import * as echarts from 'echarts/core'
import {LineChart,PieChart,BarChart} from 'echarts/charts'
import {GridComponent,TooltipComponent,LegendComponent} from 'echarts/components'
import {CanvasRenderer} from 'echarts/renderers'
import DataTable from './DataTable.vue'
import BatchAnalysis from './BatchAnalysis.vue'
import PackageTrace from './PackageTrace.vue'
import {diseaseSources,label} from '../api.mjs'
echarts.use([LineChart,PieChart,BarChart,GridComponent,TooltipComponent,LegendComponent,CanvasRenderer])

const props=defineProps({api:{type:Function,required:true},batchId:Number,canWrite:Boolean,requestedAnalysis:Object})
const isoDay=offset=>new Intl.DateTimeFormat('en-CA',{timeZone:'Asia/Shanghai'}).format(new Date(Date.now()+offset*86400000))
const tab=ref('env')
const targetAnalysis=ref(null)
watch(() => props.requestedAnalysis, request => {
  if (request && request.batchId === props.batchId) openAnalysis(request.id)
}, {immediate:true})
function openAnalysis(id){targetAnalysis.value={id,batchId:props.batchId};tab.value='batch-analysis'}
const envRange=ref([isoDay(-6),isoDay(0)]),envOnlyBatch=ref(true)
const diseaseRange=ref([isoDay(-6),isoDay(0)]),diseaseOnlyBatch=ref(true)
const deviceRange=ref([isoDay(-6),isoDay(0)])
const growthRange=ref([isoDay(-29),isoDay(0)])
const env=ref(null),disease=ref(null),devices=ref(null),growth=ref(null)
const busy=ref(false),error=ref('')
const envChart=ref(null),pieChart=ref(null),riskChart=ref(null),deviceChart=ref(null),growthChart=ref(null)
const charts=[]
const chartText='#44594e'

function trackChart(root){
  let entry=charts.find(c=>c.root===root)
  if(!entry){
    const chart=echarts.init(root)
    const observer=new ResizeObserver(()=>chart.resize())
    observer.observe(root)
    entry={root,chart,observer}
    charts.push(entry)
  }
  return entry.chart
}
function rangeParams(range,withBatch){
  const p=new URLSearchParams()
  const[r0,r1]=range||[]
  if(r0)p.set('start',r0)
  if(r1)p.set('end',r1)
  if(withBatch&&props.batchId)p.set('batch_id',String(props.batchId))
  return p
}
async function run(loader){
  busy.value=true;error.value=''
  try{await loader()}
  catch(e){if(e.name!=='AbortError')error.value=e.message}
  finally{busy.value=false}
}
const envRows=computed(()=>env.value?.days||[])
const diseaseEntries=computed(()=>Object.entries(disease.value?.by_disease||{}).map(([name,value])=>({name,value})))
const riskEntries=computed(()=>Object.entries(disease.value?.by_risk||{}).map(([k,v])=>({name:label(k),value:v})))
const sourceEntries=computed(()=>Object.entries(disease.value?.by_source||{}))
const deviceRows=computed(()=>devices.value?.devices||[])
const stageRows=computed(()=>Object.entries(growth.value?.by_stage||{}).map(([stage,v])=>({stage,...v})))
const batchRows=computed(()=>growth.value?.batches||[])
const recentRows=computed(()=>(disease.value?.recent||[]).map(r=>({...r,sourceText:diseaseSources[r.source]||r.source,riskText:label(r.risk_level),statusText:label(r.alarm_status),reviewText:label(r.review_status)})))

async function loadEnv(){
  await run(async()=>{
    env.value=await props.api(`/stats/environment?${rangeParams(envRange.value,envOnlyBatch.value)}`)
    await nextTick();drawEnv()
  })
}
async function loadDisease(){
  await run(async()=>{
    disease.value=await props.api(`/stats/disease?${rangeParams(diseaseRange.value,diseaseOnlyBatch.value)}`)
    await nextTick();drawDisease()
  })
}
async function loadDevices(){
  await run(async()=>{
    devices.value=await props.api(`/stats/devices?${rangeParams(deviceRange.value,false)}`)
    await nextTick();drawDevice()
  })
}
async function loadGrowth(){
  await run(async()=>{
    growth.value=await props.api(`/stats/growth?${rangeParams(growthRange.value,false)}`)
    await nextTick();drawGrowth()
  })
}
function drawEnv(){
  if(!envChart.value)return
  const days=envRows.value
  const mk=(key,name,color)=>({name,type:'line',smooth:true,showSymbol:days.length<=30,connectNulls:false,lineStyle:{width:2,color},itemStyle:{color},data:days.map(d=>d[key]?.avg??null)})
  const chart=trackChart(envChart.value)
  chart.setOption({
    animation:false,tooltip:{trigger:'axis'},legend:{textStyle:{color:chartText},top:0},
    grid:{top:34,right:20,bottom:28,left:52},
    xAxis:{type:'category',boundaryGap:false,data:days.map(d=>d.date),axisLabel:{color:'#61746a'},axisLine:{lineStyle:{color:'#ccd8d0'}}},
    yAxis:{type:'value',scale:true,splitLine:{lineStyle:{color:'#e5ebe7'}},axisLabel:{color:'#61746a'}},
    series:[mk('temperature','温度（℃）','#a76947'),mk('humidity','湿度（%RH）','#47788d'),mk('co2','CO₂（ppm）','#407657'),mk('lux','光照（Lux）','#927832')],
  },true)
}
function drawDisease(){
  if(pieChart.value){
    const chart=trackChart(pieChart.value)
    chart.setOption({
      animation:false,tooltip:{trigger:'item'},legend:{bottom:0,textStyle:{color:chartText}},
      series:[{type:'pie',radius:['42%','68%'],center:['50%','44%'],label:{color:chartText,formatter:'{b}: {c}'},
        data:diseaseEntries.value.length?diseaseEntries.value:[{name:'暂无事件',value:0,itemStyle:{color:'#e3eae5'}}],
        color:['#47788d','#407657','#927832','#aa5d69','#847197','#a76947']}]
    },true)
  }
  if(riskChart.value){
    const chart=trackChart(riskChart.value)
    chart.setOption({
      animation:false,tooltip:{trigger:'axis'},grid:{top:20,right:20,bottom:28,left:42},
      xAxis:{type:'category',data:riskEntries.value.map(d=>d.name),axisLabel:{color:'#61746a'},axisLine:{lineStyle:{color:'#ccd8d0'}}},
      yAxis:{type:'value',minInterval:1,splitLine:{lineStyle:{color:'#e5ebe7'}},axisLabel:{color:'#61746a'}},
      series:[{type:'bar',barWidth:'46%',itemStyle:{color:'#47788d'},data:riskEntries.value.map(d=>d.value)}]
    },true)
  }
}
function drawDevice(){
  if(!deviceChart.value)return
  const chart=trackChart(deviceChart.value)
  chart.setOption({
    animation:false,tooltip:{trigger:'axis'},grid:{top:20,right:20,bottom:56,left:52},
    xAxis:{type:'category',data:deviceRows.value.map(d=>label(d.device)),axisLabel:{color:'#61746a',rotate:24,fontSize:11},axisLine:{lineStyle:{color:'#ccd8d0'}}},
    yAxis:{type:'value',minInterval:1,splitLine:{lineStyle:{color:'#e5ebe7'}},axisLabel:{color:'#61746a'}},
    series:[{type:'bar',barWidth:'42%',name:'指令次数',itemStyle:{color:'#407657'},data:deviceRows.value.map(d=>d.command_count)}]
  },true)
}
function drawGrowth(){
  if(!growthChart.value)return
  const chart=trackChart(growthChart.value)
  chart.setOption({
    animation:false,tooltip:{trigger:'axis'},legend:{textStyle:{color:chartText},top:0},grid:{top:32,right:20,bottom:28,left:52},
    xAxis:{type:'category',data:stageRows.value.map(d=>d.stage),axisLabel:{color:'#61746a'},axisLine:{lineStyle:{color:'#ccd8d0'}}},
    yAxis:[{type:'value',name:'记录数',minInterval:1,splitLine:{lineStyle:{color:'#e5ebe7'}},axisLabel:{color:'#61746a'}},{type:'value',name:'高度mm',splitLine:{show:false},axisLabel:{color:'#61746a'}}],
    series:[
      {type:'bar',name:'观察记录',barWidth:'36%',itemStyle:{color:'#47788d'},data:stageRows.value.map(d=>d.records)},
      {type:'line',yAxisIndex:1,name:'最新高度(mm)',itemStyle:{color:'#a76947'},lineStyle:{color:'#a76947'},data:stageRows.value.map(d=>d.latest_height_mm??null)},
    ]
  },true)
}
function openTab(name){
  if(name==='disease')loadDisease()
  else if(name==='device')loadDevices()
  else if(name==='growth')loadGrowth()
}
const fmt=v=>v==null?'—':v
const runtimeText=row=>row.runtime==='unknown'?'未知（无反馈）':row.runtime==='software_link_only'?'仅软件链路':row.runtime||'—'
watch(()=>props.batchId,()=>{if(tab.value==='env'&&envOnlyBatch.value)loadEnv();if(tab.value==='disease'&&diseaseOnlyBatch.value)loadDisease()})
onMounted(loadEnv)
onBeforeUnmount(()=>{for(const c of charts){c.observer.disconnect();c.chart.dispose()}charts.length=0})
</script>
<template>
  <el-tabs v-model="tab" @tab-change="openTab">
    <el-tab-pane label="环境" name="env">
      <section class="panel">
        <div class="filter-row">
          <el-date-picker v-model="envRange" type="daterange" value-format="YYYY-MM-DD" range-separator="至" start-placeholder="开始日期" end-placeholder="结束日期" style="width:260px" />
          <el-checkbox v-model="envOnlyBatch" :disabled="!batchId">仅当前批次{{batchId?`（#${batchId}）`:''}}</el-checkbox>
          <el-button type="primary" :loading="busy" @click="loadEnv">查询</el-button>
          <span class="muted">有效样本 {{env?.valid_samples??'—'}} 条 · {{env?.note||'仅统计VALID质量样本'}}</span>
        </div>
        <el-alert v-if="error" :title="error" type="error" show-icon :closable="false" class="space-top" />
        <div ref="envChart" class="stat-chart tall" role="img" aria-label="四项环境指标日均值曲线" />
        <DataTable :rows="envRows.map(d=>({date:d.date,temp:`${fmt(d.temperature?.min)}~${fmt(d.temperature?.max)}℃，均 ${fmt(d.temperature?.avg)}`,hum:`${fmt(d.humidity?.min)}~${fmt(d.humidity?.max)}%RH，均 ${fmt(d.humidity?.avg)}`,co2:`${fmt(d.co2?.min)}~${fmt(d.co2?.max)}ppm，均 ${fmt(d.co2?.avg)}`,lux:`${fmt(d.lux?.min)}~${fmt(d.lux?.max)}Lux，均 ${fmt(d.lux?.avg)}`,count:d.temperature?.count??0}))" :search="false" :columns="[['date','日期',null,110],['temp','温度（最低~最高，平均）',null,220],['hum','湿度（%RH）',null,220],['co2','CO₂（ppm）',null,220],['lux','光照（Lux）',null,220],['count','样本数',null,90]]" />
      </section>
    </el-tab-pane>
    <el-tab-pane label="病害" name="disease">
      <section class="panel">
        <div class="filter-row">
          <el-date-picker v-model="diseaseRange" type="daterange" value-format="YYYY-MM-DD" range-separator="至" start-placeholder="开始日期" end-placeholder="结束日期" style="width:260px" />
          <el-checkbox v-model="diseaseOnlyBatch" :disabled="!batchId">仅当前批次{{batchId?`（#${batchId}）`:''}}</el-checkbox>
          <el-button type="primary" :loading="busy" @click="loadDisease">查询</el-button>
          <span class="muted">事件总数 {{disease?.total??'—'}} · 演示来源 {{disease?.demo_count??0}} 条（与真实来源分开统计）</span>
        </div>
        <el-alert v-if="error" :title="error" type="error" show-icon :closable="false" class="space-top" />
        <div class="chart-duo">
          <div><h3>病害类别占比</h3><div ref="pieChart" class="stat-chart" role="img" aria-label="病害类别占比环形图" /></div>
          <div><h3>风险等级分布</h3><div ref="riskChart" class="stat-chart" role="img" aria-label="风险等级柱状图" /></div>
        </div>
        <div class="source-row">
          <span class="muted">来源分布：</span>
          <el-tag v-for="[s,n] in sourceEntries" :key="s" :type="s==='demo'?'warning':'info'" :effect="s==='demo'?'dark':'plain'" size="small">{{diseaseSources[s]||s}} {{n}} 条</el-tag>
        </div>
        <h3 class="space-top">最近事件</h3>
        <DataTable :rows="recentRows" :search="false" :columns="[['detection_time','检测时间','time',170],['disease_name','病害'],['riskText','风险','tag'],['sourceText','来源',null,110],['statusText','告警状态','tag'],['reviewText','复核状态','tag']]" />
      </section>
    </el-tab-pane>
    <el-tab-pane label="设备使用" name="device">
      <section class="panel">
        <div class="filter-row">
          <el-date-picker v-model="deviceRange" type="daterange" value-format="YYYY-MM-DD" range-separator="至" start-placeholder="开始日期" end-placeholder="结束日期" style="width:260px" />
          <el-button type="primary" :loading="busy" @click="loadDevices">查询</el-button>
          <span class="muted">设备 {{devices?.devices_online??'—'}}/{{devices?.devices_total??'—'}} 在线 · {{devices?.note||''}}</span>
        </div>
        <el-alert v-if="error" :title="error" type="error" show-icon :closable="false" class="space-top" />
        <div ref="deviceChart" class="stat-chart" role="img" aria-label="各执行设备指令次数柱状图" />
        <DataTable :rows="deviceRows.map(d=>({...d,deviceName:label(d.device),runtimeText:runtimeText(d)}))" :search="false" :columns="[['deviceName','执行设备',null,120],['command_count','指令次数'],['succeeded','成功'],['failed','失败'],['timed_out','超时'],['cancelled','取消'],['avg_software_link_seconds','平均软件链路（秒）',null,150],['runtimeText','运行时长',null,150]]" />
        <p class="muted">运行时长仅在设备回执反馈时可得；无反馈显示「未知（无反馈）」。</p>
      </section>
    </el-tab-pane>
    <el-tab-pane label="生长日志" name="growth">
      <section class="panel">
        <div class="filter-row">
          <el-date-picker v-model="growthRange" type="daterange" value-format="YYYY-MM-DD" range-separator="至" start-placeholder="开始日期" end-placeholder="结束日期" style="width:260px" />
          <el-button type="primary" :loading="busy" @click="loadGrowth">查询</el-button>
          <span class="muted">观察记录 {{growth?.total_records??'—'}} 条 · {{growth?.note||''}}</span>
        </div>
        <el-alert v-if="error" :title="error" type="error" show-icon :closable="false" class="space-top" />
        <div ref="growthChart" class="stat-chart" role="img" aria-label="生长阶段分布与最新高度图" />
        <h3>阶段统计</h3>
        <DataTable :rows="stageRows" :search="false" :columns="[['stage','生长阶段',null,130],['records','观察记录'],['measured','已测高度'],['latest_height_mm','该阶段最新高度（mm）',null,170]]" />
        <h3 class="space-top">批次清单（{{batchRows.length}}）</h3>
        <DataTable :rows="batchRows" :search="false" :columns="[['code','批次编号',null,150],['name','批次名称',null,170],['stage','生长阶段'],['archived','已归档']]" />
      </section>
    </el-tab-pane>
    <el-tab-pane label="批次分析" name="batch-analysis" lazy>
      <BatchAnalysis :api="api" :batch-id="batchId" :can-write="canWrite" :requested-run="targetAnalysis" />
    </el-tab-pane>
    <el-tab-pane label="包装溯源" name="package-trace" lazy>
      <PackageTrace :api="api" :batch-id="batchId" :can-write="canWrite" @open-analysis="openAnalysis" />
    </el-tab-pane>
  </el-tabs>
</template>
<style scoped>
.stat-chart{height:260px;width:100%}
.stat-chart.tall{height:300px}
.chart-duo{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:18px}
.chart-duo h3{color:#42564c}
.source-row{display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-top:12px}
@media(max-width:1000px){.chart-duo{grid-template-columns:1fr}}
</style>
