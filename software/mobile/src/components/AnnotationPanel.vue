<script setup>
import { computed, getCurrentInstance, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { request, chooseFile, upload, authenticatedImage, releaseAuthenticatedImage, downloadFile } from '../services/api.js'
import { statusLabel, timeLabel } from '../utils/format.mjs'
import AppIcon from './AppIcon.vue'
import SectionTabs from './SectionTabs.vue'

const props = defineProps({ batchId: [Number, String], isAdmin: Boolean, userRole: String })
const emit = defineEmits(['unauthorized', 'refresh'])
const classes = ref([]), datasets = ref([]), selectedDatasetId = ref(null), detail = ref(null), selectedImageId = ref(null)
const section = ref('images'), loading = ref(false), busy = ref(false), error = ref(''), notice = ref('')
const validation = ref(null), exportInfo = ref(null), createOpen = ref(false), createForm = reactive({ name: '', note: '' }), importIds = ref('')
const imageUrl = ref(''), boxes = ref([]), tempBox = ref(null), startPoint = ref(null), selectedBox = ref(-1), canvasReady = ref(false), savedSnapshot = ref('')
const draggingBox = ref(false), dragOffset = ref(null), undoStack = ref([]), drawMode = ref(true)
const resizingBox = ref(false), resizeHandle = ref(''), resizingIndex = ref(-1), resizeStart = ref(null), resizeOriginal = ref(null)
const form = reactive({ split: 'train', review_status: 'draft', note: '', class_id: 0 })
const environment = ref(null), jobs = ref([]), trainingForm = reactive({ epochs: 100, batch_size: 4, imgsz: 640, device: 'auto' })
const instance = getCurrentInstance()
let canvasNode = null, canvasContext = null, canvasRect = null, canvasScale = 1, alive = true
const currentDatasets = computed(() => datasets.value.filter(row => !props.batchId || String(row.batch_id) === String(props.batchId)))
const images = computed(() => detail.value?.images || [])
const currentImage = computed(() => images.value.find(row => row.id === selectedImageId.value))
const canWrite = computed(() => props.userRole !== 'viewer')
const runtimeReady = computed(() => Boolean(environment.value?.ultralytics_installed && environment.value?.base_model_exists))
const classCounts = computed(() => Object.fromEntries(classes.value.map(item => [item.id, boxes.value.filter(box => box.class_id === item.id).length])))
const canvasStatus = computed(() => `${drawMode.value?'连续框选':'选择拖动'} · 当前类别 ${className(Number(form.class_id))} · 共 ${boxes.value.length} 框`)
const dirty = computed(() => canvasReady.value && savedSnapshot.value !== snapshot())
function snapshot() { return JSON.stringify({ boxes: boxes.value, split: form.split, review_status: form.review_status, note: form.note }) }
function className(id) { return classes.value.find(row => row.id === id)?.name || `类别${id}` }
function boxColor(id) { return ['#20a65a','#e39a2d','#3f8cff','#a45ce0','#e45b5b'][id % 5] }
function remember() { undoStack.value.push(boxes.value.map(box => ({...box}))); if (undoStack.value.length > 30) undoStack.value.shift() }
function setClass(id) { form.class_id = Number(id); if (selectedBox.value >= 0) changeBoxClass(selectedBox.value, form.class_id) }
function setDrawMode() { drawMode.value = true; selectedBox.value = -1; draw() }
function setSelectMode() { drawMode.value = false; draw() }
function selectBox(index) { selectedBox.value = index; form.class_id = boxes.value[index].class_id; drawMode.value = false; draw() }
function modeLabel(mode) { return mode === 'real' ? '真实训练' : '数据流程检查' }
function fail(e) { if (!alive) return; if (e?.status === 401) emit('unauthorized'); else error.value = e?.message || '操作失败' }
async function loadDatasets(keep = null) {
  loading.value = true; error.value = ''
  try {
    const list = await request('/api/annotation/datasets')
    if (!alive) return
    datasets.value = list
    if (!currentDatasets.value.some(row => row.id === selectedDatasetId.value)) selectedDatasetId.value = currentDatasets.value[0]?.id ?? null
    if (selectedDatasetId.value) await loadDataset(selectedDatasetId.value, keep)
    else { detail.value = null; clearImage() }
  } catch (e) { fail(e) } finally { if (alive) loading.value = false }
}
async function loadDataset(id, keepImage = null) {
  loading.value = true
  try {
    const result = await request(`/api/annotation/datasets/${id}`)
    if (!alive) return
    detail.value = result
    selectedImageId.value = result.images.some(row => row.id === keepImage) ? keepImage : result.images[0]?.id ?? null
    validation.value = null; exportInfo.value = null
    if (selectedImageId.value) await loadImage(selectedImageId.value)
    else clearImage()
  } catch (e) { fail(e) } finally { if (alive) loading.value = false }
}
async function loadImage(id) {
  clearImage()
  try {
    imageUrl.value = await authenticatedImage(`/api/annotation/annotation-images/${id}/file`)
    if (!alive) { releaseAuthenticatedImage(imageUrl.value); return }
    await nextTick()
    const row = images.value.find(item => item.id === id)
    boxes.value = (row?.boxes || []).map(box => ({ ...box }))
    Object.assign(form, { split: row?.split || 'train', review_status: row?.review_status || 'draft', note: row?.note || '', class_id: 0 })
    selectedBox.value = -1; savedSnapshot.value = snapshot(); undoStack.value = []; drawMode.value = true
    resizingBox.value = false; resizingIndex.value = -1; resizeStart.value = null; resizeOriginal.value = null; initCanvas()
  } catch (e) { fail(e) }
}
function clearImage() {
  releaseAuthenticatedImage(imageUrl.value); imageUrl.value = ''
  canvasReady.value = false; canvasNode = null; canvasContext = null; canvasRect = null
  boxes.value = []; tempBox.value = null; startPoint.value = null; selectedBox.value = -1; savedSnapshot.value = ''
  draggingBox.value = false; dragOffset.value = null; undoStack.value = []; drawMode.value = true
  resizingBox.value = false; resizeHandle.value = ''; resizingIndex.value = -1; resizeStart.value = null; resizeOriginal.value = null
}
function setupCanvas(entry) {
  if (!entry?.node || !entry.width || !entry.height) { canvasReady.value = true; return }
  canvasNode = entry.node
  canvasContext = canvasNode.getContext('2d')
  canvasScale = Math.min(2, uni.getSystemInfoSync().pixelRatio || 1)
  canvasNode.width = Math.round(entry.width * canvasScale)
  canvasNode.height = Math.round(entry.height * canvasScale)
  canvasContext.setTransform(canvasScale, 0, 0, canvasScale, 0, 0)
  canvasRect = { left: entry.left, top: entry.top, width: entry.width, height: entry.height }
  canvasReady.value = true; draw()
}
function initCanvas() {
  // #ifdef H5
  const element = document.querySelector('#annotationCanvas canvas')
  if (element) {
    const rect = element.getBoundingClientRect()
    setupCanvas({ node: element, width: rect.width, height: rect.height, left: rect.left, top: rect.top })
    return
  }
  // #endif
  const query = uni.createSelectorQuery().in(instance.proxy)
  query.select('#annotationCanvas').fields({ node: true, size: true }, outer => {
    if (outer?.[0]?.node?.getContext) { setupCanvas(outer[0]); return }
    const inner = uni.createSelectorQuery().in(instance.proxy)
    inner.select('#annotationCanvas canvas').fields({ node: true, size: true }, result => setupCanvas(result?.[0]))
    inner.exec()
  })
  query.exec()
}
function draw() {
  if (!canvasContext || !canvasRect) return
  const ctx = canvasContext, width = canvasRect.width, height = canvasRect.height
  ctx.clearRect(0, 0, width, height)
  const list = tempBox.value ? [...boxes.value, tempBox.value] : boxes.value
  list.forEach((box, index) => {
    const x = (box.x - box.width / 2) * width, y = (box.y - box.height / 2) * height, w = box.width * width, h = box.height * height
    const color = boxColor(box.class_id)
    ctx.strokeStyle = color; ctx.lineWidth = 2; ctx.setLineDash(index === selectedBox.value ? [6,4] : []); ctx.strokeRect(x,y,w,h); ctx.setLineDash([])
    if (index === selectedBox.value) {
      ctx.fillStyle = '#fff'; ctx.strokeStyle = color; ctx.lineWidth = 1.5
      for (const [hx,hy] of [[x,y],[x+w/2,y],[x+w,y],[x,y+h/2],[x+w,y+h/2],[x,y+h],[x+w/2,y+h],[x+w,y+h]]) { ctx.fillRect(hx-5,hy-5,10,10); ctx.strokeRect(hx-5,hy-5,10,10) }
    }
    ctx.font = 'bold 11px sans-serif'; const label = `${box.class_id} ${className(box.class_id)}`, tw = ctx.measureText(label).width + 8
    ctx.fillStyle = color; ctx.fillRect(x, Math.max(0,y-18), tw, 18); ctx.fillStyle = '#fff'; ctx.fillText(label,x+4,Math.max(13,y-5))
  })
}
function touchPoint(event) {
  const touch = event.touches?.[0] || event.changedTouches?.[0]
  const rect = canvasNode?.getBoundingClientRect ? canvasNode.getBoundingClientRect() : canvasRect
  if (!touch || !rect) return null
  return { x: Math.max(0, Math.min(1, (touch.clientX - rect.left) / rect.width)), y: Math.max(0, Math.min(1, (touch.clientY - rect.top) / rect.height)) }
}
function hitBox(point) {
  const hits = boxes.value.map((box,index)=>({box,index})).filter(({box})=>Math.abs(point.x-box.x)<=box.width/2&&Math.abs(point.y-box.y)<=box.height/2)
  if (!hits.length) return -1
  return hits.sort((a,b)=>a.box.width*a.box.height-b.box.width*b.box.height)[0].index
}
function resizeTargetAt(point) {
  const rect = canvasNode?.getBoundingClientRect ? canvasNode.getBoundingClientRect() : canvasRect
  if (!rect?.width || !rect?.height || !boxes.value.length) return null
  const x = point.x*rect.width, y = point.y*rect.height, threshold = 14, candidates = []
  boxes.value.forEach((box,index) => {
    const left=(box.x-box.width/2)*rect.width, right=(box.x+box.width/2)*rect.width
    const top=(box.y-box.height/2)*rect.height, bottom=(box.y+box.height/2)*rect.height
    const nearL=Math.abs(x-left)<=threshold, nearR=Math.abs(x-right)<=threshold
    const nearT=Math.abs(y-top)<=threshold, nearB=Math.abs(y-bottom)<=threshold
    const withinX=x>=left-threshold&&x<=right+threshold, withinY=y>=top-threshold&&y<=bottom+threshold
    let handle=''
    if(nearL&&nearT)handle='nw'
    else if(nearR&&nearT)handle='ne'
    else if(nearL&&nearB)handle='sw'
    else if(nearR&&nearB)handle='se'
    else if(nearL&&withinY)handle='w'
    else if(nearR&&withinY)handle='e'
    else if(nearT&&withinX)handle='n'
    else if(nearB&&withinX)handle='s'
    if(handle)candidates.push({index,handle,area:box.width*box.height,selected:index===selectedBox.value})
  })
  if(!candidates.length)return null
  return candidates.sort((a,b)=>(Number(b.selected)-Number(a.selected))||(a.area-b.area))[0]
}
function applyResize(point) {
  const box=boxes.value[resizingIndex.value], start=resizeStart.value, original=resizeOriginal.value, handle=resizeHandle.value
  if(!box||!start||!original)return
  const minWidth=.01,minHeight=.01,dx=point.x-start.x,dy=point.y-start.y
  let left=original.x-original.width/2,right=original.x+original.width/2
  let top=original.y-original.height/2,bottom=original.y+original.height/2
  if(handle.includes('w'))left=Math.max(0,Math.min(left+dx,right-minWidth))
  if(handle.includes('e'))right=Math.min(1,Math.max(right+dx,left+minWidth))
  if(handle.includes('n'))top=Math.max(0,Math.min(top+dy,bottom-minHeight))
  if(handle.includes('s'))bottom=Math.min(1,Math.max(bottom+dy,top+minHeight))
  box.x=(left+right)/2;box.y=(top+bottom)/2;box.width=right-left;box.height=bottom-top
  form.review_status='draft';draw()
}
function touchStart(event) {
  if (!canWrite.value || !canvasReady.value) return
  const point = touchPoint(event); if (!point) return
  const target = resizeTargetAt(point)
  if (target) {
    selectedBox.value=target.index; form.class_id=boxes.value[target.index].class_id; remember()
    resizingBox.value=true; resizingIndex.value=target.index; resizeHandle.value=target.handle; resizeStart.value=point; resizeOriginal.value={...boxes.value[target.index]}
    draw(); return
  }
  if (!drawMode.value) {
    const hit = hitBox(point)
    if (hit >= 0) {
      selectBox(hit); remember(); draggingBox.value = true; startPoint.value = point
      dragOffset.value = { x: point.x - boxes.value[hit].x, y: point.y - boxes.value[hit].y }
      draw(); return
    }
    selectedBox.value = -1; draw(); return
  }
  selectedBox.value = -1; remember(); startPoint.value = point
  tempBox.value = { class_id: Number(form.class_id||0), x: point.x, y: point.y, width: 0, height: 0 }
}
function touchMove(event) {
  const point = touchPoint(event); if (!point) return
  if (resizingBox.value) { applyResize(point); return }
  if (!startPoint.value) return
  if (draggingBox.value && selectedBox.value >= 0) {
    const box = boxes.value[selectedBox.value]
    box.x = Math.max(box.width/2, Math.min(1-box.width/2, point.x-dragOffset.value.x))
    box.y = Math.max(box.height/2, Math.min(1-box.height/2, point.y-dragOffset.value.y))
    form.review_status = 'draft'; draw(); return
  }
  const start = startPoint.value
  tempBox.value = { ...tempBox.value, x:(start.x+point.x)/2, y:(start.y+point.y)/2, width:Math.abs(point.x-start.x), height:Math.abs(point.y-start.y) }
  draw()
}
function touchEnd() {
  if (resizingBox.value) { resizingBox.value=false; resizingIndex.value=-1; resizeHandle.value=''; resizeStart.value=null; resizeOriginal.value=null; draw(); return }
  if (draggingBox.value) { draggingBox.value = false; startPoint.value = null; dragOffset.value = null; draw(); return }
  if (!startPoint.value) return
  const box = tempBox.value; startPoint.value = null; tempBox.value = null
  if (box && box.width >= .002 && box.height >= .002) { boxes.value.push(box); selectedBox.value = -1; form.review_status='draft' }
  else undoStack.value.pop()
  draw()
}
function removeBox(index=selectedBox.value) { if (index < 0 || index >= boxes.value.length) return; remember(); boxes.value.splice(index,1); selectedBox.value=-1; resizingBox.value=false; form.review_status='draft'; draw() }
function changeBoxClass(target,value) { const index=typeof target==='number'?target:boxes.value.indexOf(target); if (index < 0 || index >= boxes.value.length) return; remember(); boxes.value[index].class_id=Number(value); form.class_id=Number(value); form.review_status='draft'; draw() }
function applyClass() { if (selectedBox.value >= 0) changeBoxClass(selectedBox.value, form.class_id) }
function undoBox() { const previous=undoStack.value.pop(); if(!previous)return; boxes.value=previous; selectedBox.value=-1; resizingBox.value=false; form.review_status='draft'; draw() }
async function clearBoxes() {
  if (!boxes.value.length) return
  const ok = await new Promise(resolve => uni.showModal({ title:'清空标注', content:'确定清空当前图片的全部标注框？此操作可撤销。', success:r=>resolve(Boolean(r.confirm)), fail:()=>resolve(false) }))
  if (!ok) return
  remember(); boxes.value=[]; selectedBox.value=-1; form.review_status='draft'; draw()
}
async function selectImage(id) {
  if (id === selectedImageId.value) return
  if (dirty.value && !await confirmDiscard('切换图片')) return
  selectedImageId.value = id; await loadImage(id)
}
function confirmDiscard(text) { return new Promise(resolve => uni.showModal({ title:'未保存标注', content:`${text}会丢弃当前未保存修改。`, success:r=>resolve(Boolean(r.confirm)), fail:()=>resolve(false) })) }
async function save() {
  if (!currentImage.value || busy.value) return
  if (form.review_status === 'reviewed' && !boxes.value.length) { error.value='复核通过至少需要一个标注框'; return }
  busy.value = true; error.value=''
  try {
    await request(`/api/annotation/annotation-images/${currentImage.value.id}`, { method:'PUT', data:{ boxes:boxes.value, split:form.split, review_status:form.review_status, note:form.note, expected_revision:currentImage.value.revision } })
    notice.value='标注与复核状态已保存'; await loadDataset(selectedDatasetId.value, currentImage.value.id); emit('refresh')
  } catch (e) { fail(e) } finally { busy.value=false }
}
async function createDataset() {
  if (!props.batchId || !createForm.name.trim()) { error.value='请选择批次并填写名称'; return }
  busy.value=true
  try { await request('/api/annotation/datasets',{method:'POST',data:{batch_id:Number(props.batchId),name:createForm.name.trim(),note:createForm.note.trim()}}); createOpen.value=false; createForm.name=''; createForm.note=''; await loadDatasets() }
  catch(e){fail(e)}finally{busy.value=false}
}
async function chooseDataset(id) {
  if (id === selectedDatasetId.value) return
  if (dirty.value && !await confirmDiscard('切换数据集')) return
  selectedDatasetId.value = id; await loadDataset(id)
}
async function uploadImage() {
  if (!selectedDatasetId.value || !canWrite.value) return
  busy.value=true
  try { const file=await chooseFile({kind:'image',extensions:['jpg','jpeg','png','webp'],maxSize:10*1024*1024}); if(!file)return; await upload(`/api/annotation/datasets/${selectedDatasetId.value}/images`, file, {}, 'files'); await loadDataset(selectedDatasetId.value) }
  catch(e){fail(e)}finally{busy.value=false}
}
async function generateDemo() {
  if (!selectedDatasetId.value || !canWrite.value) return
  busy.value=true
  try { await request(`/api/annotation/datasets/${selectedDatasetId.value}/demo-images`,{method:'POST',data:{count:3}}); await loadDataset(selectedDatasetId.value) }
  catch(e){fail(e)}finally{busy.value=false}
}
async function importExisting() {
  const ids=importIds.value.split(/[,，\s]+/).map(Number).filter(id=>Number.isInteger(id)&&id>0)
  if(!ids.length){error.value='请填写当前批次的识别或病害记录编号';return}
  busy.value=true
  try{await request(`/api/annotation/datasets/${selectedDatasetId.value}/import-existing`,{method:'POST',data:{record_ids:ids}});importIds.value='';await loadDataset(selectedDatasetId.value)}catch(e){fail(e)}finally{busy.value=false}
}
async function validate() {
  if (dirty.value) { error.value='请先保存当前标注'; return }
  busy.value=true
  try{validation.value=await request(`/api/annotation/datasets/${selectedDatasetId.value}/validate`,{method:'POST'})}catch(e){fail(e)}finally{busy.value=false}
}
async function exportDataset() {
  if (dirty.value) { error.value='请先保存当前标注'; return }
  busy.value=true
  try{const result=await request(`/api/annotation/datasets/${selectedDatasetId.value}/export`,{method:'POST'});await loadDataset(selectedDatasetId.value,selectedImageId.value);exportInfo.value=result;notice.value='YOLO数据集快照已导出'}catch(e){fail(e)}finally{busy.value=false}
}
async function download() {
  try{await downloadFile(`/api/annotation/datasets/${selectedDatasetId.value}/exports/${exportInfo.value.version}/download`,`annotation-${selectedDatasetId.value}-v${exportInfo.value.version}.zip`,'application/zip')}catch(e){fail(e)}
}
async function loadTraining() {
  try{const[env,list]=await Promise.all([request('/api/training/environment'),request('/api/training/jobs')]);if(!alive)return;environment.value=env;jobs.value=list}catch(e){fail(e)}
}
async function startTraining(mode) {
  if (!props.isAdmin || !exportInfo.value || dirty.value || busy.value) return
  if (mode==='real') {
    if (!runtimeReady.value) { error.value='真实训练依赖或预训练权重未就绪'; return }
    const ok=await new Promise(resolve=>uni.showModal({title:'确认真实训练',content:`数据集 #${selectedDatasetId.value} · ${trainingForm.epochs}轮 · batch ${trainingForm.batch_size} · ${trainingForm.imgsz}px · ${trainingForm.device}\n将调用本机Ultralytics真实训练，产物只登记不自动激活。`,success:r=>resolve(Boolean(r.confirm)),fail:()=>resolve(false)}))
    if(!ok)return
  }
  busy.value=true
  try{await request('/api/training/jobs',{method:'POST',data:{dataset_id:selectedDatasetId.value,mode,...trainingForm}});notice.value=mode==='real'?'真实训练已提交':'数据流程检查已提交';await loadTraining()}catch(e){fail(e)}finally{busy.value=false}
}
async function cancelJob(row) {
  if(!props.isAdmin||!['pending','running'].includes(row.status))return
  busy.value=true
  try{await request(`/api/training/jobs/${row.id}/cancel`,{method:'POST'});await loadTraining()}catch(e){fail(e)}finally{busy.value=false}
}
watch(section, value => { if (value==='training') loadTraining() })
watch(() => props.batchId, () => { selectedDatasetId.value=null; loadDatasets() })
onMounted(async()=>{try{classes.value=(await request('/api/annotation/classes')).classes}catch(e){fail(e)};await loadDatasets();await loadTraining()})
onBeforeUnmount(()=>{alive=false;clearImage()})
</script>

<template>
  <view class="panel annotation-panel">
    <view class="toolbar"><view><text class="section-title">AI 数据工坊</text><text class="muted small">真实照片标注 · YOLO 导出 · 本地训练</text></view><button v-if="canWrite&&batchId" class="primary compact" @click="createOpen=true">新建数据集</button></view>
    <scroll-view scroll-x class="dataset-strip" v-if="currentDatasets.length"><button v-for="row in currentDatasets" :key="row.id" class="dataset-chip" :class="{active:row.id===selectedDatasetId}" @click="chooseDataset(row.id)"><text>{{ row.name }}</text><text>{{ row.stats.total_images }}张 · {{ row.stats.reviewed_images }}已复核</text></button></scroll-view>
    <text v-if="error" class="notice error">{{ error }}</text><text v-if="notice" class="notice success">{{ notice }}</text>
    <template v-if="detail">
      <view class="card stack dataset-summary"><text class="section-title">{{ detail.name }}</text><text class="muted small">类别顺序：{{ classes.map(x=>x.code).join(' / ') }}</text><view class="stats-strip"><text>图片 {{ detail.stats.total_images }}</text><text>真实 {{ detail.stats.real_images }}</text><text>合成 {{ detail.stats.synthetic_images }}</text><text>已复核 {{ detail.stats.reviewed_images }}</text><text>train {{ detail.stats.splits.train.images }}</text><text>val {{ detail.stats.splits.val.images }}</text><text>test {{ detail.stats.splits.test.images }}</text></view></view>
      <SectionTabs v-model="section" :items="[{value:'images',label:'标注'},{value:'training',label:'训练'}]" />
      <template v-if="section==='images'">
        <view v-if="canWrite" class="actions import-actions"><button class="secondary" @click="uploadImage">上传照片</button><button class="secondary" @click="generateDemo">生成演示图</button><button class="secondary" @click="validate" :disabled="dirty">格式校验</button><button class="primary" @click="exportDataset" :disabled="dirty||!validation?.valid">导出 YOLO</button></view>
        <view v-if="exportInfo" class="export-result"><text>快照 v{{ exportInfo.version }} · SHA {{ exportInfo.sha256.slice(0,12) }}…</text><button class="text-button" @click="download">下载 ZIP</button></view>
        <view v-if="validation" class="notice" :class="validation.valid?'success':'error'">{{ validation.valid?'校验通过':'校验未通过' }}<text v-for="(item,index) in validation.errors" :key="index"> · {{ item }}</text></view>
        <scroll-view scroll-x class="image-strip" v-if="images.length"><button v-for="(row,index) in images" :key="row.id" class="image-chip" :class="{active:row.id===selectedImageId}" @click="selectImage(row.id)"><text>{{ index+1 }}. {{ row.filename }}</text><text>{{ row.split }} · {{ row.boxes.length }}框 · {{ row.review_status==='reviewed'?'已复核':'待复核' }}</text></button></scroll-view>
        <view v-if="currentImage" class="card stack editor-card">
          <view class="editor-toolbar"><view class="tool-action" :class="{active:drawMode}" @click="setDrawMode">连续框选</view><view class="tool-action" :class="{active:!drawMode}" @click="setSelectMode">选择拖动</view><view class="tool-action" :class="{disabled:!undoStack.length}" @click="undoStack.length&&undoBox()">撤销</view><view class="tool-action" :class="{disabled:selectedBox<0||!canWrite}" @click="selectedBox>=0&&removeBox(selectedBox)">删除选中框</view><view class="tool-action" :class="{disabled:!boxes.length}" @click="boxes.length&&clearBoxes()">清空</view><text class="muted small">{{ currentImage.width }}×{{ currentImage.height }}</text></view>
          <view class="category-bar"><button v-for="item in classes" :key="item.id" class="category-chip" :class="{active:Number(form.class_id)===item.id}" :style="{'--box-color':boxColor(item.id)}" @click="setClass(item.id)"><i></i><text>{{ item.id }} {{ item.name }}</text><b>{{ classCounts[item.id]||0 }}</b></button></view>
          <view class="canvas-wrap"><image :src="imageUrl" mode="widthFix" class="annotation-image" /><canvas id="annotationCanvas" canvas-id="annotationCanvas" class="annotation-canvas" disable-scroll @touchstart="touchStart" @touchmove="touchMove" @touchend="touchEnd" @touchcancel="touchEnd" /><text class="canvas-hint">{{ canvasStatus }} · 可在已有框内画框；拖拽框边角可直接缩放</text></view>
          <text class="muted small">连续框选可在已有框内部继续画新框；拖拽任意框的边或角可直接缩放，选择拖动可点选最内层框、改类、删除或移动。</text>
          <view class="form-grid"><view class="field"><text class="field-label">分区</text><picker :range="['train','val','test']" :value="['train','val','test'].indexOf(form.split)" @change="form.split=['train','val','test'][Number($event.detail.value)]"><view class="input">{{ form.split }}</view></picker></view></view>
          <view class="field"><text class="field-label">复核状态</text><picker :range="['草稿','已复核']" :value="form.review_status==='reviewed'?1:0" @change="form.review_status=Number($event.detail.value)===1?'reviewed':'draft'"><view class="input">{{ form.review_status==='reviewed'?'已复核':'草稿' }}</view></picker></view>
          <view class="field"><text class="field-label">复核说明</text><textarea v-model="form.note" class="textarea" auto-height maxlength="500" /></view>
          <view class="box-list"><view v-for="(box,index) in boxes" :key="index" class="box-row" :class="{selected:index===selectedBox}" @click="selectBox(index)"><i :style="{background:boxColor(box.class_id)}"></i><text class="box-class">{{ box.class_id }} {{ className(box.class_id) }}</text><text class="box-coords">{{ box.x.toFixed(3) }},{{ box.y.toFixed(3) }},{{ box.width.toFixed(3) }},{{ box.height.toFixed(3) }}</text><text class="box-delete" @click.stop="removeBox(index)">删除</text></view></view>
          <button v-if="canWrite" class="primary" :loading="busy" @click="save">保存标注与复核</button>
          <view class="field"><text class="field-label">导入当前批次记录ID</text><input v-model="importIds" class="input" placeholder="逗号分隔" /></view><button v-if="canWrite" class="secondary" @click="importExisting">导入已有识别/病害图片</button>
        </view>
        <view v-else class="card empty">请上传照片或生成演示图</view>
      </template>
      <template v-else>
        <view class="card stack"><text class="section-title">本地 YOLO 训练</text><text class="notice" :class="runtimeReady?'success':'warning'">{{ runtimeReady?'真实训练环境就绪':'真实训练依赖或预训练权重未就绪' }}</text><view class="form-grid"><view class="field"><text class="field-label">轮数</text><input v-model="trainingForm.epochs" class="input" type="number" /></view><view class="field"><text class="field-label">Batch</text><input v-model="trainingForm.batch_size" class="input" type="number" /></view><view class="field"><text class="field-label">尺寸</text><picker :range="['320','640','1280']" :value="['320','640','1280'].indexOf(String(trainingForm.imgsz))" @change="trainingForm.imgsz=Number(['320','640','1280'][Number($event.detail.value)])"><view class="input">{{ trainingForm.imgsz }}</view></picker></view><view class="field"><text class="field-label">设备</text><picker :range="['auto','cpu','0']" :value="['auto','cpu','0'].indexOf(trainingForm.device)" @change="trainingForm.device=['auto','cpu','0'][Number($event.detail.value)]"><view class="input">{{ trainingForm.device }}</view></picker></view></view><text class="muted small">先完成校验与导出；真实训练会二次确认，产物只登记、不自动激活。</text><view v-if="isAdmin" class="actions"><button class="primary" :disabled="!exportInfo||dirty||!runtimeReady" @click="startTraining('real')">开始真实训练</button><button class="secondary" :disabled="!exportInfo||dirty" @click="startTraining('dry_run')">仅检查数据流程</button></view></view>
        <view class="card stack"><text class="section-title">训练任务</text><text v-if="!jobs.length" class="empty">暂无训练任务</text><view v-for="row in jobs" :key="row.id" class="job-row"><view><text class="list-title">#{{ row.id }} · 数据集 {{ row.dataset_id }}</text><text class="muted small">{{ modeLabel(row.mode) }} · {{ statusLabel(row.status) }} · {{ row.progress }}%</text><text class="muted small">{{ row.note||row.error||'' }}</text></view><button v-if="isAdmin&&['pending','running'].includes(row.status)" class="text-button" @click="cancelJob(row)">取消</button></view></view>
      </template>
    </template>
    <view v-else class="card empty">当前批次暂无标注数据集</view>

    <view v-if="createOpen" class="overlay" @click.self="createOpen=false"><view class="bottom-sheet"><view class="sheet-heading"><text class="sheet-title">新建标注数据集</text><button class="icon-button" @click="createOpen=false"><AppIcon name="close" /></button></view><view class="field"><text class="field-label">名称</text><input v-model="createForm.name" class="input" /></view><view class="field"><text class="field-label">说明</text><textarea v-model="createForm.note" class="textarea" auto-height /></view><button class="primary" :loading="busy" @click="createDataset">创建</button></view></view>
  </view>
</template>

<style scoped>
.annotation-panel{gap:12px}.toolbar,.section-head,.row,.editor-actions,.export-result{display:flex;align-items:center;justify-content:space-between;gap:10px}.section-title{font-size:16px;font-weight:650;color:#294432}.compact{min-height:36px;padding:6px 12px;font-size:12px}.card{background:#fff;border:1px solid #e5ebe7;border-radius:15px;padding:14px}.stack{display:flex;flex-direction:column;gap:10px}.dataset-strip,.image-strip{white-space:nowrap;width:100%}.dataset-chip,.image-chip{display:inline-flex;flex-direction:column;gap:4px;min-width:180px;margin-right:8px;text-align:left;background:#fff;border:1px solid #e1e8e3;border-radius:12px;padding:11px}.dataset-chip.active,.image-chip.active{border-color:#2f6b4f;background:#eef6f1}.dataset-chip text:last-child,.image-chip text:last-child{font-size:10px;color:#7c8b81}.stats-strip{display:flex;gap:8px;flex-wrap:wrap;font-size:11px;color:#5e7465}.import-actions{flex-wrap:wrap}.import-actions button{font-size:12px;padding:8px 10px}.export-result{background:#eef6f1;padding:9px 11px;border-radius:9px;font-size:11px}.editor-toolbar{display:flex;align-items:center;gap:8px}.editor-toolbar .muted{margin-left:auto}.tool-action{font-size:11px;padding:6px 10px;background:#eef3ef;color:#45634d;border-radius:7px}.tool-action.disabled{opacity:.4}.tool-action.active{background:#254b3c;color:#fff}.category-bar{display:flex;gap:6px;flex-wrap:wrap}.category-chip{display:inline-flex;align-items:center;gap:5px;padding:7px 9px;border:1px solid #dfe6e1;border-radius:8px;background:#fff;font-size:11px;color:#52665a}.category-chip i{width:8px;height:8px;border-radius:3px;background:var(--box-color)}.category-chip b{font-size:10px;color:#849188}.category-chip.active{border-color:var(--box-color);background:#f5f8f6;color:#203d2d}.canvas-wrap{position:relative;width:100%;background:#eef1ef;border-radius:12px;overflow:hidden}.canvas-hint{position:absolute;left:8px;top:8px;z-index:3;padding:5px 7px;border-radius:5px;background:#173327d9;color:#eef7f1;font-size:10px;pointer-events:none}.annotation-image{display:block;width:100%}.annotation-canvas{position:absolute;left:0;top:0;width:100%;height:100%;z-index:2}.editor-actions button{font-size:12px}.selected-box-actions{display:flex;align-items:center;gap:7px;flex-wrap:wrap;padding:8px;background:#f3f7f4;border-radius:8px}.selected-box-actions>text{flex:1;min-width:120px;font-size:11px;color:#4e6656}.selected-box-actions button{font-size:11px;padding:6px 9px}.box-list{display:flex;flex-direction:column;gap:7px}.box-row{display:flex;align-items:center;gap:7px;padding:7px 8px;border:1px solid #dfe6e1;border-radius:8px;background:#fff}.box-row>i{width:8px;height:8px;border-radius:3px;flex-shrink:0}.box-class{font-size:11px;color:#36523c;min-width:92px}.box-coords{flex:1;min-width:0;font-size:9px;color:#7c8b81;overflow-wrap:anywhere}.box-delete{flex-shrink:0;font-size:10px;color:#a05036;padding:5px}.box-row.selected{border-color:#2f6b4f;background:#eef6f1}.box-row .text-button{font-size:10px;padding:4px;min-height:30px}.job-row{display:flex;align-items:flex-start;justify-content:space-between;gap:10px;padding:10px 0;border-top:1px solid #edf1ed}.job-row>view{min-width:0;flex:1}.list-title{display:block;font-size:13px;font-weight:600;color:#36523c}.overlay{position:fixed;inset:0;background:#102a2266;z-index:100;display:flex;align-items:flex-end;justify-content:center}.bottom-sheet{width:100%;max-width:560px;background:#fff;border-radius:22px 22px 0 0;padding:10px 20px calc(20px + env(safe-area-inset-bottom))}.sheet-heading{display:flex;align-items:center;justify-content:space-between;margin-bottom:12px}.sheet-title{font-size:18px;font-weight:650;color:#36513b}
</style>
