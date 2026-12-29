<script setup>
import {computed,reactive,ref,watch,onMounted,onBeforeUnmount} from 'vue'
import {ElMessage,ElMessageBox} from 'element-plus'
import {diseaseSources,riskSources,label,time} from '../api.mjs'

const props=defineProps({api:{type:Function,required:true},batchId:Number,isAdmin:Boolean})
const codes=ref([]),events=ref({items:[],total:0}),cameras=ref([])
const busy=ref(false),cameraBusy=ref(false),error=ref('')
const query=reactive({disease_code:'',risk_level:'',status:'',source:'',range:null,page:1})
const PAGE_SIZE=100
const detail=ref(null),detailImage=ref(''),detailBusy=ref(false)
const review=reactive({action:'ack',note:'',risk_level:null}),reviewBusy=ref(false)
const upload=reactive({open:false,file:null,form:{message_id:'',disease_code:'',risk_level:'MEDIUM',risk_source:'terminal',source:'demo'}}),uploadBusy=ref(false)
const demo=reactive({open:false,form:{scenario:'mold',disease_code:'',risk_level:'MEDIUM',message_id:''}}),demoBusy=ref(false)
const cameraForm=reactive({open:false,form:{code:'',name:'',org_id:null,room_id:null,interval_s:1}}),cameraSaveBusy=ref(false)
const showArchivedCameras=ref(false)
const secret=ref(null)
const stream=reactive({open:false,code:'',url:'',note:'',state:'connecting',frames:0,frameAt:0,expiresAt:0,retries:0,error:''}),preview=reactive({open:false,code:'',url:''})
const snaps=reactive({}),snapKeys={},objectUrls=[]
const orgs=ref([]),rooms=ref([]),receiver=ref(null)
const roomOptions=computed(()=>rooms.value.filter(r=>!cameraForm.form.org_id||r.org_id===cameraForm.form.org_id))
const visibleCameras=computed(()=>showArchivedCameras.value?cameras.value:cameras.value.filter(c=>!c.archived))
let alive=true,revision=0,clockTimer=null,retryTimer=null,ticks=0
const nowS=ref(Math.floor(Date.now()/1000))
const CAMERA_TICK_MS=1000,CAMERA_POLL_TICKS=2,STREAM_RETRY_MS=2000,STREAM_RETRY_MAX_MS=30000,CAMERA_FRAME_POLL_S=0.3

const riskTag=r=>r==='HIGH'?'danger':r==='MEDIUM'?'warning':r==='LOW'?'success':'info'
const statusTag=s=>['resolved','recovered'].includes(s)?'success':['closed','false_positive'].includes(s)?'info':s==='acknowledged'?'warning':'danger'
const boxColors=['#ff4d5e','#37e2b2','#ffd24d','#4da3ff','#c46bff','#ff9d4d']
function boxStyle(box,index){
  const[x1,y1,x2,y2]=box.bbox||[0,0,0,0]
  const left=Math.min(x1,x2)*100,top=Math.min(y1,y2)*100
  return{left:`${left}%`,top:`${top}%`,width:`${Math.abs(x2-x1)*100}%`,height:`${Math.abs(y2-y1)*100}%`,borderColor:boxColors[index%boxColors.length]}
}
function confOf(item){
  const list=item.boxes||[]
  const max=Math.max(...list.map(b=>b.confidence??0).filter(Number.isFinite))
  return Number.isFinite(max)?`${(max*100).toFixed(1)}%`:'—'
}
function sourceLabel(s){return diseaseSources[s]||label(s)}
function riskSourceLabel(s){return riskSources[s]||label(s)}
function track(url){objectUrls.push(url);return url}
function revoke(url){if(!url)return;const i=objectUrls.indexOf(url);if(i>=0)objectUrls.splice(i,1);URL.revokeObjectURL(url)}

async function loadCodes(){try{codes.value=await props.api('/disease-codes')}catch{}}
async function loadScope(){try{const[o,r]=await Promise.all([props.api('/orgs'),props.api('/rooms')]);if(alive){orgs.value=o;rooms.value=r}}catch{}}
async function loadEvents(){
  const rev=++revision
  busy.value=true;error.value=''
  try{
    const p=new URLSearchParams()
    if(props.batchId)p.set('batch_id',String(props.batchId))
    if(query.disease_code)p.set('disease_code',query.disease_code)
    if(query.risk_level)p.set('risk_level',query.risk_level)
    if(query.status)p.set('status',query.status)
    if(query.source)p.set('source',query.source)
    if(query.range?.[0]){p.set('start',query.range[0]);p.set('end',query.range[1])}
    p.set('limit',String(PAGE_SIZE));p.set('offset',String((query.page-1)*PAGE_SIZE))
    const r=await props.api(`/disease-events?${p}`)
    if(alive&&rev===revision)events.value=r
  }catch(e){if(alive&&e.name!=='AbortError'&&rev===revision)error.value=e.message}
  finally{if(alive&&rev===revision)busy.value=false}
}
function search(){query.page=1;loadEvents()}
function changePage(page){query.page=page;loadEvents()}
watch(()=>props.batchId,()=>{query.page=1;loadEvents();loadCameras()})

async function openDetail(row){
  detail.value=row;detailImage.value='';review.action='ack';review.note='';review.risk_level=null
  detailBusy.value=true
  try{const blob=await props.api(`/disease-events/${row.id}/image`,{blob:true});if(alive&&detail.value?.id===row.id)detailImage.value=track(URL.createObjectURL(blob))}
  catch(e){if(alive&&e.name!=='AbortError')ElMessage.error(e.message)}
  finally{detailBusy.value=false}
}
function closeDetail(){detail.value=null;revoke(detailImage.value);detailImage.value=''}
async function submitReview(){
  if(!detail.value)return
  if(!review.note.trim()){ElMessage.warning('请填写复核依据');return}
  reviewBusy.value=true
  try{
    const body={action:review.action,note:review.note.trim()}
    if(review.risk_level)body.risk_level=review.risk_level
    const updated=await props.api(`/disease-events/${detail.value.id}/review`,{method:'POST',body})
    if(!alive)return
    ElMessage.success('复核已记录')
    detail.value={...detail.value,...updated}
    review.note=''
    await loadEvents()
  }catch(e){ElMessage.error(e.message)}
  finally{reviewBusy.value=false}
}
function openUpload(){
  if(!props.batchId){ElMessage.warning('请先在顶部选择种植批次');return}
  Object.assign(upload,{open:true,file:null,form:{message_id:`upl-${Math.random().toString(36).slice(2,10)}`,disease_code:codes.value[0]?.code||'',risk_level:'MEDIUM',risk_source:'terminal',source:'demo'}})
}
function uploadFile(e){const f=e.target.files?.[0];e.target.value='';if(f)upload.file=f}
async function submitUpload(){
  if(!upload.file){ElMessage.warning('请选择识别图片');return}
  if(!upload.form.disease_code){ElMessage.warning('请选择病害类别');return}
  if(upload.file.size>10*1024*1024){ElMessage.error('图片不能超过10MB');return}
  const f=upload.form
  if(!f.message_id.trim()||f.message_id.trim().length<4||f.message_id.trim().length>80){ElMessage.warning('消息ID须为4~80字符');return}
  const form=new FormData()
  form.append('file',upload.file)
  form.append('message_id',f.message_id.trim())
  form.append('disease_code',f.disease_code)
  form.append('risk_level',f.risk_level)
  form.append('risk_source',f.risk_source)
  form.append('source',f.source)
  uploadBusy.value=true
  try{
    await props.api(`/batches/${props.batchId}/disease-events`,{method:'POST',body:form})
    upload.open=false;ElMessage.success('演示识别结果已上传');await loadEvents()
  }catch(e){ElMessage.error(e.message)}
  finally{uploadBusy.value=false}
}
function openDemo(){
  if(!props.batchId){ElMessage.warning('请先在顶部选择种植批次');return}
  Object.assign(demo,{open:true,form:{scenario:'mold',disease_code:codes.value[0]?.code||'',risk_level:'MEDIUM',message_id:''}})
}
async function submitDemo(){
  const f=demo.form
  if(!f.disease_code){ElMessage.warning('请选择病害类别');return}
  demoBusy.value=true
  try{
    const body={scenario:f.scenario,disease_code:f.disease_code,risk_level:f.risk_level}
    if(f.message_id.trim())body.message_id=f.message_id.trim()
    await props.api(`/batches/${props.batchId}/disease-demo`,{method:'POST',body})
    demo.open=false;ElMessage.success('合成演示事件已生成');await loadEvents()
  }catch(e){ElMessage.error(e.message)}
  finally{demoBusy.value=false}
}
async function loadCameras(silent=false){
  if(!silent)cameraBusy.value=true
  try{const list=await props.api('/cameras?include_archived=true');if(!alive)return;cameras.value=list;await loadSnaps()}catch{}
  finally{if(alive&&!silent)cameraBusy.value=false}
}
async function loadReceiver(){try{const r=await props.api('/cameras/receiver');if(alive)receiver.value=r}catch{}}
// 画面新鲜度以设备上报的 latest.at 为准：推送间隔由摄像头登记信息决定。
function ageSeconds(c){
  const at=c?.camera?.latest?.at
  return Number.isFinite(at)?Math.max(0,Math.round(nowS.value-at)):null
}
function pushState(c){
  if(c?.archived)return 'archived'
  const age=ageSeconds(c)
  if(age===null)return 'idle'
  const tolerance=Math.max(8,(c.camera?.interval_s??1)*3)
  return age<=tolerance?'live':'stale'
}
const liveCameras=computed(()=>visibleCameras.value.filter(c=>pushState(c)==='live').length)
const receiverHint=computed(()=>{
  const r=receiver.value
  if(!r)return'正在确认平台接收端状态…'
  if(!r.listening)return r.enabled?`平台接收端未监听：${r.error||'未知原因'}`:'平台接收端已由配置关闭（camera_receiver_enabled=false）'
  return `平台接收端已在 ${r.port} 端口监听 · 已收 ${r.frames} 帧${r.last_code?` · 最近 ${r.last_code}`:''}；摄像头端推送地址填 ${r.push_url}`
})
const emptyCamerasText=computed(()=>receiver.value?.listening
  ?'暂无摄像头：设备一旦推图，平台会自动建档并可直接预览'
  :'暂无摄像头，可点“登记摄像头”，或由平台接收端在收到推图时自动建档')
const streamAge=computed(()=>ageSeconds(cameras.value.find(c=>c.device_id===stream.code)))
const streamInterval=computed(()=>cameras.value.find(c=>c.device_id===stream.code)?.camera?.interval_s??1)
const streamCountdown=computed(()=>{
  if(!stream.expiresAt)return '—'
  const left=Math.max(0,stream.expiresAt-nowS.value)
  return `${String(Math.floor(left/60)).padStart(2,'0')}:${String(left%60).padStart(2,'0')}`
})
const cameraPollSeconds=CAMERA_POLL_TICKS*CAMERA_TICK_MS/1000
const streamStateText=computed(()=>{
  if(stream.state==='error')return '连接中断'
  if(stream.state==='connecting')return '正在接入'
  const age=streamAge.value
  return age!==null&&age>Math.max(8,streamInterval.value*3)?'画面暂停更新':'实时推送中'
})
async function loadSnaps(){
  for(const c of visibleCameras.value){
    const latest=c.camera?.latest,key=latest?`${c.device_id}:${latest.at}`:''
    if(!latest||snapKeys[c.device_id]===key)continue
    try{
      const blob=await props.api(`/cameras/${c.device_id}/preview`,{blob:true})
      if(!alive)return
      if(snaps[c.device_id])revoke(snaps[c.device_id])
      snaps[c.device_id]=track(URL.createObjectURL(blob));snapKeys[c.device_id]=key
    }catch{}
  }
}
function openCameraForm(){Object.assign(cameraForm,{open:true,form:{code:'',name:'',org_id:orgs.value[0]?.id??null,room_id:null,interval_s:1}})}
function editCamera(c){Object.assign(cameraForm,{open:true,form:{code:c.device_id,name:c.name,org_id:c.org_id,room_id:c.room_id,interval_s:c.camera?.interval_s??1,edit:true}})}
async function saveCamera(){
  const f=cameraForm.form
  if(f.edit){
    if(!f.name.trim()){ElMessage.warning('请填写摄像头名称');return}
    cameraSaveBusy.value=true
    try{
      await props.api(`/cameras/${f.code}`,{method:'PATCH',body:{name:f.name.trim(),org_id:f.org_id,room_id:f.room_id,interval_s:f.interval_s}})
      cameraForm.open=false;ElMessage.success('摄像头已更新');await loadCameras()
    }catch(e){ElMessage.error(e.message)}
    finally{cameraSaveBusy.value=false}
    return
  }
  if(!f.code.trim()){ElMessage.warning('请填写摄像头编号');return}
  cameraSaveBusy.value=true
  try{
    const r=await props.api('/cameras',{method:'POST',body:{code:f.code.trim(),name:f.name.trim(),org_id:f.org_id,room_id:f.room_id,interval_s:f.interval_s}})
    cameraForm.open=false
    secret.value={title:`摄像头 ${r.device_id} 登记成功`,value:r.secret,warning:'摄像头凭据仅登记时完整返回一次，用于终端推送快照，请立即保存。'}
    await loadCameras()
  }catch(e){ElMessage.error(e.message)}
  finally{cameraSaveBusy.value=false}
}
async function toggleCamera(c){
  try{
    await ElMessageBox.confirm(c.archived?'恢复后摄像头将重新出现在列表并可接收快照。':'归档摄像头不会删除历史快照与病害事件，但设备将停止接收推送并退出列表；已绑定批次须先解绑。',c.archived?'恢复摄像头':'归档摄像头',{type:'warning'})
    await props.api(`/cameras/${c.device_id}`,{method:'PATCH',body:{archived:!c.archived}})
    ElMessage.success('操作完成');await loadCameras()
  }catch(e){if(e!=='cancel'&&e?.message)ElMessage.error(e.message)}
}
async function refreshSnap(code){
  try{const blob=await props.api(`/cameras/${code}/preview`,{blob:true});if(!alive)return;if(snaps[code])revoke(snaps[code]);snaps[code]=track(URL.createObjectURL(blob))}
  catch(e){ElMessage.error(e.message)}
}
async function openPreview(code){
  try{const blob=await props.api(`/cameras/${code}/preview`,{blob:true});if(!alive)return;Object.assign(preview,{open:true,code,url:track(URL.createObjectURL(blob))})}
  catch(e){ElMessage.error(e.message)}
}
function closePreview(){preview.open=false;revoke(preview.url);preview.url=''}
async function connectStream(code,manual=false){
  if(manual)stream.retries=0
  try{
    const r=await props.api(`/cameras/${encodeURIComponent(code)}/stream-ticket`)
    if(!alive||!stream.open||stream.code!==code)return
    // 票据每次不同，src 变化即可让 <img> 重新建立 MJPEG 连接。
    Object.assign(stream,{url:r.url,note:r.note,expiresAt:Math.floor(Date.now()/1000)+r.expires_in,state:'connecting',error:''})
    if(manual)ElMessage.success('已重新接入实时画面')
  }catch(e){
    if(!alive||!stream.open||stream.code!==code)return
    Object.assign(stream,{url:'',state:'error',error:e.message||'实时画面连接失败'})
    scheduleStreamRetry()
  }
}
function scheduleStreamRetry(){
  if(retryTimer)return
  // 断线（摄像头掉线、平台重启）后持续退避重连，设备恢复推送即自动接回画面。
  const delay=Math.min(STREAM_RETRY_MAX_MS,STREAM_RETRY_MS*2**Math.min(stream.retries,4))
  stream.retries++
  retryTimer=setTimeout(()=>{
    retryTimer=null
    if(alive&&stream.open)connectStream(stream.code)
  },delay)
}
async function openStream(code){
  Object.assign(stream,{open:true,code,url:'',note:'',state:'connecting',frames:0,frameAt:0,expiresAt:0,retries:0,error:''})
  await connectStream(code)
}
function closeStream(){
  stream.open=false
  Object.assign(stream,{code:'',url:'',note:'',state:'connecting',frames:0,frameAt:0,expiresAt:0,retries:0,error:''})
  if(retryTimer){clearTimeout(retryTimer);retryTimer=null}
}
function onStreamFrame(){
  stream.frames++
  stream.frameAt=Math.floor(Date.now()/1000)
  stream.retries=0
  if(stream.state!=='live')stream.state='live'
}
function onStreamError(){
  if(!stream.open)return
  Object.assign(stream,{url:'',state:'error',error:'画面连接中断，正在自动重连'})
  scheduleStreamRetry()
}
function tickClock(){
  nowS.value=Math.floor(Date.now()/1000)
  if(document.hidden)return
  if(++ticks%CAMERA_POLL_TICKS===0)loadCameras(true)
  if(ticks%10===0)loadReceiver()
}
onMounted(()=>{loadCodes();loadScope();loadEvents();loadCameras();loadReceiver();clockTimer=setInterval(tickClock,CAMERA_TICK_MS)})
onBeforeUnmount(()=>{alive=false;revision++;clearInterval(clockTimer);if(retryTimer)clearTimeout(retryTimer);for(const u of objectUrls)URL.revokeObjectURL(u);objectUrls.length=0})
</script>
<template>
<div class="filter-bar panel">
  <div class="filter-row">
    <el-select v-model="query.disease_code" clearable filterable placeholder="全部病害类别" style="width:170px" @change="search"><el-option v-for="c in codes" :key="c.code" :value="c.code" :label="c.name" /></el-select>
    <el-select v-model="query.risk_level" clearable placeholder="全部风险" style="width:120px" @change="search"><el-option label="高风险" value="HIGH" /><el-option label="中风险" value="MEDIUM" /><el-option label="低风险" value="LOW" /><el-option label="待评估" value="PENDING" /></el-select>
    <el-select v-model="query.status" clearable placeholder="全部状态" style="width:130px" @change="search"><el-option label="待处理" value="open" /><el-option label="已确认" value="acknowledged" /><el-option label="已处置" value="resolved" /><el-option label="已关闭" value="closed" /><el-option label="误报" value="false_positive" /></el-select>
    <el-select v-model="query.source" clearable placeholder="全部来源" style="width:130px" @change="search"><el-option label="演示" value="demo" /><el-option label="终端" value="device" /><el-option label="模型" value="model" /><el-option label="人工" value="manual" /></el-select>
    <el-date-picker v-model="query.range" type="daterange" value-format="YYYY-MM-DD" range-separator="至" start-placeholder="开始日期" end-placeholder="结束日期" style="width:250px" @change="search" />
    <el-button type="primary" :loading="busy" @click="search">查询</el-button>
    <span class="muted">当前批次：{{batchId?`#${batchId}`:'全部批次'}} · 命中 {{events.total}} 条</span>
    <div class="bar-actions">
      <el-button :disabled="!batchId" @click="openUpload">上传演示识别结果</el-button>
      <el-button type="primary" :disabled="!batchId" @click="openDemo">生成合成演示场景</el-button>
    </div>
  </div>
  <el-alert v-if="!batchId" title="未选择批次：列表展示全部批次事件；上传与演示生成需先在顶部选择批次" type="info" :closable="false" class="space-top" />
  <el-alert v-if="error" :title="error" type="error" show-icon :closable="false" class="space-top"><el-button text @click="loadEvents">重试</el-button></el-alert>
</div>
<section class="panel" v-loading="busy">
  <el-table :data="events.items" empty-text="暂无病虫害事件">
    <el-table-column label="检测时间" width="170"><template #default="{row}">{{time(row.detection_time)}}</template></el-table-column>
    <el-table-column label="病害" min-width="120" show-overflow-tooltip><template #default="{row}">{{row.disease_name}}</template></el-table-column>
    <el-table-column label="风险" width="90"><template #default="{row}"><el-tag :type="riskTag(row.risk_level)" effect="plain">{{label(row.risk_level)}}</el-tag></template></el-table-column>
    <el-table-column label="来源" width="130"><template #default="{row}"><el-tag v-if="row.source==='demo'" type="warning" effect="dark">演示数据</el-tag><el-tag v-else effect="plain">{{sourceLabel(row.source)}}</el-tag></template></el-table-column>
    <el-table-column label="设备" width="110" show-overflow-tooltip><template #default="{row}">{{row.device_code||'—'}}</template></el-table-column>
    <el-table-column label="状态" width="100"><template #default="{row}"><el-tag :type="statusTag(row.alarm_status)" effect="plain">{{label(row.alarm_status)}}</el-tag></template></el-table-column>
    <el-table-column label="复核状态" width="100"><template #default="{row}"><el-tag :type="statusTag(row.review_status)" effect="plain">{{label(row.review_status)}}</el-tag></template></el-table-column>
    <el-table-column label="操作" width="100" fixed="right"><template #default="{row}"><el-button link type="primary" @click="openDetail(row)">详情</el-button></template></el-table-column>
  </el-table>
  <el-pagination v-if="events.total>PAGE_SIZE" :current-page="query.page" :page-size="PAGE_SIZE" :total="events.total" layout="prev,pager,next,total" class="pagination" @current-change="changePage" />
</section>
<section class="panel">
  <div class="section-heading"><h2>摄像头 <el-tag effect="plain" size="small">{{visibleCameras.length}}</el-tag><el-tag v-if="liveCameras" type="success" effect="dark" size="small">{{liveCameras}} 路实时推送中</el-tag><span class="muted small">画面每 {{cameraPollSeconds}} 秒自动跟随设备推送更新</span></h2><div class="button-row"><el-checkbox v-if="isAdmin" v-model="showArchivedCameras" size="small">显示已归档</el-checkbox><el-button v-if="isAdmin" type="primary" @click="openCameraForm">登记摄像头</el-button></div></div>
  <p class="muted small receiver-hint">{{receiverHint}}</p>
  <el-empty v-if="!visibleCameras.length" :description="emptyCamerasText" :image-size="70" />
  <div v-else class="camera-grid" v-loading="cameraBusy">
    <article v-for="c in visibleCameras" :key="c.device_id" class="camera-item" :class="{archived:c.archived}">
      <div class="camera-media" :class="`state-${pushState(c)}`" :title="c.archived?'已归档摄像头':'点击打开实时画面'" @click="!c.archived&&openStream(c.device_id)">
        <img v-if="snaps[c.device_id]" :src="snaps[c.device_id]" class="camera-thumb" :alt="`摄像头 ${c.device_id} 实时画面`" />
        <div v-else class="camera-thumb camera-empty">暂无快照<br /><small>等待终端推送</small></div>
        <span v-if="pushState(c)==='live'" class="cam-badge live"><i></i>实时</span>
        <span v-else-if="pushState(c)==='stale'" class="cam-badge stale">{{ageSeconds(c)}}s 未推送</span>
        <span v-if="!c.archived" class="cam-open">打开实时画面 ›</span>
        <el-tag v-if="c.archived" class="camera-flag" type="info" size="small" effect="plain">已归档</el-tag>
        <el-tag v-else-if="c.online&&pushState(c)!=='live'" class="camera-flag" type="success" size="small" effect="plain">在线</el-tag>
      </div>
      <div class="camera-head">
        <strong>{{c.device_id}}</strong>
        <span class="camera-name">{{c.name||'未命名'}}</span>
      </div>
      <p class="muted camera-meta">
        <span>{{c.room_name||c.org_name||'未分配位置'}}</span>
        <span>推送间隔 {{c.camera?.interval_s??'—'}}s</span>
        <span>{{c.camera?.latest?`最新画面 ${time(c.camera.latest.at)}（${ageSeconds(c)}s 前）`:'尚未推送'}}</span>
      </p>
      <el-input v-if="isAdmin && c.camera?.upload_url && !c.archived" :model-value="c.camera.upload_url" readonly size="small" aria-label="照片上传地址" @focus="$event.target.select()" />
      <div class="camera-actions">
        <template v-if="!c.archived">
          <el-button size="small" type="primary" plain @click="openStream(c.device_id)">实时画面</el-button>
          <el-button size="small" @click="openPreview(c.device_id)">快照预览</el-button>
          <el-button size="small" text @click="refreshSnap(c.device_id)">刷新快照</el-button>
        </template>
        <span class="flex-spacer"></span>
        <template v-if="isAdmin">
          <el-button size="small" text @click="editCamera(c)">编辑</el-button>
          <el-button size="small" :type="c.archived?'success':'danger'" plain @click="toggleCamera(c)">{{c.archived?'恢复':'归档'}}</el-button>
        </template>
      </div>
    </article>
  </div>
</section>
<el-dialog :model-value="!!detail" title="病虫害事件详情" width="860px" :close-on-click-modal="false" @close="closeDetail">
  <template v-if="detail">
    <div class="detail-grid" v-loading="detailBusy">
      <div class="image-wrap">
        <div class="image-box">
          <img v-if="detailImage" :src="detailImage" alt="病虫害事件原图" />
          <div v-else class="image-empty">{{detailBusy?'图像加载中…':'图像文件缺失或尚未生成'}}</div>
          <div v-for="(b,i) in detail.boxes||[]" :key="i" class="box-overlay" :style="boxStyle(b,i)">
            <span class="box-label" :style="{background:boxColors[i%boxColors.length]}">{{b.label}} {{b.confidence!=null?`${(b.confidence*100).toFixed(1)}%`:''}}</span>
          </div>
        </div>
        <div class="legend">
          <span v-for="(b,i) in detail.boxes||[]" :key="i" class="legend-item"><i :style="{background:boxColors[i%boxColors.length]}"></i>{{b.label}} · 置信度{{b.confidence!=null?`${(b.confidence*100).toFixed(1)}%`:'—'}}</span>
          <span v-if="!(detail.boxes||[]).length" class="muted">该事件未携带检测框坐标</span>
        </div>
      </div>
      <div class="detail-side">
        <el-descriptions :column="1" border size="small">
          <el-descriptions-item label="病害">{{detail.disease_name}}（{{detail.disease_code}}）</el-descriptions-item>
          <el-descriptions-item label="风险等级">{{label(detail.risk_level)}} · 风险来源 {{riskSourceLabel(detail.risk_source)}}</el-descriptions-item>
          <el-descriptions-item label="来源"><el-tag v-if="detail.source==='demo'" type="warning" effect="dark" size="small">演示数据</el-tag><span v-else>{{sourceLabel(detail.source)}}</span></el-descriptions-item>
          <el-descriptions-item label="检测 / 接收时间">{{time(detail.detection_time)}} / {{time(detail.received_at)}}</el-descriptions-item>
          <el-descriptions-item label="消息ID">{{detail.message_id}}</el-descriptions-item>
          <el-descriptions-item label="关联告警">#{{detail.alarm_id??'—'}} · {{label(detail.alarm_status)}}</el-descriptions-item>
          <el-descriptions-item label="复核状态">{{label(detail.review_status)}} {{detail.reviewer?`· ${detail.reviewer}`:''}}</el-descriptions-item>
          <el-descriptions-item v-if="detail.review_note" label="复核备注">{{detail.review_note}}</el-descriptions-item>
        </el-descriptions>
        <el-form label-position="top" class="review-form" @submit.prevent="submitReview">
          <h3>复核处理</h3>
          <el-form-item label="处理方式" required><el-select v-model="review.action" style="width:100%"><el-option label="确认告警" value="ack" /><el-option label="处置完成" value="resolve" /><el-option label="标记误报" value="false_positive" /><el-option label="关闭告警（需先处置）" value="close" /></el-select></el-form-item>
          <el-form-item label="风险等级（可选，留空保持原等级）"><el-select v-model="review.risk_level" clearable placeholder="保持原等级" style="width:100%"><el-option label="高风险" value="HIGH" /><el-option label="中风险" value="MEDIUM" /><el-option label="低风险" value="LOW" /><el-option label="待评估" value="PENDING" /></el-select></el-form-item>
          <el-form-item label="复核依据" required><el-input v-model="review.note" type="textarea" :rows="3" placeholder="填写人工判断依据，例如现场照片或处置措施" /></el-form-item>
          <div class="dialog-actions"><el-button type="primary" native-type="submit" :loading="reviewBusy">提交复核</el-button></div>
          <p class="muted">识别结果仅为线索；风险等级由提供方标注，需人工复核确认。</p>
        </el-form>
      </div>
    </div>
  </template>
</el-dialog>
<el-dialog v-model="upload.open" title="上传演示识别结果" width="560px" :close-on-click-modal="false" destroy-on-close>
  <el-form label-position="top" @submit.prevent="submitUpload">
    <el-form-item label="识别图片（≤10MB）" required><label class="file-button secondary" :class="{disabled:!upload.file}">选择图片<input type="file" accept="image/png,image/jpeg,image/webp" @change="uploadFile" /></label><span class="muted">{{upload.file?.name||'未选择文件'}}</span></el-form-item>
    <el-form-item label="病害类别" required><el-select v-model="upload.form.disease_code" filterable style="width:100%"><el-option v-for="c in codes" :key="c.code" :value="c.code" :label="`${c.name}（${c.code}）`" /></el-select></el-form-item>
    <el-form-item label="消息ID（4~80字符）" required><el-input v-model="upload.form.message_id" /></el-form-item>
    <el-form-item label="风险等级"><el-select v-model="upload.form.risk_level" style="width:100%"><el-option label="高风险" value="HIGH" /><el-option label="中风险" value="MEDIUM" /><el-option label="低风险" value="LOW" /><el-option label="待评估" value="PENDING" /></el-select></el-form-item>
    <el-form-item label="风险来源"><el-select v-model="upload.form.risk_source" style="width:100%"><el-option label="终端" value="terminal" /><el-option label="模型" value="model" /><el-option label="人工复核" value="manual" /></el-select></el-form-item>
    <el-form-item label="结果来源"><el-select v-model="upload.form.source" style="width:100%"><el-option label="演示（默认）" value="demo" /><el-option label="终端" value="device" /><el-option label="模型" value="model" /><el-option label="人工" value="manual" /></el-select></el-form-item>
    <div class="dialog-actions"><el-button @click="upload.open=false">取消</el-button><el-button type="primary" native-type="submit" :loading="uploadBusy">上传</el-button></div>
  </el-form>
</el-dialog>
<el-dialog v-model="demo.open" title="生成合成演示场景" width="560px" :close-on-click-modal="false" destroy-on-close>
  <el-alert title="系统将生成一张合成的金针菇演示图像与识别事件，仅用于闭环演练，不代表模型识别效果" type="info" :closable="false" />
  <el-form label-position="top" class="space-top" @submit.prevent="submitDemo">
    <el-form-item label="演示场景" required><el-select v-model="demo.form.scenario" style="width:100%"><el-option label="霉菌（绿色霉变）" value="mold" /><el-option label="斑点病" value="spot" /><el-option label="虫害" value="pest" /><el-option label="混合场景" value="mixed" /></el-select></el-form-item>
    <el-form-item label="病害类别" required><el-select v-model="demo.form.disease_code" filterable style="width:100%"><el-option v-for="c in codes" :key="c.code" :value="c.code" :label="`${c.name}（${c.code}）`" /></el-select></el-form-item>
    <el-form-item label="风险等级"><el-select v-model="demo.form.risk_level" style="width:100%"><el-option label="高风险" value="HIGH" /><el-option label="中风险" value="MEDIUM" /><el-option label="低风险" value="LOW" /><el-option label="待评估" value="PENDING" /></el-select></el-form-item>
    <el-form-item label="消息ID（留空自动生成）"><el-input v-model="demo.form.message_id" placeholder="demo-自动生成" /></el-form-item>
    <div class="dialog-actions"><el-button @click="demo.open=false">取消</el-button><el-button type="primary" native-type="submit" :loading="demoBusy">生成演示事件</el-button></div>
  </el-form>
</el-dialog>
<el-dialog v-model="cameraForm.open" :title="cameraForm.form.edit?`编辑摄像头 ${cameraForm.form.code}`:'登记摄像头'" width="560px" :close-on-click-modal="false" destroy-on-close>
  <el-form label-position="top" @submit.prevent="saveCamera">
    <el-form-item v-if="!cameraForm.form.edit" label="编号" required><el-input v-model="cameraForm.form.code" placeholder="字母、数字、下划线或中划线" /></el-form-item>
    <el-form-item label="名称" :required="!!cameraForm.form.edit"><el-input v-model="cameraForm.form.name" /></el-form-item>
    <el-form-item label="所属组织"><el-select v-model="cameraForm.form.org_id" clearable style="width:100%"><el-option v-for="o in orgs.filter(o=>!o.archived)" :key="o.id" :value="o.id" :label="`${o.code} · ${o.name}`" /></el-select></el-form-item>
    <el-form-item label="所属菌房"><el-select v-model="cameraForm.form.room_id" clearable style="width:100%"><el-option v-for="r in roomOptions.filter(r=>!r.archived)" :key="r.id" :value="r.id" :label="`${r.code} · ${r.name}`" /></el-select></el-form-item>
    <el-form-item label="推送间隔（秒，1~60）"><el-input-number v-model="cameraForm.form.interval_s" :min="1" :max="60" style="width:100%" /></el-form-item>
    <div class="dialog-actions"><el-button @click="cameraForm.open=false">取消</el-button><el-button type="primary" native-type="submit" :loading="cameraSaveBusy">{{cameraForm.form.edit?'保存':'登记'}}</el-button></div>
  </el-form>
</el-dialog>
<el-dialog :model-value="!!secret" :title="secret?.title" width="520px" @close="secret=null">
  <el-alert :title="secret?.warning" type="warning" show-icon :closable="false" />
  <p class="secret-value">{{secret?.value}}</p>
  <p class="muted">关闭后不再显示，也不提供查询。</p>
  <div class="dialog-actions"><el-button type="primary" @click="secret=null">我已保存</el-button></div>
</el-dialog>
<el-dialog :model-value="preview.open" :title="`摄像头 ${preview.code} 快照`" width="720px" @close="closePreview"><img v-if="preview.url" :src="preview.url" class="preview-large" alt="摄像头快照" /><el-empty v-else description="快照加载失败" /></el-dialog>
<el-dialog :model-value="stream.open" :title="`摄像头 ${stream.code} 实时画面`" width="1040px" top="5vh" @close="closeStream">
  <div class="stream-bar">
    <span class="stream-state" :class="stream.state"><i></i>{{streamStateText}}</span>
    <span>已接收 <strong>{{stream.frames}}</strong> 帧</span>
    <span>最新帧 {{stream.frameAt?time(stream.frameAt):'—'}}</span>
    <span>设备推送 {{streamAge==null?'尚未推送':`${streamAge}s 前`}} · 间隔 {{streamInterval}}s</span>
    <span class="bar-gap"></span>
    <span class="muted">票据剩余 {{streamCountdown}}</span>
    <el-button size="small" text :disabled="!stream.open" @click="connectStream(stream.code,true)">重新连接</el-button>
  </div>
  <div class="stream-stage">
    <img v-if="stream.url" :src="stream.url" class="preview-large stream" :alt="`摄像头 ${stream.code} 实时画面`" @load="onStreamFrame" @error="onStreamError" />
    <div v-if="stream.url&&!stream.frames" class="stream-hint">正在接收第一帧…</div>
    <div v-if="!stream.url" class="stream-empty">
      {{stream.state==='error'?'实时画面已中断，正在自动重连…':'正在接入实时画面…'}}
      <small>{{stream.error||`等待 ${stream.code} 推送画面；设备推送间隔 ${streamInterval}s，平台每 ${CAMERA_FRAME_POLL_S} 秒检测新帧`}}</small>
    </div>
  </div>
  <p class="muted space-top">设备推一张、平台送一帧，画面按设备推送节奏刷新；若“设备推送”秒数持续增长，说明 {{stream.code}} 未推送新图。{{stream.note}}</p>
</el-dialog>
</template>
<style scoped>
.filter-bar{padding:16px 20px}
.bar-actions{margin-left:auto;display:flex;gap:10px}
.camera-item{background:#f8faf9;border:1px solid #e4eae7;border-radius:10px;padding:12px;display:flex;flex-direction:column;gap:9px}
.receiver-hint{margin:0 0 10px;line-height:1.8}
.camera-item.archived{opacity:.62}
.camera-media{position:relative;cursor:pointer}
.camera-media.state-archived{cursor:default}
.camera-media .camera-thumb{height:196px}
.camera-media::after{content:'';position:absolute;inset:0;border:1px solid rgba(37,99,76,.16);border-radius:8px;pointer-events:none}
.camera-media:hover::after{border-color:#2f855a}
.cam-badge{position:absolute;top:8px;left:8px;display:inline-flex;align-items:center;gap:5px;padding:2px 9px;border-radius:11px;font-size:11px;line-height:18px;color:#fff;background:rgba(15,23,20,.62)}
.cam-badge.live{background:rgba(192,57,53,.9)}
.cam-badge.live i{width:7px;height:7px;border-radius:50%;background:#fff;animation:camPulse 1.2s ease-in-out infinite}
.cam-badge.stale{color:#ffd24d}
.cam-open{position:absolute;right:8px;bottom:8px;padding:3px 10px;border-radius:12px;font-size:11px;color:#fff;background:rgba(15,23,20,.66)}
.camera-media:hover .cam-open{background:#2f855a}
@keyframes camPulse{0%,100%{opacity:1;transform:scale(1)}50%{opacity:.35;transform:scale(.72)}}
.stream-bar{display:flex;align-items:center;flex-wrap:wrap;gap:6px 14px;padding:8px 12px;margin-bottom:10px;background:#f4f7f5;border:1px solid #e4eae7;border-radius:8px;font-size:12px;color:#5a6b63}
.stream-bar strong{color:#253430;font-variant-numeric:tabular-nums}
.stream-bar .bar-gap{flex:1}
.stream-state{display:inline-flex;align-items:center;gap:6px;font-weight:600;color:#253430}
.stream-state i{width:8px;height:8px;border-radius:50%;background:#9aa79f}
.stream-state.live i{background:#e2483d;box-shadow:0 0 0 3px rgba(226,72,61,.18);animation:camPulse 1.2s ease-in-out infinite}
.stream-state.connecting i{background:#e6a23c}
.stream-state.error,.stream-state.error i{color:#c45656}
.stream-state.error i{background:#c45656;animation:none}
.stream-stage{position:relative;background:#0d1524;border-radius:8px;min-height:320px;display:flex;align-items:center;justify-content:center;overflow:hidden}
.stream-hint{position:absolute;top:12px;left:12px;padding:3px 10px;border-radius:12px;font-size:12px;color:#fff;background:rgba(15,23,20,.7)}
.stream-empty{display:flex;flex-direction:column;align-items:center;gap:8px;color:#9fb0a8;font-size:14px;text-align:center;line-height:1.9;padding:24px}
.stream-empty small{font-size:12px;color:#7d8c85}
.camera-flag{position:absolute;top:8px;right:8px}
.camera-head{display:flex;align-items:baseline;gap:8px;min-width:0}
.camera-head strong{font-size:15px;color:#253430}
.camera-name{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:#8a9791;font-size:12px}
.camera-meta{display:flex;flex-wrap:wrap;gap:4px 10px;margin:0}
.camera-actions{display:flex;align-items:center;flex-wrap:wrap;gap:6px;margin-top:auto}
.camera-actions .flex-spacer{flex:1}
.camera-empty{display:flex;flex-direction:column;align-items:center;justify-content:center;color:#9fb0a8;font-size:13px;text-align:center}
.preview-large{display:block;width:100%;max-height:70vh;object-fit:contain;border-radius:8px;background:#0d1524}
.stream{width:100%;max-height:74vh;background:#000}
.detail-grid{display:grid;grid-template-columns:minmax(0,1.2fr) minmax(260px,1fr);gap:18px}
.image-wrap{min-width:0}
.image-box{position:relative;background:#0d1524;border-radius:8px;overflow:hidden;min-height:220px}
.image-box img{display:block;width:100%;height:auto}
.image-empty{display:flex;align-items:center;justify-content:center;height:260px;color:#9fb0a8;font-size:13px}
.box-overlay{position:absolute;border:2px solid;pointer-events:none}
.box-label{position:absolute;top:-20px;left:-2px;color:#fff;font-size:11px;line-height:18px;padding:0 6px;border-radius:3px;white-space:nowrap}
.legend{display:flex;flex-wrap:wrap;gap:8px;margin-top:10px;font-size:12px}
.legend-item{display:inline-flex;align-items:center;gap:5px;background:#f5f8f6;border:1px solid #e4eae7;border-radius:5px;padding:3px 8px}
.legend-item i{width:10px;height:10px;border-radius:2px;display:inline-block}
.detail-side{min-width:0}
.review-form{margin-top:16px;border-top:1px solid #edf1ef;padding-top:12px}
@media(max-width:1000px){.detail-grid{grid-template-columns:1fr}.bar-actions{margin-left:0;width:100%}}
</style>
