<script setup>
import {onMounted,onBeforeUnmount,watch,ref} from 'vue'
import * as echarts from 'echarts/core'
import {LineChart} from 'echarts/charts'
import {GridComponent,TooltipComponent} from 'echarts/components'
import {CanvasRenderer} from 'echarts/renderers'
echarts.use([LineChart,GridComponent,TooltipComponent,CanvasRenderer])
const props=defineProps({rows:Array,metric:String,name:String,unit:String,color:{default:'#24765c'}})
const root=ref();let chart,observer
function draw(){if(!chart)return;chart.setOption({animation:false,grid:{top:24,right:22,bottom:30,left:52},tooltip:{trigger:'axis'},xAxis:{type:'category',boundaryGap:false,data:props.rows.map(r=>new Date(r.at*1000).toLocaleTimeString('zh-CN',{hour12:false})),axisLine:{lineStyle:{color:'#dce4e0'}},axisLabel:{color:'#87928d'}},yAxis:{type:'value',scale:true,splitLine:{lineStyle:{color:'#eef2ef'}},axisLabel:{color:'#87928d'}},series:[{name:props.name,type:'line',showSymbol:props.rows.filter(r=>r.quality==='VALID'&&Number.isFinite(r[props.metric])).length===1,symbolSize:7,smooth:false,connectNulls:false,lineStyle:{width:2,color:props.color},itemStyle:{color:props.color},areaStyle:{color:props.color,opacity:.06},data:props.rows.map(r=>r.quality==='VALID'?r[props.metric]??null:null)}]},true)}
onMounted(()=>{chart=echarts.init(root.value);observer=new ResizeObserver(()=>chart.resize());observer.observe(root.value);draw()})
watch(()=>[props.rows,props.metric],draw)
onBeforeUnmount(()=>{observer?.disconnect();chart?.dispose()})
</script>
<template><div ref="root" class="trend-chart" role="img" :aria-label="`${name}近期采样曲线，单位${unit}`" /></template>
