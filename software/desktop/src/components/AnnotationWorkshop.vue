<script setup>
import {computed,onBeforeUnmount,onMounted,reactive,ref,watch} from 'vue'
import {ElMessage,ElMessageBox} from 'element-plus'
import {label} from '../api.mjs'

const props=defineProps({api:{type:Function,required:true},batchId:Number,canWrite:Boolean,isAdmin:Boolean})
const datasets=ref([]),classes=ref([]),detail=ref(null),environment=ref(null),jobs=ref([])
const selectedDataset=ref(null),selectedImageId=ref(null),busy=ref(false),error=ref('')
const validation=ref(null),exportInfo=ref(null),polling=ref(false)
const createForm=reactive({open:false,name:'',note:''}),demoCount=ref(3),importIds=ref('')
const trainingForm=reactive({epochs:100,batch_size:4,imgsz:640,device:'auto'}),trainingSubmitting=ref(false)
const canvas=ref(null),imageUrl=ref(''),imageReady=ref(false),draftBoxes=ref([]),tempBox=ref(null)
const selectedBox=ref(-1),drawMode=ref(true),drawing=ref(false),draggingBox=ref(false),startPoint=ref(null),dragOffset=ref(null),undoStack=ref([]),savedSnapshot=ref('')
const resizingBox=ref(false),resizeHandle=ref(''),resizingIndex=ref(-1),resizeStart=ref(null),resizeOriginal=ref(null),hoverBox=ref(-1),hoverHandle=ref('')
const form=reactive({split:'train',review_status:'draft',note:'',class_id:0}),saving=ref(false)
const colors=['#37b26c','#e6a23c','#4da3ff','#c46bff','#ff6b6b']
const HANDLE_CURSORS={nw:'nwse-resize',se:'nwse-resize',ne:'nesw-resize',sw:'nesw-resize',n:'ns-resize',s:'ns-resize',e:'ew-resize',w:'ew-resize'}
const currentDatasets=computed(()=>datasets.value.filter(d=>!props.batchId||d.batch_id===props.batchId))
const images=computed(()=>detail.value?.images||[])
const currentImage=computed(()=>images.value.find(i=>i.id===selectedImageId.value))
const currentIndex=computed(()=>images.value.findIndex(i=>i.id===selectedImageId.value))
const stats=computed(()=>detail.value?.stats||null)
const canEdit=computed(()=>props.canWrite&&!busy.value&&!saving.value)
function annotationSnapshot(){return JSON.stringify({boxes:draftBoxes.value,split:form.split,review_status:form.review_status,note:form.note})}
const hasUnsavedChanges=computed(()=>imageReady.value&&savedSnapshot.value!==annotationSnapshot())
const runtimeReady=computed(()=>Boolean(environment.value?.ultralytics_installed&&environment.value?.base_model_exists))
const canSubmitTraining=computed(()=>Boolean(selectedDataset.value&&exportInfo.value&&!hasUnsavedChanges.value&&!trainingSubmitting.value))
const classCounts=computed(()=>Object.fromEntries(classes.value.map(c=>[c.id,draftBoxes.value.filter(box=>box.class_id===c.id).length])))
const selectedBoxData=computed(()=>selectedBox.value>=0?draftBoxes.value[selectedBox.value]:null)
const canvasStatus=computed(()=>`${drawMode.value?'连续框选':'选择拖动'} · 当前类别 ${className(Number(form.class_id))} · 共 ${draftBoxes.value.length} 框`)
let alive=true,revision=0,objectUrl='',renderedImage=null

function className(id){return classes.value.find(c=>c.id===id)?.name||`类别${id}`}
function boxColor(id){return colors[id%colors.length]}
function remember(){undoStack.value.push(draftBoxes.value.map(box=>({...box})));if(undoStack.value.length>30)undoStack.value.shift()}
function setClass(id){form.class_id=Number(id)}
function statusType(status){return status==='succeeded'?'success':status==='failed'?'danger':['running','pending'].includes(status)?'warning':'info'}
function modeLabel(mode){return mode==='real'?'真实训练':mode==='dry_run'?'数据流程检查':'—'}
async function loadClasses(){try{classes.value=(await props.api('/annotation/classes')).classes}catch(e){if(alive&&e.name!=='AbortError')error.value=e.message}}
async function loadDatasets(){
  const rev=++revision;busy.value=true;error.value=''
  try{
    const list=await props.api('/annotation/datasets')
    if(!alive||rev!==revision)return
    datasets.value=list
    if(!currentDatasets.value.some(d=>d.id===selectedDataset.value))selectedDataset.value=currentDatasets.value[0]?.id??null
    if(selectedDataset.value)await loadDataset(selectedDataset.value)
    else{detail.value=null;selectedImageId.value=null;clearImage()}
  }catch(e){if(alive&&e.name!=='AbortError')error.value=e.message}
  finally{if(alive)busy.value=false}
}
async function loadDataset(id){
  const rev=++revision
  try{
    const result=await props.api(`/annotation/datasets/${id}`)
    if(!alive||rev!==revision)return
    detail.value=result;selectedImageId.value=result.images[0]?.id??null
    datasets.value=datasets.value.map(d=>d.id===id?{...d,stats:result.stats,revision:result.revision,export_version:result.export_version}:d)
    validation.value=null;exportInfo.value=null
    if(selectedImageId.value)await loadImage(selectedImageId.value)
    else clearImage()
  }catch(e){if(alive&&e.name!=='AbortError')error.value=e.message}
}
async function loadImage(id){
  const rev=++revision
  clearImage()
  try{
    const blob=await props.api(`/annotation/annotation-images/${id}/file`,{blob:true})
    if(!alive||rev!==revision)return
    objectUrl=URL.createObjectURL(blob);imageUrl.value=objectUrl
    const image=new Image()
    image.onload=()=>{
      if(!alive||rev!==revision)return
      const target=canvas.value
      target.width=image.naturalWidth;target.height=image.naturalHeight
      const row=images.value.find(i=>i.id===id)
      renderedImage=image
      draftBoxes.value=(row?.boxes||[]).map(b=>({...b}))
      Object.assign(form,{split:row?.split||'train',review_status:row?.review_status||'draft',note:row?.note||''})
      savedSnapshot.value=annotationSnapshot()
      selectedBox.value=-1;undoStack.value=[];drawMode.value=true;hoverBox.value=-1;hoverHandle.value='';resizingBox.value=false;imageReady.value=true;setCursor('crosshair');draw()
    }
    image.src=objectUrl
  }catch(e){if(alive&&e.name!=='AbortError')error.value=e.message}
}
function clearImage(){
  imageReady.value=false;drawing.value=false;draggingBox.value=false;resizingBox.value=false;startPoint.value=null;dragOffset.value=null;resizeStart.value=null;resizeOriginal.value=null;hoverBox.value=-1;hoverHandle.value='';tempBox.value=null;draftBoxes.value=[];renderedImage=null;savedSnapshot.value='';undoStack.value=[]
  if(objectUrl){URL.revokeObjectURL(objectUrl);objectUrl=''}
  imageUrl.value=''
}
function draw(){
  const element=canvas.value
  if(!element)return
  const ctx=element.getContext('2d'),width=element.width,height=element.height
  ctx.clearRect(0,0,width,height)
  if(!renderedImage)return
  ctx.drawImage(renderedImage,0,0,width,height)
  const displayScale=element.getBoundingClientRect().width?width/element.getBoundingClientRect().width:1
  const boxes=tempBox.value?[...draftBoxes.value,tempBox.value]:draftBoxes.value
  boxes.forEach((box,index)=>{
    const x=(box.x-box.width/2)*width,y=(box.y-box.height/2)*height,w=box.width*width,h=box.height*height
    const color=boxColor(box.class_id)
    ctx.strokeStyle=color;ctx.lineWidth=Math.max(3,width/300)
    ctx.setLineDash(index===selectedBox.value?[12,6]:[]);ctx.strokeRect(x,y,w,h);ctx.setLineDash([])
    if(index<draftBoxes.value.length&&(index===selectedBox.value||index===hoverBox.value)){
      const hs=Math.max(8,10*displayScale)
      ctx.fillStyle='#fff';ctx.strokeStyle=color;ctx.lineWidth=Math.max(1.5,1.5*displayScale)
      for(const [hx,hy] of [[x,y],[x+w/2,y],[x+w,y],[x,y+h/2],[x+w,y+h/2],[x,y+h],[x+w/2,y+h],[x+w,y+h]]){
        ctx.fillRect(hx-hs/2,hy-hs/2,hs,hs);ctx.strokeRect(hx-hs/2,hy-hs/2,hs,hs)
      }
    }
    const text=`${box.class_id} ${className(box.class_id)}`
    ctx.font=`bold ${Math.max(18,width/45)}px sans-serif`
    const tw=ctx.measureText(text).width+16
    ctx.fillStyle=color;ctx.fillRect(x,Math.max(0,y-tw-6),tw,tw*0.62)
    ctx.fillStyle='#fff';ctx.fillText(text,x+8,Math.max(tw*0.45,y-12))
  })
}
function point(event){
  const rect=canvas.value.getBoundingClientRect()
  return{x:Math.max(0,Math.min(1,(event.clientX-rect.left)/rect.width)),y:Math.max(0,Math.min(1,(event.clientY-rect.top)/rect.height))}
}
function hitBox(p){
  const hits=draftBoxes.value.map((b,index)=>({index,b})).filter(({b})=>Math.abs(p.x-b.x)<=b.width/2&&Math.abs(p.y-b.y)<=b.height/2)
  if(!hits.length)return -1
  return hits.sort((a,b)=>a.b.width*a.b.height-b.b.width*b.b.height)[0].index
}
function resizeTargetAt(p){
  const element=canvas.value
  if(!element||!draftBoxes.value.length)return null
  const rect=element.getBoundingClientRect()
  if(!rect.width||!rect.height)return null
  const x=p.x*rect.width,y=p.y*rect.height,threshold=11,candidates=[]
  draftBoxes.value.forEach((box,index)=>{
    const left=(box.x-box.width/2)*rect.width,right=(box.x+box.width/2)*rect.width
    const top=(box.y-box.height/2)*rect.height,bottom=(box.y+box.height/2)*rect.height
    const nearL=Math.abs(x-left)<=threshold,nearR=Math.abs(x-right)<=threshold
    const nearT=Math.abs(y-top)<=threshold,nearB=Math.abs(y-bottom)<=threshold
    const withinX=x>=left-threshold&&x<=right+threshold,withinY=y>=top-threshold&&y<=bottom+threshold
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
function setCursor(cursor){if(canvas.value)canvas.value.style.cursor=cursor}
function refreshHover(p){
  if(!canvas.value||!imageReady.value)return
  const target=resizeTargetAt(p),inside=hitBox(p)>=0
  setCursor(target?HANDLE_CURSORS[target.handle]:drawMode.value?'crosshair':inside?'move':'default')
  const nextBox=target?.index??-1,nextHandle=target?.handle??''
  if(nextBox!==hoverBox.value||nextHandle!==hoverHandle.value){hoverBox.value=nextBox;hoverHandle.value=nextHandle;draw()}
}
function resetHover(){
  const changed=hoverBox.value!==-1||hoverHandle.value!==''
  hoverBox.value=-1;hoverHandle.value=''
  setCursor(drawMode.value?'crosshair':'default')
  if(changed)draw()
}
function applyResize(p){
  const box=draftBoxes.value[resizingIndex.value],start=resizeStart.value,original=resizeOriginal.value,handle=resizeHandle.value
  if(!box||!start||!original)return
  const minWidth=.01,minHeight=.01,dx=p.x-start.x,dy=p.y-start.y
  let left=original.x-original.width/2,right=original.x+original.width/2
  let top=original.y-original.height/2,bottom=original.y+original.height/2
  if(handle.includes('w'))left=Math.max(0,Math.min(left+dx,right-minWidth))
  if(handle.includes('e'))right=Math.min(1,Math.max(right+dx,left+minWidth))
  if(handle.includes('n'))top=Math.max(0,Math.min(top+dy,bottom-minHeight))
  if(handle.includes('s'))bottom=Math.min(1,Math.max(bottom+dy,top+minHeight))
  box.x=(left+right)/2;box.y=(top+bottom)/2;box.width=right-left;box.height=bottom-top
  form.review_status='draft';draw()
}
function startResize(event,target,p){
  if(!target)return
  selectedBox.value=target.index;form.class_id=draftBoxes.value[target.index].class_id;remember()
  resizingBox.value=true;resizingIndex.value=target.index;resizeHandle.value=target.handle;resizeStart.value=p;resizeOriginal.value={...draftBoxes.value[target.index]}
  hoverBox.value=target.index;hoverHandle.value=target.handle
  setCursor(HANDLE_CURSORS[target.handle]);capturePointer(event);draw()
}
function finishResize(event){
  const p=point(event)
  resizingBox.value=false;resizingIndex.value=-1;resizeHandle.value='';resizeStart.value=null;resizeOriginal.value=null
  releasePointer(event);refreshHover(p);draw()
}
function setDrawMode(){drawMode.value=true;selectedBox.value=-1;hoverBox.value=-1;hoverHandle.value='';setCursor('crosshair');draw()}
function setSelectMode(){drawMode.value=false;hoverBox.value=-1;hoverHandle.value='';setCursor('default');draw()}
function selectBox(index){selectedBox.value=index;form.class_id=draftBoxes.value[index].class_id;drawMode.value=false;hoverBox.value=-1;hoverHandle.value='';setCursor('default');draw()}
function pointerLeave(){if(!draggingBox.value&&!drawing.value&&!resizingBox.value)resetHover()}
function capturePointer(event){try{canvas.value?.setPointerCapture(event.pointerId)}catch{}}
function releasePointer(event){try{if(canvas.value?.hasPointerCapture(event.pointerId))canvas.value.releasePointerCapture(event.pointerId)}catch{}}
function pointerDown(event){
  if(!canEdit.value||!imageReady.value)return
  const p=point(event)
  const target=resizeTargetAt(p)
  if(target){startResize(event,target,p);return}
  if(!drawMode.value){
    const hit=hitBox(p)
    if(hit>=0){
      selectBox(hit);remember();draggingBox.value=true;startPoint.value=p
      dragOffset.value={x:p.x-draftBoxes.value[hit].x,y:p.y-draftBoxes.value[hit].y}
      capturePointer(event);return
    }
    selectedBox.value=-1;hoverBox.value=-1;hoverHandle.value='';setCursor('default');draw();return
  }
  remember();selectedBox.value=-1;drawing.value=true;startPoint.value=p;tempBox.value={class_id:Number(form.class_id||0),x:p.x,y:p.y,width:0,height:0}
  capturePointer(event)
}
function pointerMove(event){
  const p=point(event)
  if(resizingBox.value){applyResize(p);return}
  if(draggingBox.value&&selectedBox.value>=0){
    const box=draftBoxes.value[selectedBox.value]
    box.x=Math.max(box.width/2,Math.min(1-box.width/2,p.x-dragOffset.value.x))
    box.y=Math.max(box.height/2,Math.min(1-box.height/2,p.y-dragOffset.value.y))
    form.review_status='draft';draw();return
  }
  if(!drawing.value){refreshHover(p);return}
  const s=startPoint.value
  tempBox.value={...tempBox.value,x:(s.x+p.x)/2,y:(s.y+p.y)/2,width:Math.abs(p.x-s.x),height:Math.abs(p.y-s.y)}
  draw()
}
function pointerUp(event){
  if(resizingBox.value){finishResize(event);return}
  if(draggingBox.value){draggingBox.value=false;startPoint.value=null;dragOffset.value=null;releasePointer(event);refreshHover(point(event));draw();return}
  if(!drawing.value){refreshHover(point(event));return}
  const box=tempBox.value;drawing.value=false;tempBox.value=null
  if(box&&box.width>=.002&&box.height>=.002){draftBoxes.value.push(box);selectedBox.value=-1;form.review_status='draft';drawMode.value=true}
  else undoStack.value.pop()
  releasePointer(event)
  draw()
}
function removeBox(index=selectedBox.value){
  if(index<0||index>=draftBoxes.value.length)return
  remember();draftBoxes.value.splice(index,1);selectedBox.value=-1;hoverBox.value=-1;hoverHandle.value='';form.review_status='draft';drawMode.value=true;setCursor('crosshair');draw()
}
function changeBoxClass(target,value){
  const index=typeof target==='number'?target:draftBoxes.value.indexOf(target)
  if(index<0||index>=draftBoxes.value.length)return
  remember();draftBoxes.value[index].class_id=Number(value);form.class_id=Number(value);form.review_status='draft';draw()
}
function changeClass(){if(selectedBox.value>=0)changeBoxClass(selectedBox.value,form.class_id)}
function undoBox(){
  const previous=undoStack.value.pop();if(!previous)return
  draftBoxes.value=previous;selectedBox.value=-1;hoverBox.value=-1;hoverHandle.value='';form.review_status='draft';drawMode.value=true;setCursor('crosshair');draw()
}
async function clearBoxes(){
  if(!draftBoxes.value.length)return
  try{await ElMessageBox.confirm('确定清空当前图片的全部标注框？此操作可撤销。','清空标注',{type:'warning'})}catch{return}
  remember();draftBoxes.value=[];selectedBox.value=-1;hoverBox.value=-1;hoverHandle.value='';form.review_status='draft';drawMode.value=true;setCursor('crosshair');draw()
}
function stepImage(delta){
  const next=images.value[currentIndex.value+delta]
  if(next)selectImage(next.id)
}
async function selectImage(id){
  if(id===selectedImageId.value)return
  if(hasUnsavedChanges.value){
    try{await ElMessageBox.confirm('当前图片有未保存标注，切换将丢弃这些修改。','未保存修改',{type:'warning'})}
    catch{return}
  }
  selectedImageId.value=id;await loadImage(id)
}
async function chooseDataset(id){
  if(id===selectedDataset.value)return
  if(hasUnsavedChanges.value){
    try{await ElMessageBox.confirm('当前图片有未保存标注，切换数据集将丢弃这些修改。','未保存修改',{type:'warning'})}
    catch{return}
  }
  selectedDataset.value=id;await loadDataset(id)
}
async function saveAnnotations(){
  if(!currentImage.value)return
  if(form.review_status==='reviewed'&&!draftBoxes.value.length){ElMessage.warning('复核通过至少需要一个标注框');return}
  saving.value=true
  try{
    await props.api(`/annotation/annotation-images/${currentImage.value.id}`,{method:'PUT',body:{boxes:draftBoxes.value,split:form.split,review_status:form.review_status,note:form.note,expected_revision:currentImage.value.revision}})
    ElMessage.success('标注与复核状态已保存');await loadDataset(selectedDataset.value)
  }catch(e){ElMessage.error(e.message)}finally{saving.value=false}
}
async function createDataset(){
  if(!props.batchId||!createForm.name.trim()){ElMessage.warning('请选择批次并填写数据集名称');return}
  try{
    await props.api('/annotation/datasets',{method:'POST',body:{batch_id:props.batchId,name:createForm.name.trim(),note:createForm.note.trim()}})
    createForm.open=false;createForm.name='';createForm.note='';ElMessage.success('数据集已创建');await loadDatasets()
  }catch(e){ElMessage.error(e.message)}
}
async function generateDemo(){
  try{await props.api(`/annotation/datasets/${selectedDataset.value}/demo-images`,{method:'POST',body:{count:demoCount.value}});ElMessage.success('已生成合成演示图片与初标');await loadDataset(selectedDataset.value)}
  catch(e){ElMessage.error(e.message)}
}
async function uploadFiles(event){
  const files=[...(event.target.files||[])];event.target.value=''
  if(!files.length)return
  const body=new FormData();files.forEach(file=>body.append('files',file))
  try{await props.api(`/annotation/datasets/${selectedDataset.value}/images`,{method:'POST',body});ElMessage.success('图片已导入');await loadDataset(selectedDataset.value)}
  catch(e){ElMessage.error(e.message)}
}
async function importExisting(){
  const ids=importIds.value.split(/[,，\s]+/).map(Number).filter(id=>Number.isInteger(id)&&id>0)
  if(!ids.length){ElMessage.warning('请填写当前批次的识别或病害记录编号');return}
  try{await props.api(`/annotation/datasets/${selectedDataset.value}/import-existing`,{method:'POST',body:{record_ids:ids}});importIds.value='';ElMessage.success('已有图片已导入');await loadDataset(selectedDataset.value)}
  catch(e){ElMessage.error(e.message)}
}
async function validate(){
  if(hasUnsavedChanges.value){ElMessage.warning('请先保存当前标注，再校验数据集');return}
  try{validation.value=await props.api(`/annotation/datasets/${selectedDataset.value}/validate`,{method:'POST'});validation.value.valid?ElMessage.success('数据集校验通过'):ElMessage.warning('数据集存在待修正项')}
  catch(e){ElMessage.error(e.message)}
}
async function refreshDetail(){
  if(hasUnsavedChanges.value){
    try{await ElMessageBox.confirm('刷新将丢弃当前图片未保存的标注修改。','未保存修改',{type:'warning'})}catch{return}
  }
  await loadDataset(selectedDataset.value)
  await validate()
}
async function exportDataset(){
  if(hasUnsavedChanges.value){ElMessage.warning('请先保存当前标注，再导出数据集');return}
  try{
    const result=await props.api(`/annotation/datasets/${selectedDataset.value}/export`,{method:'POST'})
    await loadDataset(selectedDataset.value)
    exportInfo.value=result
    ElMessage.success('YOLO数据集快照已导出')
  }catch(e){
    if(e.message.includes('校验'))await validate()
    ElMessage.error(e.message)
  }
}
async function downloadExport(){
  try{
    const blob=await props.api(`/annotation/datasets/${selectedDataset.value}/exports/${exportInfo.value.version}/download`,{blob:true})
    const url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download=`annotation-dataset-${selectedDataset.value}-v${exportInfo.value.version}.zip`;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000)
  }catch(e){ElMessage.error(e.message)}
}
async function loadTraining(){
  try{const[env,list]=await Promise.all([props.api('/training/environment'),props.api('/training/jobs')]);if(!alive)return;environment.value=env;jobs.value=list}
  catch(e){if(alive&&e.name!=='AbortError')error.value=e.message}
}
async function submitTraining(mode){
  if(!canSubmitTraining.value){ElMessage.warning('请先选择已导出的数据集，并保存当前标注');return false}
  if(mode==='real'&&!runtimeReady.value){ElMessage.warning('真实训练依赖或预训练权重未就绪');return false}
  trainingSubmitting.value=true
  try{
    await props.api('/training/jobs',{method:'POST',body:{dataset_id:selectedDataset.value,...trainingForm,mode}})
    ElMessage.success(mode==='real'?'真实训练已提交':'数据流程检查已提交');await loadTraining();return true
  }catch(e){ElMessage.error(e.message);return false}finally{trainingSubmitting.value=false}
}
async function confirmRealTraining(){
  if(!canSubmitTraining.value){ElMessage.warning('请先选择已导出的数据集，并保存当前标注');return}
  if(!runtimeReady.value){ElMessage.warning('真实训练依赖或预训练权重未就绪');return}
  try{
    await ElMessageBox.confirm(
      `数据集 #${selectedDataset.value} · ${stats.value?.total_images||0} 张图片\n${trainingForm.epochs} 轮 · batch ${trainingForm.batch_size} · ${trainingForm.imgsz}px · ${trainingForm.device}\n\n将调用本机 Ultralytics 真实训练并生成权重，可能占用 GPU/CPU 较长时间。产物只登记、不自动激活。`,
      '确认真实训练',{type:'warning',confirmButtonText:'开始真实训练',cancelButtonText:'取消',customClass:'training-confirm'})
  }catch{return}
  await submitTraining('real')
}
async function checkDataFlow(){await submitTraining('dry_run')}
async function cancelTraining(job){
  try{await ElMessageBox.confirm(`取消训练任务 #${job.id}？已生成的未激活产物不会用于推理。`,'取消训练',{type:'warning'});await props.api(`/training/jobs/${job.id}/cancel`,{method:'POST'});ElMessage.success('已请求取消');await loadTraining()}catch{}
}
async function pollJobs(){if(polling.value)return;polling.value=true;try{await loadTraining()}finally{polling.value=false}}
function keydown(event){
  if(['INPUT','SELECT','TEXTAREA'].includes(event.target.tagName))return
  if((event.ctrlKey||event.metaKey)&&event.key.toLowerCase()==='s'){event.preventDefault();saveAnnotations()}
  else if((event.ctrlKey||event.metaKey)&&event.key.toLowerCase()==='z'){event.preventDefault();undoBox()}
  else if(/^[0-4]$/.test(event.key)){setClass(Number(event.key))}
  else if(event.key.toLowerCase()==='w'){setDrawMode();canvas.value?.focus()}
  else if(event.key==='Escape'){setSelectMode()}
  else if(event.key.toLowerCase()==='d'){stepImage(1)}
  else if(event.key==='Delete'){removeBox()}
}
watch(()=>props.batchId,()=>{selectedDataset.value=null;loadDatasets()})
let pollTimer
onMounted(async()=>{await loadClasses();await loadDatasets();await loadTraining();window.addEventListener('keydown',keydown);pollTimer=setInterval(()=>{if(jobs.value.some(j=>['pending','running'].includes(j.status)))pollJobs()},2000)})
onBeforeUnmount(()=>{alive=false;revision++;clearInterval(pollTimer);window.removeEventListener('keydown',keydown);clearImage()})
</script>

<template>
<div class="annotation-workshop">
  <el-alert type="info" :closable="false" show-icon title="AI 应用岗：框选标注 → 人工复核 → YOLO 导出 → 本地训练。合成演示图不代表真实病害；训练结果不自动激活。" class="space-bottom" />
  <div class="workshop-layout">
    <aside class="panel dataset-sidebar">
      <div class="section-heading"><h2>标注数据集</h2><el-button v-if="canWrite&&batchId" type="primary" size="small" @click="createForm.open=true">新建</el-button></div>
      <el-empty v-if="!currentDatasets.length" description="当前批次暂无数据集" :image-size="60" />
      <button v-for="dataset in currentDatasets" :key="dataset.id" class="dataset-item" :class="{active:selectedDataset===dataset.id}" @click="chooseDataset(dataset.id)">
        <strong>{{dataset.name}}</strong><span>#{{dataset.id}} · {{dataset.stats.total_images}} 张 · {{dataset.stats.reviewed_images}} 已复核</span>
      </button>
      <p class="muted small">切换顶部批次可查看对应数据集。</p>
    </aside>
    <section v-if="detail" class="panel dataset-main">
      <div class="section-heading"><div><h2>{{detail.name}}</h2><p class="muted">数据版本 {{detail.revision}} · 导出 {{detail.export_version}} 次 · 类别顺序：{{classes.map(c=>c.code).join(' / ')}}</p><p v-if="detail.note" class="muted">{{detail.note}}</p></div><div class="button-row">
        <el-button :loading="busy" @click="refreshDetail">刷新</el-button>
        <el-button v-if="canWrite" :disabled="hasUnsavedChanges" @click="validate">格式校验</el-button>
        <el-button v-if="canWrite" type="primary" :disabled="!validation?.valid||hasUnsavedChanges" @click="exportDataset">导出 YOLO</el-button>
      </div></div>
      <div class="stats-strip"><div><span>图片</span><strong>{{stats.total_images}}</strong></div><div><span>真实照片</span><strong>{{stats.real_images}}</strong></div><div><span>合成演示</span><strong>{{stats.synthetic_images}}</strong></div><div><span>已复核</span><strong>{{stats.reviewed_images}}</strong></div><div><span>待复核</span><strong>{{stats.pending_images}}</strong></div><div v-for="split in ['train','val','test']" :key="split"><span>{{split}}</span><strong>{{stats.splits[split].images}} 张 / {{stats.splits[split].boxes}} 框</strong></div></div>
      <el-collapse v-if="validation"><el-collapse-item :title="validation.valid?'校验通过：格式、范围、空标签、复核和跨分区重复检查完成':'校验未通过，请修正后重新导出'">
        <ul v-if="validation.errors.length" class="error-list"><li v-for="(item,i) in validation.errors" :key="i">{{item}}</li></ul><p v-else class="muted">近重复、同菌袋来源和标注质量仍需人工复核。</p>
      </el-collapse-item></el-collapse>
      <div v-if="exportInfo" class="export-result"><span>快照 v{{exportInfo.version}} · SHA256 {{exportInfo.sha256.slice(0,16)}}…</span><el-button link type="primary" @click="downloadExport">下载 ZIP（images / labels / classes.txt / data.yaml）</el-button></div>
      <div v-if="canWrite" class="import-bar">
        <label class="file-button">上传图片<input type="file" accept="image/png,image/jpeg,image/webp" multiple @change="uploadFiles" /></label>
        <el-select v-model="demoCount" style="width:90px" aria-label="演示图片数量"><el-option v-for="n in [3,4,5]" :key="n" :label="`${n}张`" :value="n" /></el-select>
        <el-button @click="generateDemo">生成合成演示图</el-button>
        <el-input v-model="importIds" style="width:180px" placeholder="导入记录ID，逗号分隔" aria-label="导入记录编号" /><el-button @click="importExisting">导入已有图片</el-button>
      </div>
      <div class="annotation-editor">
        <div class="image-list"><button v-for="(image,index) in images" :key="image.id" class="image-item" :class="{active:image.id===selectedImageId}" @click="selectImage(image.id)"><span>{{index+1}}. {{image.filename}}</span><small>{{label(image.source)}} · {{image.split}} · {{image.boxes.length}}框 · {{image.review_status==='reviewed'?'已复核':'待复核'}}</small></button></div>
        <div class="canvas-panel">
          <div v-if="currentImage" class="canvas-toolbar">
            <el-button size="small" :disabled="currentIndex<=0" @click="stepImage(-1)">上一张</el-button>
            <el-button size="small" :disabled="currentIndex>=images.length-1" @click="stepImage(1)">下一张 D</el-button>
            <el-button size="small" :type="drawMode?'primary':'default'" @click="setDrawMode">连续框选 W</el-button>
            <el-button size="small" :type="!drawMode?'primary':'default'" @click="setSelectMode">选择拖动 Esc</el-button>
            <el-button size="small" :disabled="!undoStack.length" @click="undoBox">撤销 Ctrl+Z</el-button>
            <el-button size="small" :disabled="!draftBoxes.length" @click="clearBoxes">清空</el-button>
            <span class="muted">{{currentImage.width}} × {{currentImage.height}}</span>
          </div>
          <div v-if="currentImage" class="category-bar"><button v-for="c in classes" :key="c.id" class="category-chip" :class="{active:Number(form.class_id)===c.id}" :style="{'--box-color':boxColor(c.id)}" @click="setClass(c.id)"><i></i><text>{{c.id}} {{c.name}}</text><b>{{classCounts[c.id]||0}}</b></button></div>
          <div v-if="currentImage" class="canvas-wrap"><canvas ref="canvas" tabindex="0" aria-label="图片框选标注画布" @pointerdown="pointerDown" @pointermove="pointerMove" @pointerup="pointerUp" @pointercancel="pointerUp" @pointerleave="pointerLeave" /><div class="canvas-hint">{{canvasStatus}} · 悬浮框边或角可直接拖拽缩放；连续框选可在已有框内继续画框</div><p v-if="!imageReady" class="muted">正在加载图片…</p></div>
          <el-empty v-else description="请上传图片或生成3至5张合成演示图" :image-size="70" />
          <div v-if="currentImage" class="annotation-controls">
            <label>分区<el-select v-model="form.split" style="width:110px"><el-option v-for="s in ['train','val','test']" :key="s" :label="s" :value="s" /></el-select></label>
            <label>复核<el-select v-model="form.review_status" style="width:120px"><el-option label="草稿" value="draft" /><el-option label="已复核" value="reviewed" /></el-select></label>
            <el-input v-model="form.note" placeholder="复核说明（可选）" style="flex:1;min-width:160px" />
            <el-button v-if="canWrite" type="primary" :loading="saving" @click="saveAnnotations">保存 Ctrl+S</el-button>
          </div>
          <div class="box-list"><div v-for="(box,index) in draftBoxes" :key="index" class="box-row" :class="{selected:index===selectedBox}" @click="selectBox(index)"><i :style="{background:boxColor(box.class_id)}"></i><select :value="box.class_id" class="box-class-select" @click.stop @change="changeBoxClass(box,Number($event.target.value))"><option v-for="c in classes" :key="c.id" :value="c.id">{{c.id}} {{c.name}}</option></select><span>x{{box.x.toFixed(3)}} y{{box.y.toFixed(3)}} w{{box.width.toFixed(3)}} h{{box.height.toFixed(3)}}</span><el-button link type="danger" size="small" @click.stop="removeBox(index)">删除</el-button></div></div>
        </div>
      </div>
      <el-collapse class="space-top"><el-collapse-item title="类别与标注规则"><el-table :data="classes" size="small"><el-table-column prop="id" label="编号" width="70" /><el-table-column prop="code" label="YOLO类别" /><el-table-column prop="name" label="显示名称" /><el-table-column prop="rule" label="判定要点" /></el-table><p class="muted">每行格式：类别 中心x 中心y 宽 高；全部归一化到0~1。遮挡超过七成不标，框边界贴住目标，不框背景。</p></el-collapse-item></el-collapse>
    </section>
    <el-empty v-else description="选择或新建一个标注数据集" :image-size="80" />
  </div>

  <section class="panel training-panel space-top">
    <div class="section-heading"><div><h2>本地 YOLO 训练接口</h2><p class="muted">真实训练调用本机 Ultralytics 并生成权重；数据流程检查不生成权重。产物只登记、不自动激活。</p></div><el-tag :type="runtimeReady?'success':'warning'">{{runtimeReady?'真实训练环境就绪':'数据流程检查可用'}}</el-tag></div>
    <div class="training-form"><label>轮数<el-input-number v-model="trainingForm.epochs" :min="1" :max="1000" /></label><label>Batch<el-input-number v-model="trainingForm.batch_size" :min="1" :max="64" /></label><label>尺寸<el-select v-model="trainingForm.imgsz" style="width:110px"><el-option v-for="n in [320,640,1280]" :key="n" :label="n" :value="n" /></el-select></label><label>设备<el-select v-model="trainingForm.device" style="width:120px"><el-option label="auto" value="auto" /><el-option label="cpu" value="cpu" /><el-option label="GPU 0" value="0" /></el-select></label><template v-if="isAdmin"><el-button type="primary" :loading="trainingSubmitting" :disabled="!canSubmitTraining||!runtimeReady" @click="confirmRealTraining">开始真实训练</el-button><el-button :loading="trainingSubmitting" :disabled="!canSubmitTraining" @click="checkDataFlow">仅检查数据流程</el-button></template></div>
    <p class="muted">先完成校验与导出；标注变更后必须重新导出。真实训练前会再次确认参数，完成后请在「视觉检测 → 模型与评估」独立验收并激活。</p>
    <el-table :data="jobs" size="small"><el-table-column prop="id" label="任务" width="80" /><el-table-column prop="dataset_id" label="数据集" width="90" /><el-table-column label="模式" width="120"><template #default="{row}"><el-tag :type="row.mode==='real'?'success':'info'">{{modeLabel(row.mode)}}</el-tag></template></el-table-column><el-table-column label="状态" width="110"><template #default="{row}"><el-tag :type="statusType(row.status)">{{label(row.status)}}</el-tag></template></el-table-column><el-table-column prop="progress" label="进度" width="90" /><el-table-column prop="created_by" label="提交人" /><el-table-column prop="note" label="结果说明" min-width="240" show-overflow-tooltip /><el-table-column label="操作" width="100"><template #default="{row}"><el-button v-if="isAdmin" link type="danger" :disabled="!['pending','running'].includes(row.status)" @click="cancelTraining(row)">取消</el-button><el-button v-else-if="row.model_id" link type="primary" @click="$emit('open-models')">去激活</el-button></template></el-table-column></el-table>
  </section>

  <el-dialog v-model="createForm.open" title="新建标注数据集" width="520px"><el-form label-position="top"><el-form-item label="数据集名称"><el-input v-model="createForm.name" maxlength="120" /></el-form-item><el-form-item label="说明"><el-input v-model="createForm.note" type="textarea" maxlength="500" /></el-form-item></el-form><div class="dialog-actions"><el-button @click="createForm.open=false">取消</el-button><el-button type="primary" @click="createDataset">创建</el-button></div></el-dialog>
</div>
</template>

<style scoped>
.workshop-layout{display:grid;grid-template-columns:240px minmax(0,1fr);gap:16px}.dataset-sidebar{padding:16px;align-self:start}.dataset-item{display:flex;flex-direction:column;gap:6px;width:100%;text-align:left;padding:12px;border:1px solid #e3e8e4;border-radius:9px;background:#fff;margin-bottom:8px;cursor:pointer}.dataset-item.active{border-color:#2f6b4f;background:#eef6f1}.dataset-item span,.small{font-size:12px;color:#718078}.dataset-main{padding:18px;min-width:0}.stats-strip{display:flex;gap:12px;flex-wrap:wrap;margin:14px 0}.stats-strip div{background:#f5f8f6;border-radius:8px;padding:10px 14px;min-width:105px}.stats-strip span{display:block;color:#718078;font-size:12px}.stats-strip strong{font-size:18px}.import-bar,.training-form{display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin:14px 0}.annotation-editor{display:grid;grid-template-columns:190px minmax(0,1fr);gap:14px;margin-top:16px}.image-list{max-height:560px;overflow:auto}.image-item{display:flex;flex-direction:column;gap:5px;width:100%;padding:9px;border:0;border-bottom:1px solid #edf0ee;background:#fff;text-align:left;cursor:pointer}.image-item.active{background:#eef6f1;color:#23583f}.image-item span{font-size:12px;word-break:break-all}.image-item small{color:#718078}.canvas-panel{min-width:0}.canvas-toolbar,.annotation-controls{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-bottom:10px}.canvas-wrap{background:#202722;border-radius:10px;min-height:300px;display:flex;align-items:center;justify-content:center;overflow:auto}.canvas-wrap canvas{display:block;max-width:100%;max-height:560px;touch-action:none;cursor:crosshair}.annotation-controls label,.training-form label{display:flex;gap:7px;align-items:center;font-size:13px}.annotation-class{border:1px solid #dcdfdc;border-radius:6px;padding:8px;min-width:150px;background:#fff}.category-bar{display:flex;gap:7px;flex-wrap:wrap;margin:10px 0}.category-chip{display:inline-flex;align-items:center;gap:6px;padding:7px 10px;border:1px solid #dfe5e1;border-radius:8px;background:#fff;font-size:12px;color:#52665a}.category-chip i{width:9px;height:9px;border-radius:3px;background:var(--box-color)}.category-chip b{font-size:11px;color:#849188}.category-chip.active{border-color:var(--box-color);background:#f5f8f6;color:#203d2d}.canvas-wrap{position:relative}.canvas-hint{position:absolute;left:10px;top:10px;z-index:2;padding:6px 9px;border-radius:6px;background:#15251ed9;color:#e8f3ec;font-size:11px;pointer-events:none}.box-list{display:flex;flex-direction:column;gap:7px;margin-top:10px}.box-row{display:flex;align-items:center;gap:8px;padding:7px 9px;border:1px solid #dfe5e1;border-radius:8px;background:#fff;cursor:pointer}.box-row>i{width:9px;height:9px;border-radius:3px;flex-shrink:0}.box-row>span{flex:1;min-width:0;font-size:11px;color:#718078;overflow-wrap:anywhere}.box-class-select{width:135px;min-height:30px;border:1px solid #dfe5e1;border-radius:6px;background:#fff;color:#36523c;font-size:12px;padding:3px 6px}.box-row.selected{border-color:#2f6b4f;background:#eef6f1}.export-result{display:flex;justify-content:space-between;gap:12px;align-items:center;background:#eef6f1;padding:10px 12px;border-radius:8px;font-size:13px}.training-panel{padding:18px}.error-list{max-height:180px;overflow:auto;color:#b42318}:global(.training-confirm .el-message-box__message){white-space:pre-line;line-height:1.7}.space-bottom{margin-bottom:14px}.space-top{margin-top:16px}@media(max-width:1100px){.workshop-layout{grid-template-columns:1fr}.dataset-sidebar{display:flex;gap:8px;overflow:auto}.dataset-sidebar .section-heading{display:flex;flex:0 0 auto;margin:0}.dataset-sidebar .section-heading h2{display:none}.dataset-sidebar>.muted{display:none}.dataset-item{min-width:210px}.annotation-editor{grid-template-columns:1fr}.image-list{display:flex;max-height:none;overflow:auto}.image-item{min-width:180px;border:1px solid #e3e8e4;border-radius:7px;margin-right:8px}}
</style>
