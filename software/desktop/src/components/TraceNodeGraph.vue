<script setup>
import {computed,onBeforeUnmount,onMounted,ref,watch} from 'vue'

const props=defineProps({
  stations:{type:Array,default:()=>['报告工作台','平台签发节点','浏览器核验节点']},
  mode:String, station:Number, links:{type:Array,default:()=>[]},
})

// Coordinates are fractions of the usable area, so a dragged layout scales with the panel.
const home=[{x:.12,y:.63},{x:.50,y:.27},{x:.88,y:.63}]
const positions=ref(home.map(p=>({...p})))
const area=ref(null),size=ref({width:0,height:0}),dragging=ref(-1)
const elapsed=ref([0,0,0])
const reduced=ref(false),still=ref(false),visible=ref(false),tabVisible=ref(!document.hidden)
const motionQuery=window.matchMedia('(prefers-reduced-motion: reduce)')
const animating=computed(()=>visible.value && tabVisible.value && !reduced.value && !still.value &&
  props.mode!=='paused' && props.mode!=='error')
let grab=null,observer,visibilityObserver,resetFrame=0,motionFrame=0,lastTime=null
function tick(now){
  if(!animating.value)return
  const delta=lastTime===null?0:Math.min(now-lastTime,64)/1000
  lastTime=now
  elapsed.value=elapsed.value.map((t,i)=>dragging.value===i?t:t+delta)
  motionFrame=requestAnimationFrame(tick)
}
watch(animating,active=>{
  cancelAnimationFrame(motionFrame)
  lastTime=null
  if(active)motionFrame=requestAnimationFrame(tick)
})
function syncPreference(){reduced.value=motionQuery.matches}
function syncTab(){tabVisible.value=!document.hidden}
const clamp=v=>Math.max(0,Math.min(1,v))
const radius=computed(()=>Math.min(34,Math.max(19,size.value.height*.14)))
const bounds=computed(()=>{
  const side=Math.min(size.value.width/3,60)
  const top=radius.value+8
  return {left:side,top,width:Math.max(1,size.value.width-2*side),
    height:Math.max(1,size.value.height-top-radius.value-36)}
})
// Ramp up from the anchor on entry and after a drop, so the first frame stays under the pointer.
const points=computed(()=>positions.value.map((p,i)=>{
  const t=elapsed.value[i],phase=i*2.15
  const drift=reduced.value || (dragging.value===i && grab?.moved)?0:Math.min(1,t/.6)
  const dx=drift*8*Math.sin(t*(1.02+i*.08)+phase)
  const dy=drift*14*Math.sin(t*(1.38-i*.09)+phase)
  return {
    x:bounds.value.left+clamp(p.x+dx/bounds.value.width)*bounds.value.width,
    y:bounds.value.top+clamp(p.y+dy/bounds.value.height)*bounds.value.height,
  }
}))
const moved=computed(()=>positions.value.some((p,i)=>Math.abs(p.x-home[i].x)+Math.abs(p.y-home[i].y)>.0001))
const edges=computed(()=>points.value.slice(1).map((end,i)=>{
  const start=points.value[i],dx=end.x-start.x,dy=end.y-start.y
  const length=Math.hypot(dx,dy),angle=Math.atan2(dy,dx),gap=radius.value+7
  return {left:start.x+Math.cos(angle)*gap+'px',top:start.y+Math.sin(angle)*gap+'px',
    width:Math.max(0,length-2*gap)+'px',transform:'rotate('+angle+'rad)'}
}))
function start(event,i){
  if(grab||event.button!==0||!event.isPrimary)return
  cancelAnimationFrame(resetFrame)
  grab={id:event.pointerId,el:event.currentTarget,i,clientX:event.clientX,clientY:event.clientY,
    origin:{...points.value[i]},moved:false}
  event.currentTarget.setPointerCapture(event.pointerId)
  dragging.value=i
}
function move(event){
  if(!grab||event.pointerId!==grab.id)return
  if(event.clientX===grab.clientX && event.clientY===grab.clientY && !grab.moved)return
  grab.moved=true
  elapsed.value[grab.i]=0
  positions.value[grab.i]={
    x:clamp((grab.origin.x-bounds.value.left+event.clientX-grab.clientX)/bounds.value.width),
    y:clamp((grab.origin.y-bounds.value.top+event.clientY-grab.clientY)/bounds.value.height),
  }
}
function release(event){
  if(!grab||(event&&event.pointerId!==grab.id))return
  const {el,id}=grab
  grab=null;dragging.value=-1
  if(el.hasPointerCapture(id))el.releasePointerCapture(id)
}
function nudge(event,i){
  const offsets={ArrowLeft:[-1,0],ArrowRight:[1,0],ArrowUp:[0,-1],ArrowDown:[0,1]}
  const offset=offsets[event.key]
  if(!offset||grab)return
  event.preventDefault()
  cancelAnimationFrame(resetFrame)
  const step=event.shiftKey?16:6,p=positions.value[i]
  positions.value[i]={x:clamp(p.x+offset[0]*step/bounds.value.width),y:clamp(p.y+offset[1]*step/bounds.value.height)}
}
function reset(){
  release()
  cancelAnimationFrame(resetFrame)
  const from=positions.value.map(p=>({...p})),startTime=performance.now()
  const duration=matchMedia('(prefers-reduced-motion: reduce)').matches?0:240
  function tick(now){
    const progress=duration?Math.min(1,(now-startTime)/duration):1
    const t=1-(1-progress)**3
    positions.value=home.map((p,i)=>({x:from[i].x+(p.x-from[i].x)*t,y:from[i].y+(p.y-from[i].y)*t}))
    if(progress<1)resetFrame=requestAnimationFrame(tick)
  }
  tick(startTime)
}
onMounted(()=>{
  function measure(){
    release()
    size.value={width:area.value.clientWidth,height:area.value.clientHeight}
  }
  syncPreference()
  motionQuery.addEventListener('change',syncPreference)
  document.addEventListener('visibilitychange',syncTab)
  visibilityObserver=new IntersectionObserver(([entry])=>{visible.value=entry.isIntersecting})
  visibilityObserver.observe(area.value)
  measure();observer=new ResizeObserver(measure);observer.observe(area.value)
})
onBeforeUnmount(()=>{
  observer?.disconnect()
  visibilityObserver?.disconnect()
  motionQuery.removeEventListener('change',syncPreference)
  document.removeEventListener('visibilitychange',syncTab)
  cancelAnimationFrame(motionFrame)
  cancelAnimationFrame(resetFrame)
  release()
})
</script>

<template>
  <section class="trace-graph" aria-label="可拖动的流程节点" :style="{'--diameter':(2*radius)+'px'}">
    <div class="graph-tools"><small>拖动节点可调整布局</small>
      <div class="canvas-actions">
        <button v-if="!reduced" type="button" :aria-pressed="still" @click="still=!still">{{still?'恢复浮动':'暂停浮动'}}</button>
        <button v-if="moved" type="button" @click="reset">复位布局</button>
      </div>
    </div>
    <div ref="area" class="graph-area">
      <div v-for="(style,i) in edges" :key="i" class="edge" :class="{flow:mode==='auto'&&links.includes(i)}" :style="style" aria-hidden="true"><i/></div>
      <button v-for="(name,i) in stations" :key="name" type="button" class="geo-node"
        :class="['node-'+i,{current:mode!=='idle'&&station===i,working:mode==='auto'&&station===i,held:dragging===i,failed:mode==='error'&&station===i}]"
        :style="{left:points[i].x+'px',top:points[i].y+'px'}" :aria-label="name+'，可拖动，方向键微调'"
        @pointerdown="start($event,i)" @pointermove="move" @pointerup="release" @pointercancel="release"
        @lostpointercapture="release" @keydown="nudge($event,i)">
        <span class="symbol" aria-hidden="true"></span><span class="node-name">{{name}}</span>
      </button>
    </div>
  </section>
</template>

<style scoped>
.trace-graph{--ink:#233e39;position:relative;isolation:isolate;overflow:hidden;height:clamp(200px,24vh,290px);border:1px solid #d9e3dd;border-radius:10px;background-color:#f7faf8;background-image:radial-gradient(#91aaa65c .8px,transparent 1px);background-size:20px 20px;color:var(--ink)}
.graph-tools{position:absolute;inset:8px 14px auto;display:flex;align-items:center;justify-content:space-between;height:23px}.graph-tools small,.graph-tools button{font-family:inherit;line-height:1.2;font-size:12px;color:#50685b}.canvas-actions{display:flex;gap:6px}.graph-tools button{border:1px solid #cedbd5;background:#ffffffd9;padding:4px 9px;border-radius:20px;cursor:pointer}.graph-tools button:hover{background:#e4ede6}
.graph-area{position:absolute;inset:32px 0 2px}.edge{position:absolute;height:1.5px;background:#abbdb4;transform-origin:left center;pointer-events:none}.edge.flow{background:#83a797}.edge i{display:none}.edge.flow i{position:absolute;display:block;top:-2px;width:6px;height:6px;border-radius:50%;background:#277c5d;animation:send 1.4s cubic-bezier(.45,0,.3,1) infinite}
.geo-node{position:absolute;z-index:1;transform:translate(-50%,-50%);width:var(--diameter);height:var(--diameter);padding:0;display:grid;place-items:center;background:none;border:0;border-radius:8px;color:var(--ink);cursor:grab;touch-action:none;user-select:none;-webkit-user-select:none;-webkit-tap-highlight-color:transparent}.geo-node.held{cursor:grabbing;z-index:3}.geo-node:focus-visible{outline:2px dashed #207157;outline-offset:6px}
.symbol{--turn:0deg;--scale:1;width:91%;height:91%;box-sizing:border-box;background:#fff;box-shadow:0 4px 10px #193c3012;border:2px solid currentColor;transform:rotate(var(--turn)) scale(var(--scale));transition:transform .19s cubic-bezier(.18,.8,.22,1.25),background .22s,color .22s,box-shadow .22s}.node-0 .symbol{border-radius:50%}.node-1 .symbol{--turn:45deg;width:71%;height:71%;border-radius:3px}.node-2 .symbol{border-radius:5px;width:85%;height:85%}
.geo-node:hover .symbol,.geo-node:focus-visible .symbol{--scale:1.08}.geo-node.held .symbol{--scale:.94;box-shadow:0 0 0 5px #2b71551c}.geo-node.current .symbol{color:#206349;background:#206349;box-shadow:0 0 0 5px #c6dfd055}.geo-node.failed .symbol{color:#a55532;background:#a55532}.geo-node.working .symbol::after{content:"";position:absolute;inset:-3px;border:1px solid #27855e;border-radius:inherit;animation:signal 1.6s ease-out infinite}
.node-name{position:absolute;top:calc(100% + 7px);left:50%;transform:translateX(-50%);white-space:nowrap;font-family:inherit;line-height:1.4;font-size:14px;font-weight:500;color:#344d40}.current .node-name{color:#16583b;font-weight:650}
@keyframes send{from{left:0;opacity:0}15%,80%{opacity:1}to{left:100%;opacity:0}}@keyframes signal{to{transform:scale(1.35);opacity:0}}
@media(max-width:600px){.node-name{font-size:12px}.graph-tools{inset-inline:10px}}
@media(prefers-reduced-motion:reduce){.symbol{transition:none}.edge.flow i,.geo-node.working .symbol::after{animation:none}}
</style>
