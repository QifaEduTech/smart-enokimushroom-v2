<script setup>
import {computed,ref,watch} from 'vue'
import {display,time,label} from '../api.mjs'
const props=defineProps({rows:{type:Array,default:()=>[]},columns:{type:Array,required:true},search:{type:Boolean,default:true}})
const query=ref(''),page=ref(1)
const filtered=computed(()=>props.rows.filter(r=>JSON.stringify(r).toLowerCase().includes(query.value.toLowerCase())))
const visible=computed(()=>filtered.value.slice((page.value-1)*10,page.value*10))
watch(query,()=>page.value=1)
watch(()=>props.rows,()=>{page.value=Math.min(page.value,Math.max(1,Math.ceil(filtered.value.length/10)))})
const value=(row,c)=>c[2]==='time'?time(row[c[0]]):c[2]==='tag'?label(row[c[0]]):display(row[c[0]])
</script>
<template>
  <div class="table-tools" v-if="search"><span class="muted">已加载 {{ rows.length }} 条记录</span><el-input v-model="query" placeholder="搜索已加载记录" clearable aria-label="搜索已加载记录" style="width:240px" /></div>
  <el-table :data="visible" empty-text="暂无记录" stripe style="width:100%">
    <el-table-column v-for="c in columns" :key="c[0]" :prop="c[0]" :label="c[1]" :min-width="c[3]||110" show-overflow-tooltip><template #default="{row}"><el-tag v-if="c[2]==='tag'" effect="plain" :type="['failed','HIGH','open'].includes(row[c[0]])?'danger':['succeeded','closed','resolved'].includes(row[c[0]])?'success':'info'">{{value(row,c)}}</el-tag><span v-else>{{value(row,c)}}</span></template></el-table-column>
    <el-table-column v-if="$slots.actions" label="操作" min-width="150" fixed="right"><template #default="{row}"><slot name="actions" :row="row" /></template></el-table-column>
  </el-table>
  <el-pagination v-if="filtered.length>10" v-model:current-page="page" :page-size="10" :total="filtered.length" layout="prev,pager,next,total" class="pagination" />
</template>
