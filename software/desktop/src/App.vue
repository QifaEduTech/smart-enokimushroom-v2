<script setup>
import {computed,ref,reactive,watch,onMounted,onBeforeUnmount} from 'vue'
import {ElMessage,ElMessageBox} from 'element-plus'
import {Monitor,House,Odometer,Bell,Camera,TrendCharts,Reading,Document,Setting,Refresh,Plus,SwitchButton,ArrowRight,Sunny,Pouring,WindPower,Opportunity,DataBoard,Warning,DataAnalysis,Cpu,User,Search,ChatDotRound,Collection,Grid,Lock} from '@element-plus/icons-vue'
import DashboardOverview from './components/DashboardOverview.vue'
import DataTable from './components/DataTable.vue'
import TrendChart from './components/TrendChart.vue'
import AgentChat from './components/AgentChat.vue'
import KnowledgeDesk from './components/KnowledgeDesk.vue'
import RegistryView from './components/RegistryView.vue'
import UsersView from './components/UsersView.vue'
import DiseaseView from './components/DiseaseView.vue'
import StatsView from './components/StatsView.vue'
import ReportSeal from './components/ReportSeal.vue'
import ReportChainDesk from './components/ReportChainDesk.vue'
import ProductTraceDesk from './components/ProductTraceDesk.vue'

import ControlWidgets from './components/ControlWidgets.vue'
import LightAutomationCard from './components/LightAutomationCard.vue'
import HardwareSettings from './components/HardwareSettings.vue'
import ScreenView from './components/ScreenView.vue'
import AnnotationWorkshop from './components/AnnotationWorkshop.vue'
import HardwareCenter from './components/HardwareCenter.vue'
import {createClient,fresh,time,label} from './api.mjs'

function storedUser(){try{return JSON.parse(sessionStorage.getItem('enoki-user')||'null')}catch{return null}}
const token=ref(sessionStorage.getItem('enoki-token')||''),user=ref(storedUser())
const groups=[
  ['种植运行',[['overview','种植总览',Monitor],['batches','菌房与批次',House],['monitor','环境监测',Odometer],['alarms','告警与控制',Bell],['growth','生长记录',TrendCharts]]],
  ['视觉与数据',[['screen','监控大屏 ↗',DataBoard],['vision','视觉检测',Camera],['annotation','AI 数据工坊',Collection],['disease','病虫害事件',Warning],['stats','数据统计',DataAnalysis],['reports','报告与档案',Document],['proofs','区块链溯源',Lock]]],
  ['知识与智能',[['knowledge','知识库',Reading],['assistant','智能助手',ChatDotRound]]],
  ['平台管理',[['devices','设备与组织',Cpu],['hardware','硬件联调中心',Cpu],['codes','病害类别',Collection],['users','用户权限',User],['settings','系统配置',Setting]]],
]
const chatPanel=ref(null)
async function refreshPage(){await Promise.all([load(),chatPanel.value?.refresh?.()])}
const menu=groups.flatMap(([,items])=>items)
const menuGroups=computed(()=>groups.map(([title,items])=>[title,items.filter(m=>m[0]!=='users'||isAdmin.value)]))
const proofReportId=ref(null),proofView=ref('trace')
const assistantAnalysis = ref(null)
function openAssistantAnalysis(request) {
  if (request.batchId !== bid.value) return
  selectPage('stats')
  assistantAnalysis.value = request
}
const page=ref(menu.some(m=>m[0]===location.hash.slice(1).replace(/^\//,''))?location.hash.slice(1).replace(/^\//,''):'overview')
const title=computed(()=>menu.find(m=>m[0]===page.value)?.[1])
const batches=ref([]),bid=ref(null),data=reactive({overview:null,telemetry:[],telemetryNote:'',health:null,alarms:[],models:null,inferences:[],jobs:[],experiments:[],growth:null,documents:[],archive:null,settings:null,orgs:[],devices:[]})
const busy=ref(false),working=ref(false),error=ref(''),now=ref(Date.now()/1000),login=reactive({username:'admin',password:''}),loginError=ref('')
const batch=computed(()=>batches.value.find(b=>b.id===bid.value)),isAdmin=computed(()=>user.value?.role==='admin')
const isoDay=offset=>new Intl.DateTimeFormat('en-CA',{timeZone:'Asia/Shanghai'}).format(new Date(Date.now()+offset*86400000))
const monRange=ref([isoDay(-1),isoDay(0)]),monDevice=ref(''),monOrg=ref(null)
const monDevices=computed(()=>data.devices.filter(d=>d.type==='controller'))
const monLatest=computed(()=>data.telemetry[data.telemetry.length-1])
function qualityType(quality){return quality==='VALID'?'success':quality==='STALE'?'warning':quality==='OFFLINE'?'danger':'info'}
function fmtReading(value){return value==null||value===''?'—':Number.isFinite(Number(value))?String(Math.round(Number(value)*10)/10):String(value)}
function monQuery(){
  const p=new URLSearchParams()
  if(monOrg.value)p.set('org_id',String(monOrg.value))
  if(monDevice.value)p.set('device_code',monDevice.value)
  if(!monOrg.value&&!monDevice.value&&bid.value)p.set('batch_id',String(bid.value))
  const[r0,r1]=monRange.value||[]
  if(r0)p.set('start',r0)
  if(r1)p.set('end',r1)
  p.set('limit','500')
  return p.toString()
}
const metrics=[['temperature','温度','℃','#8b7964',Sunny],['humidity','湿度','%RH','#6a8790',Pouring],['co2','CO₂','ppm','#6b856d',WindPower],['lux','光照','Lux','#8c8569',Opportunity]]
const sample=computed(()=>data.overview?.latest),sampleFresh=computed(()=>fresh(sample.value,now.value))
const pending=computed(()=>data.alarms.filter(a=>!['closed','false_positive','resolved','recovered'].includes(a.status)))
let revision=0,controller,timer
function logout(){revision++;controller?.abort();token.value='';user.value=null;sessionStorage.removeItem('enoki-token');sessionStorage.removeItem('enoki-user');batches.value=[];bid.value=null;closePicture();inspection.value=null;login.password='';closeDialog();resetData()}
const api=createClient({getToken:()=>token.value,onUnauthorized:logout,getContext:()=>`${page.value}:${bid.value}`})
const loginHealth=ref(null),loginHealthError=ref(false)
async function readLoginHealth(){
  loginHealth.value=null;loginHealthError.value=false
  try{const state=await api('/health');loginHealth.value={database:state.database,model_ready:state.model_ready,embedding:state.embedding?.ready,llm_configured:state.llm_configured}}
  catch(e){if(e.name!=='AbortError')loginHealthError.value=true}
}
watch(()=>Boolean(token.value),signedIn=>{if(!signedIn)readLoginHealth()},{immediate:true})
function resetData(){Object.assign(data,{overview:null,telemetry:[],telemetryNote:'',health:null,alarms:[],models:null,inferences:[],jobs:[],experiments:[],growth:null,documents:[],archive:null,settings:null,orgs:[],devices:[]})}
async function signIn(){working.value=true;loginError.value='';try{const r=await api('/auth/login',{method:'POST',body:{username:login.username.trim(),password:login.password}});token.value=r.token;user.value=r.user;sessionStorage.setItem('enoki-token',r.token);sessionStorage.setItem('enoki-user',JSON.stringify(r.user));login.password='';await initialize()}catch(e){loginError.value=e.message}finally{working.value=false}}
async function initialize(){try{const list=await api('/batches');if(!token.value)return;batches.value=list;bid.value=(list.find(b=>!b.archived)??list[0])?.id??null;await load()}catch(e){error.value=e.message}}
async function load(quiet=false){
  if(!token.value)return
  controller?.abort();controller=new AbortController();const signal=controller.signal,version=++revision,id=bid.value,current=page.value
  if(!quiet){busy.value=true;error.value=''}
  const get=p=>api(p,{signal})
  try{
    const tasks={health:get('/health')}
    if(id){tasks.overview=get(`/batches/${id}/overview`);tasks.alarms=get(`/alarms?batch_id=${id}`)}
    if(id&&current==='overview')tasks.telemetry=get(`/batches/${id}/telemetry?limit=200`)
    if(current==='monitor'){
      if(!data.orgs.length)tasks.orgs=get('/orgs')
      if(!data.devices.length)tasks.devices=get('/devices')
      tasks.telemetry=get(`/telemetry?${monQuery()}`)
    }
    if(current==='batches')tasks.batches=get('/batches')
    if(current==='vision'){tasks.models=get('/models');tasks.jobs=get('/jobs');tasks.experiments=get('/experiments');if(id)tasks.inferences=get(`/batches/${id}/inferences`)}
    if(current==='growth'&&id)tasks.growth=get(`/batches/${id}/growth`)
    if(current==='knowledge')tasks.documents=get('/knowledge/documents')
    if(['reports','proofs'].includes(current)&&id)tasks.archive=get(`/batches/${id}/archive`)
    if(current==='codes')tasks.diseaseCodes=get('/disease-codes')
    if(current==='settings'&&isAdmin.value)tasks.settings=get('/settings')
    const pairs=await Promise.all(Object.entries(tasks).map(async([k,v])=>[k,await v]))
    if(version!==revision||!token.value)return
    for(const[k,v]of pairs){if(k==='batches')batches.value=v;else if(k==='telemetry'){const items=Array.isArray(v)?v:v.items||[];data.telemetry=[...items].sort((a,b)=>(a.at??0)-(b.at??0));data.telemetryNote=Array.isArray(v)?'':v.note||''}else if(k==='alarms')data.alarms=v.map(a=>({...a,vision:a.type.startsWith('VISION:'),type:a.type.startsWith('VISION:')?'病害识别':(alarmLabels[a.type]||a.type)}));else if(k==='documents')data.documents=(v||[]).map(d=>({...d,statusLabel:d.status==='archived'?'已移出检索':'已收录'}));else data[k]=v}
    if(current==='settings'&&data.settings)Object.assign(config,data.settings,{llm_api_key:'',embedding_api_key:''})
    error.value=''
  }catch(e){if(e.name!=='AbortError'&&version===revision)error.value=e.message}
  finally{if(version===revision)busy.value=false}
}
function openReportProof(reportId){
  selectPage('proofs')
  proofReportId.value=reportId
  proofView.value='reports'
}
function selectPage(value){if(value==='stats')assistantAnalysis.value=null;if(value==='proofs'){proofReportId.value=null;proofView.value='trace'}if(page.value===value)return;if(value==='screen'){window.open('#screen','_blank');return}page.value=value;location.hash=value}
function syncHash(){const value=location.hash.slice(1).replace(/^\//,'');if(menu.some(m=>m[0]===value))page.value=value}
function contextChanged(){closeDialog();closePicture();inspection.value=null;resetData();load()}
watch(page,contextChanged);watch(bid,contextChanged)
async function run(action,success='操作完成') {if(working.value)return false;working.value=true;const session=token.value;try{await action();if(session!==token.value)return false;ElMessage.success(success);await load();return true}catch(e){if(session===token.value)ElMessage.error(e.message);return false}finally{working.value=false}}
const dialog=reactive({open:false,title:'',fields:[],values:{},path:'',method:'POST',type:''})
function closeDialog(){dialog.open=false}
function openForm(title,fields,values,path,method='POST',type=''){Object.assign(dialog,{open:true,title,fields,values:{...values},path,method,type})}
const text=(key,name,required=true)=>({key,name,required}),number=(key,name,min,max)=>({key,name,type:'number',min,max}),select=(key,name,options)=>({key,name,type:'select',options})
const stages=['培育期','催蕾期','生长期','采收期'];const opts=values=>values.map(v=>[v,label(v)])
function createBatch(){openForm('新建种植批次',[text('code','批次编号'),text('name','批次名称'),text('room','菌房名称'),select('source','数据来源',[['simulated','模拟数据'],['replay','历史回放'],['device','设备上报']]),select('stage','生长阶段',opts(stages))],{source:'simulated',stage:'培育期'},'/batches')}
function editStage(row){openForm('调整生长阶段',[select('stage','生长阶段',opts(stages))],{stage:row.stage},`/batches/${row.id}`,'PATCH')}
async function archiveBatch(row){try{await ElMessageBox.confirm(`归档“${row.name}”后将暂停控制，历史记录保留。`,'归档批次',{type:'warning'});await run(async()=>{await api(`/batches/${row.id}`,{method:'PATCH',body:{archived:true}});batches.value=await api('/batches');if(bid.value===row.id)bid.value=batches.value.find(b=>!b.archived)?.id??null})}catch{}}
function modeForm(){openForm('切换控制模式',[select('mode','控制模式',opts(['AUTO','MANUAL','PAUSED']))],{mode:data.overview.batch.mode},`/batches/${bid.value}`,'PATCH')}
function scenarioForm(){openForm('切换模拟场景',[select('scenario','模拟场景',[['NORMAL','正常'],['LOW_HUMIDITY','湿度偏低'],['HIGH_CO2','CO₂偏高'],['HIGH_TEMP','高温'],['OFFLINE','设备失联'],['COMMAND_TIMEOUT','指令超时'],['RECOVERY','故障恢复']])],{scenario:data.overview.batch.scenario},`/batches/${bid.value}`,'PATCH')}
function editCode(row){if(!row)return;openForm('编辑病害类别映射',[text('name','显示名称'),select('risk_hint','风险提示',opts(['LOW','MEDIUM','HIGH','PENDING'])),text('note','备注',false)],{name:row.name,risk_hint:row.risk_hint,note:row.note||''},`/disease-codes/${row.code}`,'PUT')}
function recipeForm(){const r=data.overview.recipe;openForm('编辑阶段配方',[number('temperature_max','温度上限（℃）',5,40),number('humidity_min','湿度下限（%RH）',0,99),number('humidity_recover','湿度恢复值（%RH）',1,100),number('co2_max','CO₂上限（ppm）',400,8000),number('co2_recover','CO₂恢复值（ppm）',0,8000),number('lux_min','光照下限（lux，0=关闭自动补光）',0,20000),number('lux_recover','光照恢复值（lux，下限为0时也须为0）',0,20000),number('light_brightness','补光亮度（%，光照低于下限时上下排灯开启亮度）',0,100),number('hold_seconds','超限持续（秒）',0,300),number('cooldown_seconds','控制冷却（秒）',5,600),text('note','配方依据')],r,`/batches/${bid.value}/recipe`)}
function review(row){const actions=[['ack','确认'],['resolve','处置完成'],['false_positive','标记误报']];if(['resolved','recovered'].includes(row.status))actions.push(['close','关闭']);openForm(`处理告警 #${row.id}`,[select('action','处理方式',actions),text('note','处理依据'),...(row.vision?[select('risk_level','风险等级',opts(['PENDING','LOW','MEDIUM','HIGH']))]:[])],{action:'ack',note:'',risk_level:'PENDING'},`/alarms/${row.id}/review`)}
function growthForm(){openForm('新增生长观察',[select('stage','生长阶段',opts(stages)),number('height_mm','实测高度（mm，可留空）',0,1000),number('count','观察数量（可留空）',0,100000),text('method','测量方法'),text('note','观察记录')],{stage:batch.value.stage,height_mm:undefined,count:undefined,method:'人工观察',note:''},`/batches/${bid.value}/growth`)}
function modelForm(){openForm('登记模型',[text('name','模型名称'),text('version','版本'),text('path','权重路径（models/目录）'),text('classes','有序类别（英文逗号分隔）'),number('conf_threshold','置信度阈值',.01,.99),number('iou_threshold','IoU阈值',.01,.99),text('license','权重许可')],{name:'',version:'',path:'',classes:'',conf_threshold:.25,iou_threshold:.45,license:''},'/models','POST','model')}
function datasetForm(){openForm('检查数据集标签',[text('path','数据集路径（datasets/目录）'),text('classes','有序类别（英文逗号分隔）')],{path:'',classes:''},'/datasets/validate','POST','dataset')}
function experimentForm(){openForm('导入外部评估摘要',[{key:'json',name:'评估JSON',type:'textarea',required:true}],{json:JSON.stringify({name:'',dataset_version:'',model_version:'',split:'test',metrics:{},source:''},null,2)},'/experiments','POST','experiment')}
const inspection=ref(null)
async function submitForm(){let body={};for(const f of dialog.fields){const v=dialog.values[f.key];if(f.required&&(v==null||!String(v).trim())){ElMessage.warning(`请填写${f.name}`);return}body[f.key]=v??null}
  if(['model','dataset'].includes(dialog.type))body.classes=body.classes.split(',').map(v=>v.trim()).filter(Boolean)
  if(dialog.type==='experiment'){try{body=JSON.parse(body.json)}catch{ElMessage.error('JSON格式不正确');return}}
  const {path,method,type}=dialog
  await run(async()=>{const r=await api(path,{method,body});if(type==='dataset')inspection.value=r;closeDialog();if(path==='/batches'){batches.value=await api('/batches');bid.value=r.id}else if(path.startsWith('/batches/')&&(method==='PATCH'||path.endsWith('/growth')))batches.value=await api('/batches')})
}
async function upload(file,path,limit){if(!file)return;if(file.size>limit*1024*1024){ElMessage.error(`文件不能超过${limit}MB`);return}const form=new FormData();form.append('file',file);await run(()=>api(path,{method:'POST',body:form}),'上传完成')}
function fileSelected(e,path,limit){const f=e.target.files?.[0];e.target.value='';upload(f,path,limit)}
const picture=ref(''),selectedDetection=ref(null),imageMode=ref(true);let imageRevision=0
function closePicture(){imageRevision++;if(picture.value)URL.revokeObjectURL(picture.value);picture.value='';selectedDetection.value=null}
async function showImage(row){const version=++imageRevision,session=token.value,id=bid.value;try{const blob=await api(`/inferences/${row.id}/image?annotated=${imageMode.value}`,{blob:true});if(version!==imageRevision||session!==token.value||id!==bid.value)return;if(picture.value)URL.revokeObjectURL(picture.value);picture.value=URL.createObjectURL(blob);selectedDetection.value=row}catch(e){ElMessage.error(e.message)}}
const reportDate=ref(new Intl.DateTimeFormat('en-CA',{timeZone:'Asia/Shanghai'}).format(new Date())),period=ref('day')
async function report(){if(!reportDate.value){ElMessage.warning('请选择日期');return}await run(()=>api(`/batches/${bid.value}/reports?date=${reportDate.value}&period=${period.value}`,{method:'POST'}),'报告已生成')}
async function exportReport(row,format){try{const blob=await api(`/reports/${row.id}/export?format=${format}`,{blob:true});const url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download=`report-${row.id}.${format}`;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000)}catch(e){ElMessage.error(e.message)}}
async function explain(row){await run(async()=>{inspection.value=await api(`/reports/${row.id}/explain`,{method:'POST'})},'报告解释已返回')}
const config=reactive({llm_base_url:'',llm_model:'',embedding_base_url:'',embedding_model:'',llm_api_key:'',embedding_api_key:''})
async function saveConfig(){const body={};for(const k of ['llm_base_url','llm_model','embedding_base_url','embedding_model'])body[k]=config[k];for(const k of ['llm_api_key','embedding_api_key'])if(config[k])body[k]=config[k];await run(()=>api('/settings',{method:'PUT',body}),'配置已保存')}
const alarmLabels={LOW_HUMIDITY:'湿度偏低',HIGH_CO2:'CO₂偏高',HIGH_TEMP:'温度过高',LOW_LUX:'光照偏低',OFFLINE:'数据离线',COMMAND_TIMEOUT:'指令超时'}
const alarmColumns=[['at','发生时间','time',180],['type','类型'],['reason','告警依据',null,240],['status','状态','tag']]
const inferenceColumns=[['at','检测时间','time',180],['model_version','模型版本'],['risk_level','风险等级','tag'],['review_status','复核状态','tag'],['elapsed_ms','耗时（ms）']]
onMounted(()=>{window.addEventListener('hashchange',syncHash);if(token.value)initialize();timer=setInterval(()=>{now.value=Date.now()/1000;if(token.value&&!document.hidden&&!working.value&&!busy.value&&!dialog.open&&['overview','monitor','alarms'].includes(page.value))load(true)},5000)})
onBeforeUnmount(()=>{window.removeEventListener('hashchange',syncHash);clearInterval(timer);controller?.abort();if(picture.value)URL.revokeObjectURL(picture.value)})
</script>

<template>
<el-config-provider>
  <main v-if="!token" class="login-page">
    <section class="login-panel" aria-labelledby="sign-in-title">
      <div class="login-side">
        <div class="login-brand">
          <span class="logo-tile" aria-hidden="true"><el-icon><Grid /></el-icon></span>
          <div class="brand-copy"><strong>菇智未来</strong><small>种植管理系统</small></div>
        </div>
        <section class="connection-status" aria-labelledby="connection-title" aria-live="polite">
          <h2 id="connection-title">系统连接状态</h2>
          <p v-if="loginHealthError">暂时无法获取状态</p>
          <p v-else-if="!loginHealth">正在读取状态…</p>
          <dl v-else>
            <div v-for="[name, ready, yes, no] in [
              ['数据库', loginHealth.database == null ? null : loginHealth.database === 'ready', '已连接', '未就绪'],
              ['视觉模型', loginHealth.model_ready, '已就绪', '未就绪'],
              ['向量检索', loginHealth.embedding, '已就绪', '未就绪']
            ]" :key="name"><dt>{{ name }}</dt><dd :class="{ready: ready === true}">{{ ready === true ? yes : ready === false ? no : '待确认' }}</dd></div>
          </dl>
        </section>
      </div>
      <div class="login-card">
        <h1 id="sign-in-title">登录种植工作台</h1>
        <el-form label-position="top" @submit.prevent="signIn">
          <el-form-item label="账号"><el-input v-model="login.username" :prefix-icon="User" size="large" placeholder="请输入账号" autocomplete="username" aria-label="账号" /></el-form-item>
          <el-form-item label="密码"><el-input v-model="login.password" :prefix-icon="Lock" size="large" type="password" placeholder="请输入密码" show-password autocomplete="current-password" aria-label="密码" /></el-form-item>
          <el-alert v-if="loginError" :title="loginError" type="error" :closable="false" show-icon />
          <el-button native-type="submit" type="primary" size="large" :loading="working" :disabled="!login.username.trim() || !login.password" class="login-submit">登录 <el-icon><ArrowRight /></el-icon></el-button>
        </el-form>
      </div>
    </section>
  </main>
  <div v-else class="app-shell">
    <ScreenView v-if="page==='screen'" :api="api" @back="selectPage('overview')" />
    <template v-else>
    <aside class="sidebar">
      <div class="nav-label">工作空间</div>
      <el-menu :default-active="page" aria-label="工作空间导航" @select="selectPage">
        <el-menu-item-group v-for="g in menuGroups" :key="g[0]" :title="g[0]">
          <el-menu-item v-for="m in g[1]" :key="m[0]" :index="m[0]" :aria-label="m[1]" :aria-current="m[0] === page ? 'page' : undefined" :title="m[1]"><el-icon><component :is="m[2]" /></el-icon><span>{{m[1]}}</span></el-menu-item>
        </el-menu-item-group>
      </el-menu>
      <div class="sidebar-bottom"><i class="status-dot" :class="{offline:data.health?.database!=='ready'}" aria-hidden="true"></i>{{data.health?.database==='ready'?'数据库已连接':'连接状态待确认'}}</div>
    </aside>
    <div class="main-shell"><header class="topbar">
      <div class="breadcrumb" aria-label="当前位置"><span>{{ groups.find(([, items]) => items.some(m => m[0] === page))?.[0] }}</span><i aria-hidden="true">/</i><strong>{{title}}</strong></div>
      <div class="top-actions">
        <div class="batch-switch"><span aria-hidden="true">当前批次</span><el-select v-model="bid" placeholder="选择种植批次" aria-label="当前种植批次" class="batch-picker"><el-option v-for="b in batches" :key="b.id" :value="b.id" :label="`${b.code} · ${b.name}`" /></el-select></div>
        <el-button v-if="page==='batches'" type="primary" :icon="Plus" @click="createBatch">新建批次</el-button>
        <el-button :icon="Refresh" :loading="busy" class="refresh-action" title="刷新" aria-label="刷新" @click="refreshPage" />
        <div class="account-tools"><el-button v-if="isAdmin" text :icon="Setting" title="系统配置" aria-label="系统配置" @click="selectPage('settings')" /><span class="user-avatar" aria-hidden="true">{{user?.username?.slice(0,1).toUpperCase()}}</span><div class="account-copy"><strong :title="user?.username">{{user?.username}}</strong><small v-if="user?.role">{{label(user.role)}}</small></div><el-button text :icon="SwitchButton" title="退出登录" aria-label="退出登录" @click="logout" /></div>
      </div>
    </header>
    <main class="workspace">
    <el-alert v-if="error" :title="error" type="error" show-icon :closable="false" class="page-alert"><el-button text @click="load()">重试</el-button></el-alert>
    <el-empty v-if="!bid&&!['batches','vision','annotation','knowledge','assistant','settings','devices','hardware','users','disease','stats'].includes(page)" :description="batches.length?'请选择种植批次':'暂无种植批次'"><el-button type="primary" @click="selectPage('batches')">{{batches.length?'查看批次列表':'前往创建批次'}}</el-button></el-empty>
    <div v-else v-loading="busy" class="page-body">
      <DashboardOverview v-if="page==='overview'" :key="bid" :batch="batch" :overview="data.overview" :rows="data.telemetry" :metrics="metrics" :pending="pending" :alarm-columns="alarmColumns" :sample-fresh="sampleFresh" @navigate="selectPage" @review="review" />
      <template v-else-if="page==='monitor'">
        <section class="panel"><div class="filter-row">
          <el-date-picker v-model="monRange" type="daterange" value-format="YYYY-MM-DD" range-separator="至" start-placeholder="开始日期" end-placeholder="结束日期" :clearable="false" style="width:260px" aria-label="监测日期范围" />
          <el-select v-model="monOrg" clearable filterable placeholder="全部组织" style="width:180px" aria-label="组织筛选"><el-option v-for="o in data.orgs" :key="o.id" :value="o.id" :label="o.name" /></el-select>
          <el-select v-model="monDevice" clearable filterable placeholder="全部控制设备" style="width:200px" aria-label="设备筛选"><el-option v-for="d in monDevices" :key="d.device_id" :value="d.device_id" :label="`${d.device_id} · ${d.name||label(d.type)}`" /></el-select>
          <el-button type="primary" :icon="Search" :loading="busy" @click="load()">查询</el-button>
          <span class="muted">已加载 {{data.telemetry.length}} 条 · 选择组织或设备后跨批次查询，否则按当前批次</span>
        </div></section>
        <div class="metrics"><article v-for="m in metrics" :key="m[0]" class="metric-card"><div class="metric-heading"><span>{{m[1]}}</span><span class="metric-icon" :style="{'--metric-color':m[3]}"><el-icon><component :is="m[4]" /></el-icon></span></div><div class="metric-value">{{fmtReading(monLatest?.[m[0]])}}<small>{{m[2]}}</small></div><div class="metric-caption"><el-tag size="small" effect="plain" :type="qualityType(monLatest?.quality)">{{label(monLatest?.quality)}}</el-tag><span class="muted" style="margin-left:8px">最新采样 {{time(monLatest?.at)}}</span></div></article></div>
        <div class="section-heading"><h2>环境趋势</h2><span class="muted">最近 {{data.telemetry.length}} 条 · {{time(data.telemetry[0]?.at)}} ~ {{time(monLatest?.at)}}</span></div>
        <div class="chart-grid"><section v-for="m in metrics" :key="m[0]" class="panel chart-panel"><h3>{{m[1]}} <small>{{m[2]}}</small></h3><TrendChart v-if="data.telemetry.length" :rows="data.telemetry" :metric="m[0]" :name="m[1]" :unit="m[2]" :color="m[3]" /><el-empty v-else description="当前筛选范围暂无采样数据" :image-size="60" /></section></div>
        <section class="panel"><div class="section-heading"><h2>近期采样记录</h2><span class="muted">{{data.telemetryNote||'最近500条'}}</span></div><DataTable :rows="[...data.telemetry].reverse()" :columns="[['at','采样时间','time',180],['device_code','采集设备',null,140],['temperature','温度（℃）'],['humidity','湿度（%RH）'],['co2','CO₂（ppm）'],['lux','光照（Lux）'],['source','来源','tag'],['quality','质量','tag']]" /><label v-if="batch?.source==='replay'" class="file-button">导入回放CSV<input type="file" accept=".csv" :disabled="working" @change="fileSelected($event,`/batches/${bid}/replay`,2)" /></label></section>
      </template>
      <section v-else-if="page==='batches'" class="panel"><DataTable :rows="batches" :columns="[['code','批次编号',null,180],['name','批次名称',null,180],['room','菌房'],['stage','生长阶段'],['source','来源','tag'],['mode','控制模式','tag'],['archived','已归档']]"><template #actions="{row}"><el-button link type="primary" @click="bid=row.id;selectPage('overview')">查看</el-button><el-button link :disabled="row.archived" @click="editStage(row)">阶段</el-button><el-button link type="danger" :disabled="row.archived||working" @click="archiveBatch(row)">归档</el-button></template></DataTable></section>
      <template v-else-if="page==='alarms'"><section class="panel control-summary"><div><h2>控制状态 <el-tag>{{label(data.overview?.batch?.mode)}}</el-tag></h2><p class="muted">{{batch?.stage}} · 配方 v{{data.overview?.recipe?.version}} · {{batch?.archived?'批次已归档':'控制指令即时下发，人工现场确认设备状态'}}</p></div><div class="button-row"><el-button :disabled="!data.overview||working" @click="modeForm">切换模式</el-button><el-button :disabled="!data.overview||working" @click="recipeForm">阶段配方</el-button><el-button v-if="batch?.source==='simulated'" :disabled="!data.overview||working" @click="scenarioForm">模拟场景</el-button></div></section><LightAutomationCard :api="api" :batch-id="bid" :mode="data.overview?.batch?.mode" :recipe="data.overview?.recipe" :lux="data.overview?.latest?.lux ?? null" :outputs="data.overview?.batch?.state?.outputs" :archived="!!batch?.archived" @refresh="load(true)" /><ControlWidgets :api="api" :batch-id="bid" :mode="data.overview?.batch?.mode" :archived="!!batch?.archived" :commands="data.overview?.commands||[]" @refresh="load(true)" /><section class="panel"><h2>告警记录</h2><DataTable :rows="data.alarms" :columns="alarmColumns"><template #actions="{row}"><el-button link type="primary" :disabled="['closed','false_positive'].includes(row.status)||working" @click="review(row)">处理</el-button><el-button link @click="inspection=row">详情</el-button></template></DataTable></section><section class="panel"><h2>控制指令</h2><DataTable :rows="data.overview?.commands||[]" :columns="[['at','下发时间','time',180],['device','设备','tag'],['value','目标值（%）'],['status','执行状态','tag'],['reason','决策依据',null,240]]" /></section></template>
      <template v-else-if="page==='vision'"><el-alert :title="data.models?.model_ready?'模型已通过加载验证，可上传图片识别':'模型未就绪，请先登记有效权重并激活'" :type="data.models?.model_ready?'success':'warning'" show-icon :closable="false" /><el-tabs><el-tab-pane label="检测记录"><section class="panel"><div class="section-heading"><h2>图像与视频检测</h2><div class="button-row"><label class="file-button" :class="{disabled:!data.models?.model_ready||!bid||working}">上传图片<input type="file" accept="image/png,image/jpeg,image/webp" :disabled="!data.models?.model_ready||!bid||working" @change="fileSelected($event,`/batches/${bid}/vision`,10)" /></label><label class="file-button secondary" :class="{disabled:!data.models?.model_ready||!bid||working}">上传视频<input type="file" accept=".mp4,.avi,.mov" :disabled="!data.models?.model_ready||!bid||working" @change="fileSelected($event,`/batches/${bid}/video`,100)" /></label></div></div><p class="muted">图片最大10MB，视频最大100MB。风险等级通过人工复核记录。</p><DataTable :rows="data.inferences" :columns="inferenceColumns"><template #actions="{row}"><el-button link type="primary" @click="showImage(row)">查看图像</el-button><el-button link @click="inspection=row">详情</el-button></template></DataTable></section><section class="panel"><h2>视频任务</h2><DataTable :rows="data.jobs" :columns="[['id','任务编号'],['type','类型'],['status','状态','tag'],['frames','抽帧数'],['error','错误信息',null,220]]"><template #actions="{row}"><el-button link type="danger" :disabled="!['pending','running'].includes(row.status)||working" @click="run(()=>api(`/jobs/${row.id}/cancel`,{method:'POST'}),'任务已取消')">取消</el-button></template></DataTable></section></el-tab-pane><el-tab-pane label="模型与评估"><section class="panel"><div class="section-heading"><h2>模型版本</h2><el-button v-if="isAdmin" type="primary" @click="modelForm">登记模型</el-button></div><DataTable :rows="data.models?.items||[]" :columns="[['name','名称'],['version','版本'],['classes','类别',null,220],['active','已启用'],['license','许可']]"><template #actions="{row}"><el-button v-if="isAdmin" link type="primary" :disabled="row.active||working" @click="run(()=>api(`/models/${row.id}/activate`,{method:'POST'}),'模型已激活')">激活</el-button><el-button v-if="isAdmin" link type="danger" :disabled="row.active||working" @click="run(()=>api(`/models/${row.id}`,{method:'DELETE'}),'登记记录已删除')">删除</el-button></template></DataTable></section><section class="panel"><div class="section-heading"><h2>外部评估</h2><div v-if="isAdmin"><el-button @click="datasetForm">检查数据集</el-button><el-button @click="experimentForm">导入评估摘要</el-button></div></div><DataTable :rows="data.experiments" :columns="[['name','实验'],['model_version','模型版本'],['dataset_version','数据集'],['metrics','指标',null,220],['source','来源',null,200]]" /></section></el-tab-pane></el-tabs></template>
      <section v-else-if="page==='growth'" class="panel"><div class="section-heading"><div><h2>生长观察</h2><p class="muted">人工测量与观察记录{{data.growth?.observed_height_change_mm_per_day!=null?` · 已记录高度变化 ${data.growth.observed_height_change_mm_per_day} mm/天`:''}}</p></div><el-button type="primary" :icon="Plus" @click="growthForm">新增记录</el-button></div><DataTable :rows="data.growth?.items||[]" :columns="[['at','记录时间','time',180],['stage','阶段'],['height_mm','高度（mm）'],['count','观察数量'],['method','方法'],['note','观察备注',null,240]]" /></section>
      <template v-else-if="page==='assistant'"><AgentChat ref="chatPanel" :batch-name="batch?.name" :key="`${user?.id}:${bid}`" :api="api" :batch-id="bid" :is-admin="isAdmin" :can-write="user?.role !== 'viewer'" @open-analysis="openAssistantAnalysis" /></template>
      <KnowledgeDesk v-else-if="page==='knowledge'" :key="`${user?.id}:${bid}`" :api="api" :documents="data.documents" :health="data.health" :role="user?.role" :batch-id="bid" :batch-name="batch?.name" @refresh="load(true)" @assistant="selectPage('assistant')" />
      <template v-else-if="page==='proofs'">
        <el-radio-group class="proof-tabs" v-model="proofView" aria-label="区块链工作区"><el-radio-button value="trace">产品批次溯源</el-radio-button><el-radio-button value="reports">报告文件存证</el-radio-button></el-radio-group>
        <ProductTraceDesk v-if="proofView==='trace'" :key="bid" :batch-id="bid" :role="user?.role" :api="api"/>
        <ReportChainDesk v-else :key="bid" :reports="data.archive?.report||[]" :role="user?.role" :initial-id="proofReportId" :api="api" @reports="selectPage('reports')" />
      </template>
      <template v-else-if="page==='reports'"><section class="panel"><div class="section-heading"><h2>事实报告</h2><div class="button-row"><el-date-picker v-model="reportDate" type="date" value-format="YYYY-MM-DD" placeholder="起始日期" style="width:160px" /><el-select v-model="period" style="width:120px" aria-label="报告周期"><el-option label="日报" value="day" /><el-option label="七日报告" value="week" /></el-select><el-button type="primary" :loading="working" @click="report">生成报告</el-button></div></div><DataTable :rows="data.archive?.report||[]" :columns="[['id','报告编号'],['date','起始日期'],['period','周期'],['sources','数据来源',null,180]]"><template #actions="{row}"><el-button link type="primary" @click="inspection=row">查看</el-button><el-button link type="primary" @click="openReportProof(row.id)">存证与核验</el-button><el-button link @click="exportReport(row,'html')">HTML</el-button><el-button link @click="exportReport(row,'csv')">CSV</el-button><el-button link :disabled="working" @click="explain(row)">解释</el-button></template></DataTable></section><ReportSeal :api="api" :batch-id="bid" :reports="data.archive?.report || []" :can-write="user?.role !== 'viewer'" /><section class="panel"><h2>批次事件档案</h2><DataTable :rows="data.archive?.event||[]" :columns="[['at','记录时间','time',180],['title','事件'],['source','来源','tag'],['detail','详情',null,280]]" /></section></template>
      <template v-else-if="page==='disease'"><DiseaseView :api="api" :batch-id="bid" :is-admin="isAdmin" /></template>
      <AnnotationWorkshop v-else-if="page==='annotation'" :key="`annotation:${bid}`" :api="api" :batch-id="bid" :can-write="user.role!=='viewer'" :is-admin="isAdmin" @open-models="selectPage('vision')" />
      <HardwareCenter v-else-if="page==='hardware'" :key="`hardware:${bid}`" :api="api" :batch-id="bid" :can-write="user.role!=='viewer'" @open-devices="selectPage('devices')" />
      <template v-else-if="page==='stats'"><StatsView :api="api" :batch-id="bid" :requested-analysis="assistantAnalysis" :can-write="user?.role !== 'viewer'" /></template>
      <template v-else-if="page==='devices'"><RegistryView :api="api" :is-admin="isAdmin" /></template>
      <template v-else-if="page==='codes'"><section class="panel"><div class="section-heading"><h2>病害类别映射</h2></div><p class="muted">终端上传的类别代码在这里映射为平台显示名称；调整立即生效，可再次编辑恢复。调整后用一条病害记录核对名称一致。</p><DataTable :rows="data.diseaseCodes||[]" :columns="[['code','类别代码'],['name','显示名称'],['risk_hint','风险提示','tag'],['note','备注']]" :search="false"><template #actions="{row}"><el-button v-if="user.role!=='viewer'" link type="primary" @click="editCode(row)">编辑映射</el-button></template></DataTable></section></template>
      <template v-else-if="page==='users'"><UsersView :api="api" :is-admin="isAdmin" :user="user" /></template>
      <template v-else-if="page==='settings'"><HardwareSettings v-if="isAdmin" :api="api" /><section class="panel"><h2>运行状态</h2><el-descriptions :column="2" border><el-descriptions-item label="数据库">{{data.health?.database}}</el-descriptions-item><el-descriptions-item label="视觉模型">{{data.health?.model_ready?'已就绪':'未就绪'}}</el-descriptions-item><el-descriptions-item label="本地知识检索">{{data.health?.embedding?.ready?'已就绪':'未就绪'}}</el-descriptions-item><el-descriptions-item label="生成模型">{{data.health?.llm_configured?'已配置（效果待验）':'未配置'}}</el-descriptions-item></el-descriptions></section><section v-if="isAdmin" class="panel"><h2>模型服务配置</h2><el-form label-position="top" class="config-form" @submit.prevent="saveConfig"><el-form-item v-for="[k,n] in [['llm_base_url','LLM兼容API地址'],['llm_model','LLM模型名称'],['embedding_base_url','Embedding兼容API地址'],['embedding_model','Embedding模型名称']]" :key="k" :label="n"><el-input v-model="config[k]" /></el-form-item><el-form-item label="LLM密钥（留空保留原值）"><el-input v-model="config.llm_api_key" type="password" show-password autocomplete="new-password" /></el-form-item><el-form-item label="Embedding密钥（留空保留原值）"><el-input v-model="config.embedding_api_key" type="password" show-password autocomplete="new-password" /></el-form-item><el-button type="primary" native-type="submit" :loading="working">保存配置</el-button></el-form></section><el-alert v-else title="当前账号无系统配置权限" type="info" :closable="false" /></template>
    </div></main></div>
    </template>
  </div>
  <el-dialog v-model="dialog.open" :title="dialog.title" width="560px" :close-on-click-modal="false" destroy-on-close><el-form label-position="top" @submit.prevent="submitForm"><el-form-item v-for="f in dialog.fields" :key="f.key" :label="f.name" :required="f.required"><el-select v-if="f.type==='select'" v-model="dialog.values[f.key]" style="width:100%"><el-option v-for="o in f.options" :key="o[0]" :label="o[1]" :value="o[0]" /></el-select><el-input-number v-else-if="f.type==='number'" v-model="dialog.values[f.key]" :min="f.min" :max="f.max" style="width:100%" /><el-input v-else v-model="dialog.values[f.key]" :type="f.type==='textarea'?'textarea':'text'" :rows="10" /></el-form-item><div class="dialog-actions"><el-button :disabled="working" @click="closeDialog">取消</el-button><el-button type="primary" native-type="submit" :loading="working">保存</el-button></div></el-form></el-dialog>
  <el-drawer :model-value="!!inspection" title="记录详情" size="620px" @close="inspection=null">
    <template v-if="inspection?.statistics"><h2>{{inspection.date}} · {{inspection.period==='day'?'日报':'七日报告'}}</h2><DataTable :search="false" :rows="metrics.map(m=>({name:m[1],unit:m[2],...inspection.statistics[m[0]]}))" :columns="[['name','指标'],['unit','单位'],['min','最小值'],['max','最大值'],['avg','平均值'],['count','样本数']]" /><p class="muted space-top">{{inspection.note}}</p></template>
    <template v-else-if="inspection?.answer"><el-tag>{{inspection.mode}}</el-tag><p class="pre-wrap space-top">{{inspection.answer}}</p><el-collapse><el-collapse-item v-for="(c,i) in inspection.citations" :key="i" :title="`[${i+1}] ${c.name}`"><p class="pre-wrap">{{c.text}}</p></el-collapse-item></el-collapse></template>
    <template v-else-if="inspection?.detections"><el-descriptions :column="1" border><el-descriptions-item label="检测时间">{{time(inspection.at)}}</el-descriptions-item><el-descriptions-item label="风险等级">{{label(inspection.risk_level)}}</el-descriptions-item><el-descriptions-item label="复核状态">{{label(inspection.review_status)}}</el-descriptions-item></el-descriptions><DataTable :rows="inspection.detections" :search="false" :columns="[['label','检出类别'],['confidence','置信度'],['bbox','检测框']]" /><p class="muted">{{inspection.note}}</p></template>
    <template v-else-if="inspection?.kind==='alarm'"><el-descriptions :column="1" border><el-descriptions-item label="时间">{{time(inspection.at)}}</el-descriptions-item><el-descriptions-item label="类型">{{inspection.type}}</el-descriptions-item><el-descriptions-item label="依据">{{inspection.reason}}</el-descriptions-item><el-descriptions-item label="状态">{{label(inspection.status)}}</el-descriptions-item></el-descriptions><h3 class="space-top">处理记录</h3><DataTable :rows="inspection.notes||[]" :search="false" :columns="[['at','时间','time',180],['actor','操作人'],['note','处理依据',null,200]]" /></template>
    <pre v-else class="detail-json">{{JSON.stringify(inspection,null,2)}}</pre>
  </el-drawer>
  <el-dialog :model-value="!!picture" title="检测图像" width="80%" @close="closePicture"><el-switch v-model="imageMode" active-text="检测框" inactive-text="原图" @change="showImage(selectedDetection)" /><img :src="picture" alt="检测记录关联图像" class="detection-image" /><p class="muted">{{time(selectedDetection?.at)}} · {{selectedDetection?.model_version}} · {{label(selectedDetection?.risk_level)}}</p></el-dialog>
</el-config-provider>
</template>

