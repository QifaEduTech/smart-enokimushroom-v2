<script setup>
import {computed,ref} from 'vue'
import {ArrowRight, Bell, Camera, Document, House, Odometer, Tickets, TrendCharts} from '@element-plus/icons-vue'
import {label,time} from '../api.mjs'
import TrendChart from './TrendChart.vue'
import DataTable from './DataTable.vue'

const props=defineProps({batch:Object,overview:Object,rows:{type:Array,default:()=>[]},metrics:Array,pending:Array,alarmColumns:Array,sampleFresh:Boolean})
const emit=defineEmits(['navigate','review'])
const selected=ref('temperature')
const metric=computed(()=>props.metrics.find(m=>m[0]===selected.value)??props.metrics[0])
const sample=computed(()=>props.overview?.latest)
const summary=computed(()=>{
  const values=props.rows.filter(r=>r.quality==='VALID'&&Number.isFinite(r[selected.value])).map(r=>r[selected.value])
  if(!values.length)return null
  return {min:Math.min(...values),max:Math.max(...values),count:values.length}
})
const readingState=computed(()=>props.sampleFresh?'实时采样':sample.value?.quality==='VALID'&&Number.isFinite(sample.value.at)&&sample.value.at<=Date.now()/1000?'历史采样':sample.value?'无有效读数':'暂无采样')
const shortcuts=[['monitor','环境监测',Odometer],['growth','生长记录',TrendCharts],['vision','视觉检测',Camera],['reports','报告档案',Document]]
function reading(key){const s=sample.value;return s?.quality==='VALID'&&Number.isFinite(s.at)&&s.at<=Date.now()/1000&&Number.isFinite(s[key])?s[key]:'—'}
</script>
<template>
  <div class="overview-board">
    <header class="board-title"><div><p class="board-kicker"><span class="section-mark"></span>当前批次</p><h1>{{batch?.room}}</h1><p class="board-subline">{{batch?.name}} <span>·</span> <code>{{batch?.code}}</code></p></div><div class="readout"><span class="state-pill" :class="{live:sampleFresh}"><i></i>{{readingState}}</span><small>{{sample?'采样时间 '+time(sample.at):'等待环境采样'}}</small></div></header>
    <div class="metric-strip" aria-label="选择趋势指标">
      <button v-for="m in metrics" :key="m[0]" class="metric-option" :class="{selected:selected===m[0]}" :aria-pressed="selected===m[0]" :style="{'--accent':m[3]}" @click="selected=m[0]">
        <span class="metric-top"><span class="metric-symbol"><el-icon><component :is="m[4]" /></el-icon></span>{{m[1]}}</span>
        <span class="reading"><b>{{reading(m[0])}}</b><small>{{m[2]}}</small></span>
      </button>
    </div>
    <div class="board-content">
      <section class="analysis surface">
        <header class="surface-head"><h2>{{metric[1]}}趋势</h2><span class="chart-key"><i :style="{background:metric[3]}"></i>{{metric[2]}}</span></header>
        <div class="range-caption">{{rows.length?`${time(rows[0].at)} — ${time(rows[rows.length-1].at)}`:'暂无采样区间'}}</div>
        <TrendChart v-if="summary" :rows="rows" :metric="metric[0]" :name="metric[1]" :unit="metric[2]" :color="metric[3]" />
        <div v-else class="blank-trend"><el-icon><TrendCharts /></el-icon><span>暂无有效{{metric[1]}}采样</span></div>
        <footer class="chart-summary"><div><small>最低值</small><strong>{{summary?.min??'—'}} <em>{{metric[2]}}</em></strong></div><div><small>最高值</small><strong>{{summary?.max??'—'}} <em>{{metric[2]}}</em></strong></div><div><small>有效样本</small><strong>{{summary?.count??0}} <em>条</em></strong></div></footer>
      </section>
      <aside class="board-side">
        <section class="batch-sheet"><header class="surface-head"><h2><el-icon><House /></el-icon> 批次信息</h2><button @click="emit('navigate','batches')" aria-label="查看菌房与批次"><el-icon><ArrowRight /></el-icon></button></header><dl><div><dt>生长阶段</dt><dd>{{batch?.stage||'—'}}</dd></div><div><dt>控制模式</dt><dd>{{label(batch?.mode)}}</dd></div><div><dt>数据来源</dt><dd>{{label(batch?.source)}}</dd></div><div><dt>批次状态</dt><dd>{{batch?.archived?'已归档':'进行中'}}</dd></div></dl></section>
        <section class="surface quick"><h2>常用操作</h2><div class="jump-grid"><button v-for="[key,name,icon] in shortcuts" :key="key" @click="emit('navigate',key)"><el-icon><component :is="icon" /></el-icon>{{name}}</button></div></section>
      </aside>
    </div>
    <section class="surface alarm-desk"><header class="surface-head"><h2><el-icon><Bell /></el-icon>待处理告警 <span class="alarm-count">{{pending.length}}</span></h2><el-button text @click="emit('navigate','alarms')">查看全部 <el-icon><ArrowRight /></el-icon></el-button></header><DataTable v-if="pending.length" :rows="pending" :columns="alarmColumns" :search="false"><template #actions="{row}"><el-button link type="primary" @click="emit('review',row)">处理</el-button></template></DataTable><p v-else class="no-alarms"><el-icon><Tickets /></el-icon> 当前批次没有待处理告警</p></section>
  </div>
</template>
<style scoped>
.overview-board{--ink:#152f28;--fine:#dce6e0;--sub:#546c60;color:var(--ink);display:grid;gap:18px}.board-title,.surface-head,.metric-top,.chart-key,.state-pill,.board-kicker,.no-alarms,.jump-grid button,.surface-head h2{display:flex;align-items:center}.board-title,.surface-head{justify-content:space-between;gap:16px}.board-title{align-items:flex-end;padding:2px 0 4px}.board-title h1{margin:0;font-size:clamp(25px,2.4vw,36px);line-height:1.22;letter-spacing:-.04em;color:var(--ink)}.board-kicker{gap:7px;font-size:12px;font-weight:650;color:#486257;margin:0 0 8px}.section-mark{width:17px;height:3px;border-radius:2px;background:#427f63}.board-subline{margin:8px 0 0;color:var(--sub);font-size:13px;overflow-wrap:anywhere}.board-subline span{padding:0 4px}.board-subline code{font:12px ui-monospace,Consolas,monospace}.readout{display:grid;justify-items:end;gap:7px;text-align:right}.readout small,.range-caption,.chart-key{color:var(--sub);font-size:12px}.state-pill{gap:7px;padding:5px 10px;border-radius:20px;background:#eeeae0;color:#786638;font-size:12px;font-weight:600}.state-pill i,.chart-key i{width:7px;height:7px;border-radius:50%;background:currentColor}.state-pill.live{background:#dceee3;color:#276248}.metric-strip{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px}.metric-option,.surface,.batch-sheet{border:1px solid var(--fine);border-radius:16px;background:#fff;box-shadow:0 3px 12px #17362605}.metric-option{position:relative;padding:16px 18px;text-align:left;cursor:pointer;font:inherit;color:var(--ink);transition:background .15s,border-color .15s}.metric-option:hover{border-color:#92b3a0}.metric-option.selected{background:#edf6ef;border-color:#83aa92;box-shadow:inset 0 0 0 1px #83aa9233}.metric-option.selected:after{content:'';position:absolute;top:18px;right:16px;width:7px;height:7px;border-radius:50%;background:#398462}.metric-top{gap:8px;font-size:13px;font-weight:600}.metric-symbol{display:grid;place-items:center;width:29px;height:29px;color:var(--accent);background:color-mix(in srgb,var(--accent) 12%,white);border-radius:9px;font-size:17px}.reading{display:flex;align-items:baseline;gap:6px;margin-top:10px}.reading b{font:650 clamp(26px,2.4vw,37px)/1.12 'Segoe UI',sans-serif;font-variant-numeric:tabular-nums;letter-spacing:-1.2px}.reading small,.chart-summary em{font-size:12px;color:var(--sub);font-style:normal}.board-content{display:grid;grid-template-columns:minmax(0,2.25fr) minmax(230px,1fr);gap:16px;align-items:stretch}.board-side{display:grid;gap:14px}.surface,.batch-sheet{min-width:0;padding:20px}.surface h2,.batch-sheet h2{font-size:16px;font-weight:650;margin:0;color:inherit}.surface-head h2{gap:8px}.surface-head h2 .el-icon{font-size:17px}.chart-key{gap:6px}.range-caption{margin-top:6px}.analysis{display:flex;flex-direction:column}.analysis :deep(.trend-chart),.blank-trend{flex:1 1 210px;min-height:175px}.blank-trend{display:grid;place-content:center;justify-items:center;gap:9px;color:#697e73;font-size:13px}.blank-trend .el-icon{font-size:25px}.chart-summary{display:grid;grid-template-columns:repeat(3,1fr);border-top:1px solid var(--fine);padding-top:13px}.chart-summary div+div{padding-left:20px;border-left:1px solid var(--fine)}.chart-summary small,.chart-summary strong{display:block}.chart-summary small{font-size:12px;color:var(--sub)}.chart-summary strong{margin-top:5px;font-size:17px;font-variant-numeric:tabular-nums}.chart-summary em{font-weight:400}.batch-sheet{background:#1c4236;color:#f3f8f4;border-color:#1c4236}.batch-sheet button{background:#ffffff14;border:0;color:#fff;border-radius:8px;display:grid;place-items:center;cursor:pointer;width:30px;height:30px}.batch-sheet dl{margin:14px 0 0;display:grid;gap:9px}.batch-sheet dl div{display:flex;justify-content:space-between;gap:12px;align-items:baseline}.batch-sheet dt{color:#b9cec1;font-size:12px}.batch-sheet dd{font-size:13px;font-weight:600;margin:0;overflow-wrap:anywhere}.quick h2{margin-bottom:12px}.jump-grid{display:grid;grid-template-columns:1fr 1fr;gap:7px}.jump-grid button{font:inherit;font-size:12px;justify-content:center;gap:7px;border:1px solid #e2eae4;border-radius:9px;color:#375b49;background:#f6f9f6;padding:9px 3px;cursor:pointer}.jump-grid button:hover{background:#e8f2eb}.jump-grid .el-icon{font-size:15px}.alarm-desk .surface-head{margin-bottom:12px}.alarm-count{font-size:11px;color:#4a6c5a;background:#edf3ed;border-radius:6px;padding:2px 7px}.no-alarms{margin:0;gap:8px;padding:14px 0 0;border-top:1px solid var(--fine);font-size:13px;color:var(--sub)}
@media(max-width:1050px){.board-content{grid-template-columns:minmax(0,1.8fr) minmax(215px,1fr)}.surface,.batch-sheet{padding:16px}.metric-option{padding:13px}.overview-board{gap:14px}}
@media(max-width:800px){.board-content{grid-template-columns:minmax(0,1fr)}.board-side{grid-template-columns:1fr 1fr}.board-title{align-items:flex-start}.metric-strip{gap:8px}.metric-option.selected:after{top:10px;right:10px;width:5px;height:5px}}
@media(max-width:600px){.board-title{display:grid;gap:9px}.readout{display:flex;align-items:center;gap:8px;text-align:left}.metric-strip{grid-template-columns:1fr 1fr}.board-side{grid-template-columns:1fr}.metric-option{padding:12px}.board-subline{line-height:1.6}.chart-summary div+div{padding-left:10px}}
</style>
