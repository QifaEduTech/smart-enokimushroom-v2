<script setup>
import {computed,onBeforeUnmount,onMounted,ref} from 'vue'
import {VideoPlay,VideoPause,Right,FullScreen} from '@element-plus/icons-vue'
import TraceNodeGraph from './TraceNodeGraph.vue'
import {inspectReport,stages} from '../proof-node.mjs'

const props=defineProps({api:Function,reportId:Number,format:String,receipt:Object,writable:Boolean,disabled:Boolean,demo:Object,sample:Object,reissue:Boolean})
const emit=defineEmits(['busy','issued'])
const canExpand=Boolean(document.fullscreenEnabled)
const panel=ref(null),expanded=ref(false),mode=ref('idle'),results=ref([]),focus=ref(0)
const pending=ref(false),failure=ref(''),delay=ref(props.demo?1000:2400)
let timer,reader,controller
const active=computed(()=>mode.value==='auto'||mode.value==='paused')
const enabled=computed(()=>!props.disabled && (props.demo ? props.sample : props.reportId && (props.writable||props.receipt)))
const demoStages=stages.map((stage,i)=>({ ...stage, ...({
  0:{question:'这轮演示使用哪个样例？',purpose:'读取内置的示例文件，不使用当前批次的业务报告。'},
  2:{question:'同一个样例能反复签发吗？',purpose:'每轮签发都有独立的演示交易编号；样例原件不变，正式报告版本也不变。'},
  5:{question:'如何验证演示区块确实被签过？',purpose:'用本页面临时生成的公钥验证 Ed25519 签名。演示密钥不是平台正式签发密钥。'},
  6:{question:'原件能通过核验吗？',purpose:'在浏览器重算示例原件的指纹，与当前演示回执比对。'},
}[i]) }))
const visibleStages=computed(()=>props.demo?demoStages:stages)
const title=computed(()=>props.demo?'演示签发与核验':'动态核验节点')
const demoStations=['示例报告','浏览器演示签发','浏览器核验节点']
const status=computed(()=>({idle:'待启动',auto:'自动演示',paused:'已暂停',done:'核验完成',error:'核验中断'})[mode.value])
const detail=computed(()=>results.value[focus.value])
const packetLinks=[[0,1],[],[1],[],[1],[],[1],[1]]
const station=computed(()=>stages[focus.value].station)
function finish(state){
  clearTimeout(timer)
  mode.value=state
  emit('busy',false)
}
function schedule(){
  clearTimeout(timer)
  if(mode.value==='auto'&&!pending.value)timer=setTimeout(advance,delay.value)
}
function begin(state){
  if(!enabled.value)return
  clearTimeout(timer)
  controller?.abort()
  controller=new AbortController()
  // 演示模式仅影响未选版本时的新签发；已选具体版本时仍然回放该版本
  reader=inspectReport({api:props.api,reportId:props.reportId,format:props.format,receipt:props.receipt,reissue:props.reissue,
    demo:props.demo,sample:props.sample,signal:controller.signal,onIssue:r=>emit('issued',r)})
  results.value=[];failure.value='';focus.value=0;mode.value=state
  emit('busy',true)
  advance()
}
async function advance(){
  if(pending.value||!active.value)return
  const current=controller
  pending.value=true
  focus.value=results.value.length
  try{
    const {value,done}=await reader.next()
    if(current.signal.aborted)return
    if(done)throw new Error('节点流程提前结束')
    results.value.push(value)
    if(results.value.length===stages.length)finish('done')
  }catch(e){
    if(current.signal.aborted)return
    failure.value=e.message
    finish('error')
  }finally{
    if(!current.signal.aborted){pending.value=false;schedule()}
  }
}
function play(){
  if(!active.value){begin('auto');return}
  if(mode.value==='auto'){clearTimeout(timer);mode.value='paused'}
  else{mode.value='auto';advance()}
}
function step(){
  if(!active.value){begin('paused');return}
  clearTimeout(timer);mode.value='paused';advance()
}
function reset(){
  clearTimeout(timer);controller?.abort();reader?.return()
  pending.value=false;results.value=[];failure.value='';focus.value=0
  finish('idle')
}
function inspect(index){
  if(pending.value||(mode.value!=='idle'&&!results.value[index]))return
  if(mode.value==='auto'){clearTimeout(timer);mode.value='paused'}
  focus.value=index
}
function fullChanged(){expanded.value=document.fullscreenElement===panel.value}
async function fullscreen(){
  if(expanded.value)await document.exitFullscreen()
  else await panel.value.requestFullscreen()
}
onMounted(()=>{
  document.addEventListener('fullscreenchange',fullChanged)
  if(props.demo)begin('auto')
})
onBeforeUnmount(()=>{
  document.removeEventListener('fullscreenchange',fullChanged)
  clearTimeout(timer);controller?.abort();reader?.return();emit('busy',false)
})
</script>

<template>
  <section ref="panel" class="node-monitor" :aria-label="title">
    <header class="monitor-head"><div><p v-if="demo" class="context demo-context">演示样例 · {{sample.label}} · 未写入正式链</p>
      <p v-else class="context">{{reportId?'报告 #'+reportId:'等待批次报告'}} · {{format.toUpperCase()}}<template v-if="receipt"> · v{{receipt.transaction.version}}</template></p>
      <h2>{{title}}</h2></div><button v-if="canExpand" class="expand" @click="fullscreen"><el-icon><FullScreen/></el-icon>{{expanded?'退出全屏':'全屏演示'}}</button></header>
    <div class="node-canvas">
      <div class="readout"><span><i :class="{live:active}"></i>{{status}}</span><span>{{results.length}} / {{stages.length}} 步</span></div>
      <TraceNodeGraph :stations="demo?demoStations:undefined" :mode="mode" :station="station" :links="packetLinks[focus]" />
      <div class="step-brief">
        <section class="purpose" aria-live="polite"><small>业务作用 · {{visibleStages[focus].name}}</small>
          <h3>{{visibleStages[focus].question}}</h3><p>{{visibleStages[focus].purpose}}</p>
        </section>
      <div class="evidence" aria-live="polite"><div class="evidence-heading"><small>技术证据 · 步骤 {{focus+1}} / {{stages.length}}</small>
        <h3>{{failure&&focus===results.length?failure:detail?.title||(pending?'正在'+stages[focus].name+'…':'等待启动')}}</h3></div>
        <div v-if="detail?.link" class="block-link"><b>{{detail.link.parent?'前一区块 #'+detail.link.parent:'创世起点 #0'}}</b><span>哈希相接 →</span><b>当前区块 #{{detail.link.child}}</b></div>
        <dl v-if="detail"><template v-for="[label,value] in detail.fields" :key="label"><dt>{{label}}</dt><dd :class="{changed:label==='修改版指纹'}">{{value}}</dd></template></dl>
        <p v-else-if="mode==='idle'">可先点选下方步骤了解用途。启动后，这里会显示本步的实际核验数据。</p>
      </div>
      </div>
    </div>
    <div class="step-progress" aria-hidden="true"><i :style="{width:results.length/stages.length*100+'%'}"/></div>
    <ol class="stage-list" aria-label="节点执行步骤">
      <li v-for="(s,i) in stages" :key="s.name"><button @click="inspect(i)" :disabled="pending||(mode!=='idle'&&!results[i])"
        :aria-current="focus===i?'step':undefined"
        :class="{complete:!!results[i],selected:focus===i,failed:mode==='error'&&results.length===i}">
        <span>{{results[i]?'✓':i+1}}</span>{{s.name}}</button></li></ol>
    <footer class="node-controls"><div>
      <el-button type="primary" :icon="mode==='auto'?VideoPause:VideoPlay" :disabled="!enabled&&!active" @click="play">{{mode==='auto'?'暂停':mode==='paused'?'继续播放':mode==='idle'?'启动动态节点':'重新演示'}}</el-button>
      <el-button :icon="Right" :disabled="pending||(!enabled&&!active)" @click="step">单步执行</el-button>
      <el-button v-if="active" text @click="reset">结束</el-button></div>
      <label>停留时间<select v-model.number="delay" @change="schedule"><option :value="1000">1 秒</option><option :value="2400">2.4 秒</option><option :value="5000">5 秒</option></select></label>
    </footer>
  </section>
</template>
<style scoped>
.node-monitor{background:#fff;border:1px solid #d8e3dd;border-radius:15px;overflow:hidden;color:#173c32;box-shadow:0 3px 15px #143d2a08}.monitor-head,.node-controls{display:flex;align-items:center;justify-content:space-between;gap:14px;padding:16px 22px}.monitor-head h2{font-size:23px;margin:2px 0 0;color:#174333}.context{font-size:12px;color:#547267;margin:0}.expand{display:inline-flex;align-items:center;gap:7px;border:1px solid #cdded5;background:#f8fbf9;border-radius:7px;color:#315b4d;padding:7px 11px;cursor:pointer}
.demo-context{color:#805a20;background:#fff4df;border-radius:5px;padding:3px 7px;display:inline-block}
.node-canvas{padding:0 20px 16px;background:white;color:#224536}
.node-canvas .trace-graph{margin:10px 0 14px}.step-brief{display:grid;grid-template-columns:minmax(0,.88fr) minmax(0,1.12fr);gap:12px}
.purpose{padding:14px 17px;background:#f0f6f1;color:#234936;border:1px solid #d5e4d8;border-radius:10px}
.purpose small{font-size:12px;color:#40664d}.purpose h3{margin:6px 0;font-size:20px;color:#173e2e;line-height:1.35}
.purpose p{margin:0;line-height:1.65;font-size:14px;color:#355744}
.readout{display:flex;justify-content:space-between;align-items:center;color:#4e675b;font-size:12px;font-variant-numeric:tabular-nums}.readout i{display:inline-block;width:8px;height:8px;margin-right:7px;border-radius:50%;background:#94ad9e}.readout i.live{background:#238059;box-shadow:0 0 0 3px #daeee2}
.evidence{background:#193a32;border:1px solid #23463b;border-radius:10px;padding:12px 16px;min-height:100px}.evidence-heading small{color:#a7d2bb;font-size:12px}.evidence h3{margin:5px 0;font-size:18px;color:white}.evidence p{font-size:13px;color:#bed3c7;margin:8px 0}.evidence dl{display:grid;grid-template-columns:max-content minmax(0,1fr);gap:3px 12px;margin:6px 0 0;font-size:12px}.evidence dt{color:#a1c8b5}.evidence dd{margin:0;font-family:Consolas,monospace;color:#e3f4e8;overflow-wrap:anywhere}
.step-progress{height:2px;background:#ecf2ee}.step-progress i{display:block;height:100%;background:#318264}.stage-list{list-style:none;display:grid;grid-template-columns:repeat(8,minmax(0,1fr));padding:12px 18px 0;margin:0;gap:4px}.stage-list button{display:flex;align-items:center;justify-content:center;gap:5px;width:100%;padding:7px 2px;font:inherit;font-size:12px;color:#596e63;border:1px solid transparent;background:#f4f7f4;border-radius:5px}.stage-list button:enabled{cursor:pointer}.stage-list span{font-family:Consolas,monospace}.stage-list .complete{background:#e3f1e8;color:#286447}.stage-list .selected{border-color:#358564;color:#184d36}.stage-list .failed{border-color:#b14c35}.node-controls{flex-wrap:wrap}.node-controls label{font-size:13px;color:#516c5b}.node-controls select{margin-left:7px;border:1px solid #cbdbd0;padding:5px;border-radius:5px;background:white;color:#294d3b}.node-monitor:fullscreen{width:100%;height:100%;overflow-y:auto;border:0;padding:clamp(12px,5vh,70px) 5vw;box-sizing:border-box;border-radius:0}.node-monitor:fullscreen .evidence{min-height:14vh}.node-monitor:fullscreen .evidence dd{font-size:16px}
.block-link{display:flex;align-items:center;gap:10px;margin:10px 0}.block-link b{background:#d5ebb4;color:#214832;padding:5px 10px;border-radius:5px;font-size:13px}.block-link span{color:#baddc7;font-size:12px}.evidence dd.changed{color:#ffd49d}
@media(min-width:860px) and (min-height:600px){
.node-monitor:fullscreen{display:grid;grid-template-rows:auto minmax(min-content,1fr) 2px auto auto;padding:3vh 4vw}
.node-monitor:fullscreen .monitor-head{padding:12px 24px 18px}.node-monitor:fullscreen h2{font-size:clamp(30px,2.7vw,48px)}
.node-monitor:fullscreen .node-canvas{display:grid;grid-template-rows:auto 1fr auto;border-radius:12px;padding:20px 3vw 2.5vh}
.node-monitor:fullscreen .trace-graph{height:auto;min-height:180px}
.node-monitor:fullscreen .evidence h3,.node-monitor:fullscreen .purpose h3{font-size:clamp(20px,1.7vw,30px)}
.node-monitor:fullscreen .purpose{padding:18px 22px}.node-monitor:fullscreen .purpose p{font-size:clamp(16px,1.2vw,22px)}
.node-monitor:fullscreen .evidence{padding:15px 22px;min-height:18vh}
.node-monitor:fullscreen .stage-list button,.node-monitor:fullscreen .readout,.node-monitor:fullscreen .evidence dt{font-size:clamp(14px,1.1vw,19px)}
.node-monitor:fullscreen .evidence dd{font-size:clamp(15px,1.2vw,22px)}
}
@media(max-width:1050px){.stage-list{grid-template-columns:repeat(4,minmax(0,1fr))}}
@media(max-width:760px){.step-brief{grid-template-columns:1fr}.evidence dl{grid-template-columns:minmax(0,1fr)}}
@media(max-width:640px){.monitor-head,.node-controls,.node-canvas{padding:12px}.stage-list{padding:10px 10px 0}}
</style>
