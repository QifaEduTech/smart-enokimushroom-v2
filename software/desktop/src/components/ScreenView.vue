<script setup>
import {computed,ref,reactive,onMounted,onBeforeUnmount,nextTick} from 'vue'
import * as echarts from 'echarts/core'
import {LineChart,PieChart} from 'echarts/charts'
import {GridComponent,TooltipComponent,LegendComponent,TitleComponent} from 'echarts/components'
import {CanvasRenderer} from 'echarts/renderers'
import {diseaseSources,label,time} from '../api.mjs'
echarts.use([LineChart,PieChart,GridComponent,TooltipComponent,LegendComponent,TitleComponent,CanvasRenderer])

const props=defineProps({api:{type:Function,required:true}})
const emit=defineEmits(['back'])
const summary=ref(null),dstats=ref(null),envToday=ref(null),events=ref([]),devices=ref([]),alarms=ref([]),batches=ref([]),tele=ref([])
const infLatest=ref(null)
const clock=ref(''),screenError=ref('')
const cameraImage=ref(''),cameraError=ref(false),cameraLoading=ref(true),cameraNote=ref('')
const cameraCode=ref(''),cameraFrames=ref(0),cameraMode=ref('idle')
const hero=ref(null),heroImage=ref('')
const trendRoot=ref(null),pieRoot=ref(null)
let alive=true,pollTimer=null,clockTimer=null,imageRevision=0,cameraExpiresAt=0,cameraRetryAt=0
// 默认走平台 MJPEG 实时流；VITE_SCREEN_CAMERA_URL 仅用于切换为外部快照轮询地址。
const cameraSnapshotUrl=import.meta.env.VITE_SCREEN_CAMERA_URL||''
const cameraPreferredCode=import.meta.env.VITE_SCREEN_CAMERA_CODE||'ESP32-P4'
const CAMERA_TICKET_RENEW_S=30,CAMERA_RETRY_DELAY_S=3
const CAMERA_STALL_S=15
let cameraLastFrameAt=0,cameraOpenedAt=0,cameraSnapshotAt=0
const charts=[]
const cyan='#38c8ff',green='#45f5a8',orange='#ff9d4d',red='#ff6b81',gold='#ffd24d'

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
function tick(){
  const d=new Date()
  clock.value=`${d.toLocaleDateString('zh-CN',{year:'numeric',month:'2-digit',day:'2-digit'})} ${d.toLocaleTimeString('zh-CN',{hour12:false})}`
  watchCamera()
}
async function poll(){
  try{
    const nowS=Math.floor(Date.now()/1000)
    const day=new Intl.DateTimeFormat('en-CA',{timeZone:'Asia/Shanghai'}).format(new Date())
    const [s,ds,et,ev,dv,al,bt,tl,inf]=await Promise.all([
      props.api('/stats/summary'),
      props.api('/stats/disease'),
      props.api(`/stats/environment?start=${day}&end=${day}`),
      props.api('/disease-events?limit=8'),
      props.api('/devices'),
      props.api('/alarms?limit=10'),
      props.api('/batches'),
      props.api(`/telemetry?start=${nowS-86400}&end=${nowS+1}&limit=500`),
      props.api('/inferences/latest').catch(()=>null),
    ])
    if(!alive)return
    summary.value=s;dstats.value=ds;envToday.value=et;events.value=ev.items||[]
    devices.value=dv;alarms.value=al;batches.value=bt||[];infLatest.value=inf
    tele.value=[...(tl.items||[])].sort((a,b)=>(a.at??0)-(b.at??0))
    screenError.value=''
    await nextTick();drawTrend();drawPie();loadHero()
  }catch(e){if(alive&&e.name!=='AbortError')screenError.value=e.message}
}
async function initCamera(){
  if(cameraSnapshotUrl){startCameraSnapshot();return}
  try{
    const list=await props.api('/cameras')
    if(!alive)return
    const pick=list.find(c=>!c.archived&&c.device_id===cameraPreferredCode)||list.find(c=>!c.archived)
    if(!pick)throw new Error('尚未收到摄像头推送：设备推图后平台会自动建档并接上画面')
    cameraCode.value=pick.device_id
    await openCameraStream()
  }catch(e){
    if(!alive)return
    cameraMode.value='error'
    cameraError.value=true
    cameraNote.value=e.message||'摄像头实时画面不可用'
    cameraRetryAt=Math.floor(Date.now()/1000)+CAMERA_RETRY_DELAY_S
  }
}
async function openCameraStream(){
  const now=Math.floor(Date.now()/1000)
  cameraLoading.value=true;cameraError.value=false;cameraNote.value=''
  try{
    const r=await props.api(`/cameras/${encodeURIComponent(cameraCode.value)}/stream-ticket`)
    if(!alive)return
    cameraMode.value='live'
    cameraExpiresAt=now+r.expires_in
    cameraRetryAt=0
    cameraFrames.value=0
    cameraLastFrameAt=0
    cameraOpenedAt=now
    cameraImage.value=r.url
  }catch(e){
    if(!alive)return
    cameraError.value=true
    cameraNote.value=e.message||'实时画面接入失败'
    cameraRetryAt=Math.floor(Date.now()/1000)+CAMERA_RETRY_DELAY_S
  }
}
function startCameraSnapshot(){
  cameraMode.value='snapshot'
  const url=new URL(cameraSnapshotUrl,location.href)
  url.searchParams.set('_screen',Date.now().toString())
  cameraImage.value=url.href
  cameraLoading.value=true
  cameraError.value=false
}
function onCameraFrame(){
  cameraLoading.value=false;cameraError.value=false;cameraNote.value=''
  cameraLastFrameAt=Math.floor(Date.now()/1000)
  cameraFrames.value++
}
function onCameraError(){
  cameraLoading.value=false;cameraError.value=true
  const now=Math.floor(Date.now()/1000)
  if(cameraMode.value==='live'){
    cameraNote.value='实时画面连接中断，正在自动重连'
    cameraRetryAt=now+CAMERA_RETRY_DELAY_S
  } else cameraNote.value='摄像头画面不可用，请检查摄像头服务与网络连接'
}
function watchCamera(){
  const now=Math.floor(Date.now()/1000)
  if(cameraMode.value==='snapshot'){if(now-cameraSnapshotAt>=10){cameraSnapshotAt=now;startCameraSnapshot()}return}
  if(cameraMode.value==='error'){if(cameraRetryAt&&now>=cameraRetryAt)initCamera();return}
  if(cameraMode.value!=='live')return
  if(!cameraError.value&&cameraExpiresAt-now<=CAMERA_TICKET_RENEW_S){openCameraStream();return}
  if(cameraError.value&&cameraRetryAt&&now>=cameraRetryAt){openCameraStream();return}
  const idle=cameraLastFrameAt?now-cameraLastFrameAt:now-cameraOpenedAt
  if(!cameraError.value&&idle>=CAMERA_STALL_S)cameraNote.value=cameraLastFrameAt?`设备已 ${idle}s 未推送新画面`:'等待设备推送画面…'
}
async function loadHero(){
  // 优先展示视觉检测模块的最新推理结果；无推理记录时回退到病害事件。
  const inf=infLatest.value
  const target=inf
    ?{kind:'inference',id:`inf-${inf.id}`,boxes:inf.detections||[],source:inf.source,at:inf.at,
      imageUrl:`/inferences/${inf.id}/image`}
    :((events.value.find(e=>(e.boxes||[]).length))||null)
  if(!target){if(hero.value){hero.value=null;imageRevision++;if(heroImage.value)URL.revokeObjectURL(heroImage.value);heroImage.value=''}return}
  if(hero.value?.id===target.id&&heroImage.value)return
  const rev=++imageRevision
  try{
    const url=target.kind==='inference'?target.imageUrl:`/disease-events/${target.id}/image`
    const blob=await props.api(url,{blob:true})
    if(!alive||rev!==imageRevision)return
    if(heroImage.value)URL.revokeObjectURL(heroImage.value)
    heroImage.value=URL.createObjectURL(blob);hero.value=target
  }catch{}
}
const openAlarms=computed(()=>alarms.value.filter(a=>['open','acknowledged'].includes(a.status)))
const cameraModeText=computed(()=>({live:'实时推送',snapshot:'快照轮询',error:'画面不可用',idle:'接入中'}[cameraMode.value]||'接入中'))
const hasBusinessData=computed(()=>Boolean(summary.value?.latest?.length||tele.value.length||alarms.value.length||events.value.length))
const riskLevel=computed(()=>{
  if(!hasBusinessData.value)return{text:'暂无数据',cls:'safe'}
  const ev=events.value
  if(ev.some(e=>e.risk_level==='HIGH'))return{text:'高风险',cls:'danger'}
  if(ev.some(e=>e.risk_level==='MEDIUM'))return{text:'中风险',cls:'warn'}
  if(openAlarms.value.length)return{text:'需要关注',cls:'warn'}
  return{text:'运行正常',cls:'safe'}
})
const riskScore=computed(()=>{
  if(!hasBusinessData.value)return null
  const n=level=>events.value.filter(e=>e.risk_level===level).length
  return Math.min(100,openAlarms.value.length*12+n('HIGH')*25+n('MEDIUM')*12)
})
const demoLatest=computed(()=>events.value[0]?.source==='demo')
const advice=computed(()=>{
  if(!hasBusinessData.value)return'暂无足够业务数据，暂不生成处置建议。'
  const a=openAlarms.value[0]
  const types=[a?.type||'',...alarms.value.slice(0,4).map(x=>x.type||'')].join('|')
  if(types.includes('CO2'))return'存在 CO₂ 相关告警：请核对当前采样、阶段配方与风机回执，人工确认后按预案处置。'
  if(types.includes('HUMIDITY'))return'存在湿度相关告警：请核对加湿设备状态、回执和阶段配方，人工确认后调整。'
  if(types.includes('TEMP'))return'存在温度相关告警：请核对温控与通风链路，避免仅凭单次采样直接处置。'
  if(types.includes('OFFLINE')||types.includes('TIMEOUT')||types.includes('COMMAND'))return'存在设备链路告警：请依次核对采样、命令接收、驱动调用和回执主题。'
  if(types.includes('VISION'))return'存在视觉候选事件：请人工复核原图、标签和风险来源，必要时采样送检。'
  return'当前无开放告警；请按计划巡检并保留采样、识别与回执记录。'
})
const diseaseCount=computed(()=>Object.keys(dstats.value?.by_disease||{}).length)
const shares=computed(()=>{
  const map=dstats.value?.by_disease||{}
  const total=Object.values(map).reduce((a,b)=>a+b,0)
  if(!total)return{disease:'—',pest:'—'}
  let pest=0
  for(const[name,v]of Object.entries(map))if(/虫/.test(name))pest+=v
  return{disease:`${((total-pest)/total*100).toFixed(0)}%`,pest:`${(pest/total*100).toFixed(0)}%`}
})
const recentConf=computed(()=>{
  const first=dstats.value?.recent?.[0]||events.value[0]
  const list=first?.boxes||[]
  const max=Math.max(...list.map(b=>b.confidence??0).filter(Number.isFinite),-1)
  return max>=0?`${(max*100).toFixed(1)}%`:'—'
})
const confOf=item=>{
  const list=item.boxes||[]
  const max=Math.max(...list.map(b=>b.confidence??0).filter(Number.isFinite),-1)
  return max>=0?max:0
}
const reading=computed(()=>{
  const r=summary.value?.latest?.[0]?.reading
  if(r)return{...r,quality:summary.value.latest[0].quality,at:summary.value.latest[0].at,from:summary.value.latest[0]}
  const last=tele.value[tele.value.length-1]
  return last?{temperature:last.temperature,humidity:last.humidity,co2:last.co2,lux:last.lux,quality:last.quality,at:last.at,from:null}:null
})
const envCards=computed(()=>[
  {key:'temperature',name:'温度',unit:'℃',color:orange,value:reading.value?.temperature},
  {key:'humidity',name:'湿度',unit:'%RH',color:cyan,value:reading.value?.humidity},
  {key:'co2',name:'CO₂',unit:'ppm',color:green,value:reading.value?.co2},
  {key:'lux',name:'光照',unit:'Lux',color:gold,value:reading.value?.lux},
])
const roomDistribution=computed(()=>{
  const map={}
  for(const b of batches.value){const room=b.room||'未分配';map[room]=(map[room]||0)+1}
  return Object.entries(map).map(([name,value],i)=>({name,value,color:[cyan,green,orange,gold,'#c46bff','#ff6b81'][i%6]}))
})
const deviceStats=computed(()=>({
  online:devices.value.filter(d=>d.online).length,
  total:devices.value.length,
}))
const checks=computed(()=>{
  const types=openAlarms.value.map(a=>a.type||'').join('|')
  return[
    {name:'事件复核',desc:'核对原图、标签、风险来源与人工复核状态。',active:types.includes('VISION')},
    {name:'环境核查',desc:'核对采样时间、质量、阶段配方与近期趋势。',active:types.includes('CO2')||types.includes('HUMIDITY')||types.includes('TEMP')},
    {name:'设备链路',desc:'核对心跳、命令接收、驱动调用与回执主题。',active:types.includes('OFFLINE')||types.includes('TIMEOUT')||types.includes('COMMAND')},
    {name:'记录归档',desc:'保留处置依据、复测结果与版本信息。',active:openAlarms.value.length>0},
  ]
})
const boxColors=['#ff4d5e','#37e2b2','#ffd24d','#4da3ff','#c46bff','#ff9d4d']
function boxStyle(box,index){
  const[x1,y1,x2,y2]=box.bbox||[0,0,0,0]
  return{left:`${Math.min(x1,x2)*100}%`,top:`${Math.min(y1,y2)*100}%`,width:`${Math.abs(x2-x1)*100}%`,height:`${Math.abs(y2-y1)*100}%`,borderColor:boxColors[index%boxColors.length]}
}
const statusTag=s=>['resolved','recovered','closed','false_positive'].includes(s)?'safe':s==='acknowledged'?'warn':'danger'
function drawTrend(){
  if(!trendRoot.value)return
  const rows=tele.value.slice(-240)
  trackChart(trendRoot.value).setOption({
    animation:false,tooltip:{trigger:'axis'},legend:{textStyle:{color:'#9fc3e8',fontSize:11},top:0,right:8},
    grid:{top:30,right:44,bottom:24,left:44},
    xAxis:{type:'category',boundaryGap:false,data:rows.map(r=>new Date(r.at*1000).toLocaleTimeString('zh-CN',{hour12:false,hour:'2-digit',minute:'2-digit'})),axisLabel:{color:'#7d9cc4',fontSize:10},axisLine:{lineStyle:{color:'#23406e'}}},
    yAxis:[
      {type:'value',name:'℃',nameTextStyle:{color:'#7d9cc4'},scale:true,splitLine:{lineStyle:{color:'#16305a'}},axisLabel:{color:'#7d9cc4',fontSize:10}},
      {type:'value',name:'%RH',nameTextStyle:{color:'#7d9cc4'},scale:true,splitLine:{show:false},axisLabel:{color:'#7d9cc4',fontSize:10}},
    ],
    series:[
      {name:'温度',type:'line',showSymbol:false,lineStyle:{width:2,color:orange},itemStyle:{color:orange},data:rows.map(r=>r.quality==='VALID'?r.temperature??null:null)},
      {name:'湿度',type:'line',yAxisIndex:1,showSymbol:false,lineStyle:{width:2,color:cyan},itemStyle:{color:cyan},areaStyle:{color:cyan,opacity:.08},data:rows.map(r=>r.quality==='VALID'?r.humidity??null:null)},
    ]
  },true)
}
function drawPie(){
  if(!pieRoot.value)return
  trackChart(pieRoot.value).setOption({
    animation:false,tooltip:{trigger:'item'},
    title:roomDistribution.value.length?{
      text:String(batches.value.length),subtext:'批次总数',left:'center',top:'36%',
      textStyle:{color:'#ffffff',fontSize:24,fontWeight:'bold'},subtextStyle:{color:'#7d9cc4',fontSize:11},
    }:{show:false},
    series:[{type:'pie',radius:['55%','78%'],center:['50%','52%'],label:{show:false},
      data:roomDistribution.value.length?roomDistribution.value.map(d=>({name:d.name,value:d.value,itemStyle:{color:d.color}})):[{name:'暂无批次',value:0,itemStyle:{color:'#1d3a68'}}],
      itemStyle:{borderColor:'#0a1830',borderWidth:2}}],
  },true)
}
onMounted(()=>{
  tick();clockTimer=setInterval(tick,1000)
  poll();pollTimer=setInterval(poll,5000)
  initCamera()
})
onBeforeUnmount(()=>{
  alive=false
  clearInterval(pollTimer);clearInterval(clockTimer)
  imageRevision++
  if(heroImage.value)URL.revokeObjectURL(heroImage.value)
  for(const c of charts){c.observer.disconnect();c.chart.dispose()}
  charts.length=0
})
const srcText=s=>s==='demo'?'演示数据':diseaseSources[s]||label(s)
const alarmType=value=>({HIGH_CO2:'CO₂偏高',LOW_HUMIDITY:'湿度偏低',HIGH_TEMP:'温度过高',LOW_LUX:'光照偏低',OFFLINE:'数据离线',COMMAND_TIMEOUT:'指令超时'})[value]||(String(value||'').startsWith('VISION:')?'视觉候选':value||'未分类')
</script>
<template>
  <div class="screen" role="application" aria-label="智慧农业监控大屏">
    <div class="s-small-tip">当前窗口较小，建议在 ≥1024px 宽度的监控大屏上查看本页面</div>
    <header class="s-header">
      <div class="s-brand"><i></i><h1>菇智未来 · 智慧菌房监控系统</h1></div>
      <div class="s-clock"><strong>{{clock}}</strong></div>
      <button class="s-back" @click="emit('back')">返回工作台</button>
    </header>
    <el-alert v-if="screenError" :title="`数据刷新失败：${screenError}`" type="error" :closable="false" class="s-error" />
    <div class="s-grid">
      <div class="s-col">
        <section class="s-card grow3">
          <h3><i></i>摄像头实时画面
            <span class="cam-live" :class="cameraMode==='live'&&!cameraError?'live':'warn'"><i></i>{{cameraModeText}}</span>
            <small class="s-sub-inline">{{cameraCode?`${cameraCode} · ${cameraFrames} 帧`:'未接入'}}</small>
          </h3>
          <div class="hero camera-hero">
            <img v-show="!cameraError && !cameraLoading" :src="cameraImage" alt="摄像头实时画面" @load="onCameraFrame" @error="onCameraError" />
            <div v-if="cameraError" class="hero-empty">{{cameraNote||'摄像头画面不可用'}}<br /><small>请确认摄像头已连上局域网并推送到平台 500 端口（接收端随平台自动启动）</small></div>
            <div v-else-if="cameraLoading" class="hero-empty">实时画面接入中…<br /><small>{{cameraNote||'等待设备推送第一帧'}}</small></div>
          </div>
          <div class="s-legend">
            <span>{{cameraMode==='snapshot'?'外部快照地址每 10 秒刷新一次':'平台 MJPEG 流，每 0.3 秒检测新帧'}}</span>
            <span v-if="cameraNote&&!cameraError&&!cameraLoading">{{cameraNote}}</span>
            <span>画面未自动进行病虫害识别</span>
          </div>
        </section>
        <section class="s-card grow2">
          <h3><i></i>病虫害识别结果</h3>
          <div class="hero">
            <template v-if="hero">
              <img v-if="heroImage" :src="heroImage" alt="最新病虫害识别图像" />
              <div v-else class="hero-empty">图像加载中…</div>
              <div v-for="(b,i) in hero.boxes||[]" :key="i" class="s-box" :style="boxStyle(b,i)">
                <span class="s-box-label" :style="{background:boxColors[i%boxColors.length]}">{{b.label}} {{b.confidence!=null?`${(b.confidence*100).toFixed(1)}%`:''}}</span>
              </div>
            </template>
            <div v-else class="hero-empty">暂无识别结果<br /><small>在「视觉检测」上传图片或设备推送画面后，这里展示最新识别图像</small></div>
          </div>
          <div class="s-legend">
            <span v-for="(b,i) in hero?.boxes||[]" :key="i"><i :style="{background:boxColors[i%boxColors.length]}"></i>{{b.label}} · {{b.confidence!=null?`${(b.confidence*100).toFixed(1)}%`:'—'}}</span>
            <span v-if="hero?.source==='demo'" class="s-badge demo">演示数据</span>
            <span v-else-if="hero?.kind==='inference'" class="s-badge plain">模型推理 · {{time(hero.at)}}</span>
            <span v-if="hero && !(hero.boxes||[]).length && hero.kind==='inference'" class="muted">该图像未检出目标</span>
          </div>
        </section>
        <section class="s-card grow3">
          <h3><i></i>种植区分布</h3>
          <div ref="pieRoot" class="chart pie" role="img" aria-label="各菌房批次分布环形图" />
        </section>
      </div>
      <div class="s-col">
        <section class="s-card">
          <h3><i></i>风险等级</h3>
          <div class="risk-row">
            <div class="risk-text" :class="riskLevel.cls">{{riskLevel.text}}</div>
            <div class="risk-score"><strong>{{riskScore??'—'}}</strong><span>规则风险指数</span></div>
          </div>
          <p class="s-sub">{{!hasBusinessData?'暂无业务数据':openAlarms.length?`开放告警 ${openAlarms.length} 条 · 事件总数 ${events.length}`:'无开放告警'}}</p>
        </section>
        <section class="s-card">
          <h3><i></i>规则分析建议</h3>
          <p class="advice">{{advice}}</p>
          <p v-if="demoLatest" class="s-sub"><span class="s-badge demo">演示数据</span> 最新识别事件为合成演示，仅用于流程演练</p>
        </section>
        <section class="s-card">
          <h3><i></i>规则统计</h3>
          <ul class="ai-list">
            <li><span>识别类别数</span><strong class="c-cyan">{{diseaseCount||'—'}}</strong></li>
            <li><span>病害占比</span><strong class="c-orange">{{shares.disease}}</strong></li>
            <li><span>虫害占比</span><strong class="c-green">{{shares.pest}}</strong></li>
            <li><span>最近置信度</span><strong class="c-gold">{{recentConf}}</strong></li>
          </ul>
          <p class="s-sub">仅统计已接入事件，不构成诊断或防治处方。{{envToday?.valid_samples!=null?`今日有效样本 ${envToday.valid_samples} 条`:''}}{{dstats?.total!=null?` · 近7日事件 ${dstats.total} 条`:''}}</p>
        </section>
        <section class="s-card grow2">
          <h3><i></i>识别详情</h3>
          <el-empty v-if="!events.length" description="暂无识别事件" :image-size="46" />
          <ul v-else class="detail-list">
            <li v-for="e in events.slice(0,5)" :key="e.id">
              <div class="detail-line"><span class="detail-name">{{e.disease_name}}</span><span class="s-badge" :class="e.source==='demo'?'demo':'plain'">{{srcText(e.source)}}</span><strong>{{e.boxes?.length?`${(confOf(e)*100).toFixed(1)}%`:'—'}}</strong></div>
              <div class="bar"><i :style="{width:`${Math.round(confOf(e)*100)}%`,background:e.risk_level==='HIGH'?red:e.risk_level==='MEDIUM'?gold:green}"></i></div>
            </li>
          </ul>
        </section>
      </div>
      <div class="s-col">
        <section class="s-card">
          <h3><i></i>环境监测 <small class="s-sub-inline">{{reading?.at?time(reading.at):'暂无采样'}}{{reading?.quality?` · ${label(reading.quality)}`:''}}</small></h3>
          <div class="env-grid">
            <div v-for="c in envCards" :key="c.key" class="env-item">
              <span class="env-name">{{c.name}}</span>
              <strong :style="{color:c.color}">{{c.value??'—'}}<small>{{c.unit}}</small></strong>
            </div>
          </div>
        </section>
        <section class="s-card grow2">
          <h3><i></i>温湿度趋势 <small class="s-sub-inline">最近24小时</small></h3>
          <div ref="trendRoot" class="chart trend" role="img" aria-label="最近24小时温湿度趋势曲线" />
        </section>
        <section class="s-card grow2">
          <h3><i></i>历史预警记录</h3>
          <table class="s-table">
            <thead><tr><th>时间</th><th>类型</th><th>状态</th></tr></thead>
            <tbody>
              <tr v-for="a in alarms.slice(0,6)" :key="a.id">
                <td>{{time(a.at)}}</td>
                <td class="ellipsis">{{alarmType(a.type)}}</td>
                <td><span class="s-badge" :class="statusTag(a.status)">{{label(a.status)}}</span></td>
              </tr>
              <tr v-if="!alarms.length"><td colspan="3" class="s-none">暂无预警记录</td></tr>
            </tbody>
          </table>
        </section>
      </div>
    </div>
    <div class="s-bottom">
      <section class="s-card">
        <h3><i></i>设备运行状态 <small class="s-sub-inline">{{deviceStats.online}}/{{deviceStats.total}} 在线</small></h3>
        <el-empty v-if="!devices.length" description="暂无登记设备" :image-size="40" />
        <div v-else class="device-row">
          <span v-for="d in devices.slice(0,10)" :key="d.device_id" class="device-chip" :class="{off:!d.online}">
            <i :class="d.online?'on':'off'"></i>{{d.device_id}}<small>{{label(d.type)}}</small>
          </span>
          <span v-if="devices.length>10" class="device-more">+{{devices.length-10}}</span>
        </div>
      </section>
      <section class="s-card">
        <h3><i></i>处置检查清单</h3>
        <div class="treat-grid">
          <div v-for="t in checks" :key="t.name" class="treat" :class="{active:t.active}">
            <strong>{{t.name}}</strong><p>{{t.desc}}</p>
          </div>
        </div>
      </section>
    </div>
  </div>
</template>
<style scoped>
.screen{position:fixed;inset:0;z-index:60;display:flex;flex-direction:column;gap:12px;padding:14px 18px 16px;overflow:auto;
  background:radial-gradient(1200px 500px at 50% -10%,#0d2b56 0%,transparent 60%),linear-gradient(160deg,#050a1f 0%,#0a1830 55%,#071226 100%);
  color:#cfe6ff;font-size:13px}
.s-small-tip{display:none;background:#3a2c10;color:#ffd24d;border:1px solid #8a6d1d;border-radius:8px;padding:8px 14px;font-size:12px}
.s-header{display:flex;align-items:center;gap:18px;padding:10px 6px}
.s-brand{display:flex;align-items:center;gap:12px;flex:1}
.s-brand i{width:10px;height:26px;border-radius:3px;background:linear-gradient(180deg,#38c8ff,#0e5d8a);box-shadow:0 0 12px rgba(56,200,255,.8)}
.s-brand h1{margin:0;font-size:22px;font-weight:700;letter-spacing:4px;color:#fff;text-shadow:0 0 18px rgba(56,200,255,.55)}
.s-clock{flex:none;padding:6px 16px;border:1px solid rgba(0,200,255,.3);border-radius:8px;background:rgba(10,30,60,.6);box-shadow:0 0 14px rgba(0,120,220,.25) inset}
.s-clock strong{font-size:16px;color:#45f5a8;font-variant-numeric:tabular-nums;letter-spacing:1px}
.s-back{flex:none;cursor:pointer;background:transparent;color:#8fd8ff;border:1px solid rgba(0,200,255,.4);border-radius:8px;padding:8px 18px;font-size:13px}
.s-back:hover{background:rgba(0,200,255,.12);box-shadow:0 0 12px rgba(0,200,255,.35)}
.s-error{max-width:720px}
.s-grid{display:grid;grid-template-columns:minmax(0,1.15fr) minmax(0,1fr) minmax(0,1fr);gap:12px;align-items:stretch}
.s-col{display:flex;flex-direction:column;gap:12px;min-width:0}
.s-card{position:relative;background:rgba(10,30,60,.5);border:1px solid rgba(0,200,255,.25);border-radius:10px;padding:12px 14px;min-width:0;box-shadow:0 0 16px rgba(2,60,130,.25) inset}
.s-card::before{content:'';position:absolute;top:0;left:12px;right:12px;height:1px;background:linear-gradient(90deg,transparent,rgba(0,229,255,.75),transparent)}
.grow2{flex:2}.grow3{flex:3}
.s-card h3{display:flex;align-items:center;gap:8px;margin:0 0 10px;font-size:14px;font-weight:700;color:#fff;letter-spacing:1px}
.s-card h3 i{width:4px;height:14px;border-radius:2px;background:linear-gradient(180deg,#38c8ff,#0a4a7a);box-shadow:0 0 8px rgba(56,200,255,.8)}
.s-card h3 small{font-weight:400;font-size:11px}
.s-sub-inline{margin-left:auto;color:#7d9cc4}
.hero{position:relative;border-radius:8px;overflow:hidden;background:#050b18;min-height:190px}
.hero img{display:block;width:100%;height:auto}
.hero-empty{display:flex;flex-direction:column;align-items:center;justify-content:center;min-height:190px;color:#5f7ea8;text-align:center;line-height:2}
.camera-hero{min-height:300px}
.camera-hero img{width:100%;height:300px;object-fit:contain}
.camera-hero .hero-empty{min-height:300px}
.cam-live{display:inline-flex;align-items:center;gap:5px;font-size:11px;font-weight:600;letter-spacing:1px;padding:1px 9px;border-radius:11px;border:1px solid rgba(255,107,129,.5);background:rgba(255,107,129,.16);color:#ff6b81}
.cam-live i{width:7px;height:7px;border-radius:50%;background:currentColor;box-shadow:0 0 8px currentColor;animation:camPulse 1.2s ease-in-out infinite}
.cam-live.warn{border-color:rgba(255,210,77,.5);background:rgba(255,210,77,.14);color:#ffd24d}
@keyframes camPulse{0%,100%{opacity:1;transform:scale(1)}50%{opacity:.3;transform:scale(.7)}}
.s-box{position:absolute;border:2px solid;pointer-events:none}
.s-box-label{position:absolute;top:-20px;left:-2px;color:#fff;font-size:11px;line-height:18px;padding:0 6px;border-radius:3px;white-space:nowrap}
.s-legend{display:flex;flex-wrap:wrap;gap:8px;margin-top:10px;font-size:12px;color:#a9c8e8}
.s-legend span{display:inline-flex;align-items:center;gap:5px}
.s-legend i{width:10px;height:10px;border-radius:2px;display:inline-block}
.s-badge{display:inline-flex;align-items:center;border-radius:4px;padding:1px 7px;font-size:11px;line-height:18px}
.s-badge.demo{background:rgba(255,157,77,.2);color:#ffb066;border:1px solid rgba(255,157,77,.55)}
.s-badge.plain{background:rgba(56,200,255,.12);color:#8fd8ff;border:1px solid rgba(56,200,255,.35)}
.s-badge.safe{background:rgba(69,245,168,.12);color:#45f5a8;border:1px solid rgba(69,245,168,.4)}
.s-badge.warn{background:rgba(255,210,77,.14);color:#ffd24d;border:1px solid rgba(255,210,77,.45)}
.s-badge.danger{background:rgba(255,107,129,.16);color:#ff6b81;border:1px solid rgba(255,107,129,.5)}
.chart{width:100%}
.chart.trend{height:170px}
.chart.pie{height:190px}
.risk-row{display:flex;align-items:center;justify-content:space-between;gap:14px}
.risk-text{font-size:30px;font-weight:800;letter-spacing:3px}
.risk-text.safe{color:#45f5a8;text-shadow:0 0 16px rgba(69,245,168,.6)}
.risk-text.warn{color:#ffd24d;text-shadow:0 0 16px rgba(255,210,77,.55)}
.risk-text.danger{color:#ff6b81;text-shadow:0 0 16px rgba(255,107,129,.6)}
.risk-score{text-align:center;padding:6px 14px;border:1px solid rgba(0,200,255,.3);border-radius:10px;background:rgba(6,18,40,.6)}
.risk-score strong{display:block;font-size:24px;color:#38c8ff;font-variant-numeric:tabular-nums}
.risk-score span{font-size:11px;color:#7d9cc4}
.s-sub{margin:8px 0 0;font-size:12px;color:#7d9cc4}
.advice{margin:0;line-height:1.9;color:#e8f4ff}
.ai-list{list-style:none;margin:0;padding:0}
.ai-list li{display:flex;align-items:center;justify-content:space-between;padding:6px 2px;border-bottom:1px dashed rgba(56,200,255,.18);font-size:13px}
.ai-list strong{font-size:16px;font-variant-numeric:tabular-nums}
.c-cyan{color:#38c8ff}.c-green{color:#45f5a8}.c-orange{color:#ff9d4d}.c-gold{color:#ffd24d}
.detail-list{list-style:none;margin:0;padding:0}
.detail-list li{padding:6px 0;border-bottom:1px dashed rgba(56,200,255,.15)}
.detail-line{display:flex;align-items:center;gap:8px;font-size:12px}
.detail-name{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:#e8f4ff}
.detail-line strong{color:#45f5a8;font-variant-numeric:tabular-nums}
.bar{height:5px;border-radius:3px;background:#12305c;margin-top:5px;overflow:hidden}
.bar i{display:block;height:100%;border-radius:3px}
.env-grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:8px}
.env-item{background:rgba(6,18,40,.65);border:1px solid rgba(0,200,255,.18);border-radius:8px;padding:8px 6px;text-align:center}
.env-name{display:block;font-size:11px;color:#7d9cc4}
.env-item strong{display:block;margin-top:4px;font-size:17px;font-variant-numeric:tabular-nums}
.env-item strong small{font-size:10px;color:#7d9cc4;margin-left:2px}
.s-table{width:100%;border-collapse:collapse;font-size:12px}
.s-table th{color:#7d9cc4;font-weight:600;text-align:left;padding:4px 6px;border-bottom:1px solid rgba(56,200,255,.25)}
.s-table td{padding:5px 6px;border-bottom:1px dashed rgba(56,200,255,.14);color:#cfe6ff;font-variant-numeric:tabular-nums}
.s-table .ellipsis{max-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.s-none{color:#5f7ea8;text-align:center}
.s-bottom{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.7fr);gap:12px}
.device-row{display:flex;flex-wrap:wrap;gap:8px}
.device-chip{display:inline-flex;align-items:center;gap:6px;background:rgba(6,18,40,.65);border:1px solid rgba(0,200,255,.22);border-radius:7px;padding:5px 10px;font-size:12px;color:#e8f4ff}
.device-chip small{color:#7d9cc4;font-size:10px}
.device-chip.off{opacity:.6;border-color:rgba(255,107,129,.3)}
.device-chip i{width:7px;height:7px;border-radius:50%;display:inline-block}
.device-chip i.on{background:#45f5a8;box-shadow:0 0 8px rgba(69,245,168,.8)}
.device-chip i.off{background:#ff6b81;box-shadow:0 0 8px rgba(255,107,129,.6)}
.device-more{align-self:center;color:#7d9cc4;font-size:12px}
.treat-grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px}
.treat{background:rgba(6,18,40,.55);border:1px solid rgba(0,200,255,.18);border-radius:9px;padding:10px 12px}
.treat strong{color:#a9c8e8;font-size:13px}
.treat p{margin:6px 0 0;font-size:11px;line-height:1.7;color:#7d9cc4}
.treat.active{border-color:rgba(69,245,168,.6);background:rgba(69,245,168,.08);box-shadow:0 0 14px rgba(69,245,168,.15)}
.treat.active strong{color:#45f5a8}
@media(max-width:1023px){.s-small-tip{display:block}.s-grid,.s-bottom{grid-template-columns:1fr}.chart.trend{height:200px}}
</style>
