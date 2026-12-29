<script setup>
import {computed,reactive,ref,onMounted,onBeforeUnmount} from 'vue'
import {ElMessage,ElMessageBox} from 'element-plus'
import {display,label,time} from '../api.mjs'

const props=defineProps({api:{type:Function,required:true},isAdmin:Boolean})
const orgs=ref([]),rooms=ref([]),devices=ref([]),batches=ref([])
const busy=ref(false),error=ref('')
const showArchived=ref(false)
const dialog=reactive({open:false,title:'',kind:'',form:{}})
const secret=ref(null),diag=ref(null)
const snaps=reactive({}),snapKeys={}
const orgName=id=>orgs.value.find(o=>o.id===id)?.name||display(id)
const deviceTypes=[['controller','控制器'],['camera','摄像头'],['sensor','传感器'],['actuator','执行器']]
const roomOptions=computed(()=>rooms.value.filter(r=>!dialog.form.org_id||r.org_id===dialog.form.org_id))
const visibleDevices=computed(()=>showArchived.value?devices.value:devices.value.filter(d=>!d.archived))
const visibleCameras=computed(()=>visibleDevices.value.filter(d=>d.type==='camera'))
let alive=true

async function refresh(){
  busy.value=true;error.value=''
  try{
    const [o,r,d]=await Promise.all([props.api('/orgs'),props.api('/rooms'),props.api('/devices?include_archived=true')])
    if(!alive)return
    orgs.value=o;rooms.value=r;devices.value=d
    await loadSnaps()
  }catch(e){if(alive&&e.name!=='AbortError')error.value=e.message}
  finally{if(alive)busy.value=false}
}
async function loadSnaps(){
  for(const d of visibleCameras.value){
    const latest=d.camera?.latest,key=latest?`${d.device_id}:${latest.at}`:''
    if(!latest){continue}
    if(snapKeys[d.device_id]===key)continue
    try{
      const blob=await props.api(`/cameras/${d.device_id}/preview`,{blob:true})
      if(!alive)return
      if(snaps[d.device_id])URL.revokeObjectURL(snaps[d.device_id])
      snaps[d.device_id]=URL.createObjectURL(blob);snapKeys[d.device_id]=key
    }catch{}
  }
}
function openForm(kind,title,form){Object.assign(dialog,{open:true,title,kind,form:{...form}})}
function closeForm(){dialog.open=false}
function orgForm(row){openForm(row?'org-edit':'org-create',row?'编辑组织':'新建组织',row?{id:row.id,name:row.name,note:row.note||''}:{code:'',name:'',note:''})}
function roomForm(row){openForm(row?'room-edit':'room-create',row?'编辑菌房':'新建菌房',row?{id:row.id,name:row.name,org_id:row.org_id,note:row.note||''}:{code:'',name:'',org_id:orgs.value[0]?.id??null,note:''})}
function deviceForm(row){openForm(row?'device-edit':'device-create',row?'编辑设备':'登记设备',row?{device_id:row.device_id,name:row.name,org_id:row.org_id,room_id:row.room_id}:{code:'',name:'',type:'controller',org_id:orgs.value[0]?.id??null,room_id:null})}
function cameraForm(){openForm('camera-create','登记摄像头',{code:'',name:'',org_id:orgs.value[0]?.id??null,room_id:null,interval_s:1})}
async function submitForm(){
  const f=dialog.form
  try{
    if(dialog.kind==='org-create')await props.api('/orgs',{method:'POST',body:{code:f.code.trim(),name:f.name.trim(),note:f.note}})
    else if(dialog.kind==='org-edit')await props.api(`/orgs/${f.id}`,{method:'PATCH',body:{name:f.name.trim(),note:f.note}})
    else if(dialog.kind==='room-create')await props.api('/rooms',{method:'POST',body:{code:f.code.trim(),name:f.name.trim(),org_id:f.org_id,note:f.note}})
    else if(dialog.kind==='room-edit')await props.api(`/rooms/${f.id}`,{method:'PATCH',body:{name:f.name.trim(),org_id:f.org_id,note:f.note}})
    else if(dialog.kind==='device-create')await props.api('/devices',{method:'POST',body:{code:f.code.trim(),name:f.name.trim(),type:f.type,org_id:f.org_id,room_id:f.room_id}}).then(r=>{closeForm();showSecret(`设备 ${r.device_id} 登记成功`,r.secret,'设备凭据仅登记时完整返回一次，请立即保存到终端配置。');return null})
    else if(dialog.kind==='camera-create')await props.api('/cameras',{method:'POST',body:{code:f.code.trim(),name:f.name.trim(),org_id:f.org_id,room_id:f.room_id,interval_s:f.interval_s}}).then(r=>{closeForm();showSecret(`摄像头 ${r.device_id} 登记成功`,r.secret,'摄像头凭据仅登记时完整返回一次，用于终端推送快照。');return null})
    else if(dialog.kind==='device-edit')await props.api(`/devices/${f.device_id}`,{method:'PATCH',body:{name:f.name.trim(),org_id:f.org_id,room_id:f.room_id}})
    if(dialog.open)closeForm()
    ElMessage.success('操作完成');await refresh()
  }catch(e){ElMessage.error(e.message)}
}
function requireAdmin(){if(!props.isAdmin)ElMessage.warning('该操作仅管理员可执行')}
async function guard(action){
  if(!props.isAdmin){requireAdmin();return}
  try{await action()}catch(e){if(e!=='cancel'&&e?.message)ElMessage.error(e.message)}
}
function bindDevice(row){
  guard(async()=>{
    const list=await props.api('/batches');if(!alive)return
    batches.value=list
    Object.assign(dialog,{open:true,kind:'bind',title:`绑定设备 ${row.device_id}`,form:{device_id:row.device_id,batch_id:row.batch_id??null,current:row.batch_code||''}})
  })
}
async function submitBind(){
  const f=dialog.form
  if(!f.batch_id){ElMessage.warning('请选择要绑定的批次');return}
  try{await props.api(`/devices/${f.device_id}/bind`,{method:'POST',body:{batch_id:f.batch_id}});closeForm();ElMessage.success('设备已绑定批次');await refresh()}
  catch(e){ElMessage.error(e.message)}
}
function unbindDevice(row){
  guard(async()=>{
    await ElMessageBox.confirm(`解绑后设备将不再归属批次 ${row.batch_code||''}。`,'解绑设备',{type:'warning'})
    await props.api(`/devices/${row.device_id}/unbind`,{method:'POST'})
    ElMessage.success('设备已解绑');await refresh()
  })
}
function rotateSecret(row){
  guard(async()=>{
    await ElMessageBox.confirm(`轮换后 ${row.device_id} 的旧凭据立即失效，终端需更新配置。`,'轮换密钥',{type:'warning'})
    const r=await props.api(`/devices/${row.device_id}/secret`,{method:'POST'})
    showSecret(`设备 ${r.device_id} 新密钥`,r.secret,'旧凭据已立即失效，请同步更新终端配置。')
    await refresh()
  })
}
async function showDiagnostics(row){
  try{const r=await props.api(`/devices/${row.device_id}/diagnostics`);if(alive)diag.value=r}
  catch(e){ElMessage.error(e.message)}
}
function showSecret(title,value,warning){secret.value={title,value,warning}}
function closeSecret(){secret.value=null}
function onlineText(row){return row.online?'在线':row.recently_seen?'最近在线':'离线'}
function onlineType(row){return row.online?'success':row.recently_seen?'warning':'info'}
async function toggleOrg(row){
  guard(async()=>{
    await ElMessageBox.confirm(row.archived?'恢复该组织后可重新分配菌房与设备。':'归档组织不会删除历史记录，但组织将退出分配列表。',row.archived?'恢复组织':'归档组织',{type:'warning'})
    await props.api(`/orgs/${row.id}`,{method:'PATCH',body:{archived:!row.archived}})
    ElMessage.success('操作完成');await refresh()
  })
}
function toggleDevice(row){
  guard(async()=>{
    await ElMessageBox.confirm(row.archived?'恢复设备后可重新绑定批次并出现在分配列表。':'归档设备不会删除历史遥测与命令记录，但设备将退出绑定与分配列表；已绑定批次须先解绑。',row.archived?'恢复设备':'归档设备',{type:'warning'})
    await props.api(`/devices/${row.device_id}`,{method:'PATCH',body:{archived:!row.archived}})
    ElMessage.success('操作完成');await refresh()
  })
}
onMounted(refresh)
onBeforeUnmount(()=>{alive=false;for(const k of Object.keys(snaps)){URL.revokeObjectURL(snaps[k]);delete snaps[k]}})
</script>
<template>
<el-alert v-if="error" :title="error" type="error" show-icon :closable="false" class="page-alert"><el-button text @click="refresh">重试</el-button></el-alert>
<el-alert v-if="!isAdmin" title="查看不需要管理员；新建、编辑、绑定与密钥操作仅管理员账号可用" type="info" :closable="false" class="page-alert" />
<div class="registry-grid" v-loading="busy">
  <section class="panel">
    <div class="section-heading"><h2>组织 <el-tag effect="plain" size="small">{{orgs.length}}</el-tag></h2><el-button v-if="isAdmin" type="primary" size="small" @click="orgForm()">新建组织</el-button></div>
    <el-table :data="orgs" empty-text="暂无组织" size="small">
      <el-table-column prop="code" label="编号" min-width="90" show-overflow-tooltip />
      <el-table-column prop="name" label="名称" min-width="110" show-overflow-tooltip />
      <el-table-column label="菌房/设备" width="90"><template #default="{row}">{{row.rooms}} / {{row.devices}}</template></el-table-column>
      <el-table-column label="状态" width="70"><template #default="{row}"><el-tag v-if="row.archived" type="info" size="small" effect="plain">已归档</el-tag><el-tag v-else type="success" size="small" effect="plain">启用</el-tag></template></el-table-column>
      <el-table-column v-if="isAdmin" label="操作" width="120" fixed="right"><template #default="{row}"><el-button link type="primary" size="small" @click="orgForm(row)">编辑</el-button><el-button link size="small" :type="row.archived?'success':'danger'" @click="toggleOrg(row)">{{row.archived?'恢复':'归档'}}</el-button></template></el-table-column>
    </el-table>
  </section>
  <section class="panel">
    <div class="section-heading"><h2>菌房 <el-tag effect="plain" size="small">{{rooms.length}}</el-tag></h2><el-button v-if="isAdmin" type="primary" size="small" @click="roomForm()">新建菌房</el-button></div>
    <el-table :data="rooms" empty-text="暂无菌房" size="small">
      <el-table-column prop="code" label="编号" min-width="90" show-overflow-tooltip />
      <el-table-column prop="name" label="名称" min-width="110" show-overflow-tooltip />
      <el-table-column label="所属组织" min-width="100" show-overflow-tooltip><template #default="{row}">{{orgName(row.org_id)}}</template></el-table-column>
      <el-table-column v-if="isAdmin" label="操作" width="70" fixed="right"><template #default="{row}"><el-button link type="primary" size="small" @click="roomForm(row)">编辑</el-button></template></el-table-column>
    </el-table>
  </section>
  <section class="panel">
    <div class="section-heading"><h2>设备台账 <el-tag effect="plain" size="small">{{visibleDevices.length}}</el-tag></h2><div><el-checkbox v-model="showArchived" size="small">显示已归档</el-checkbox><el-button v-if="isAdmin" size="small" @click="cameraForm">登记摄像头</el-button><el-button v-if="isAdmin" type="primary" size="small" @click="deviceForm()">登记设备</el-button></div></div>
    <el-table :data="visibleDevices" empty-text="暂无设备" size="small">
      <el-table-column label="设备" min-width="150" show-overflow-tooltip><template #default="{row}"><div class="device-cell"><strong>{{row.device_id}}</strong><small>{{row.name||label(row.type)}} · {{label(row.type)}}</small></div></template></el-table-column>
      <el-table-column label="在线" width="86"><template #default="{row}"><el-tag v-if="row.archived" type="info" size="small" effect="plain">已归档</el-tag><el-tag v-else :type="onlineType(row)" size="small" effect="plain">{{onlineText(row)}}</el-tag></template></el-table-column>
      <el-table-column label="菌房" min-width="90" show-overflow-tooltip><template #default="{row}">{{row.room_name||'—'}}</template></el-table-column>
      <el-table-column label="绑定批次" min-width="90" show-overflow-tooltip><template #default="{row}">{{row.batch_code||'—'}}</template></el-table-column>
      <el-table-column label="操作" width="210" fixed="right"><template #default="{row}">
        <el-button link type="primary" size="small" @click="showDiagnostics(row)">诊断</el-button>
        <template v-if="isAdmin">
          <el-button link size="small" @click="deviceForm(row)">编辑</el-button>
          <el-button v-if="!row.archived&&row.type!=='camera'" link type="primary" size="small" @click="bindDevice(row)">绑定</el-button>
          <el-button v-if="row.batch_id" link type="warning" size="small" @click="unbindDevice(row)">解绑</el-button>
          <el-button v-if="!row.archived" link type="danger" size="small" @click="rotateSecret(row)">密钥</el-button>
          <el-button link size="small" :type="row.archived?'success':'danger'" @click="toggleDevice(row)">{{row.archived?'恢复':'归档'}}</el-button>
        </template>
      </template></el-table-column>
    </el-table>
    <div v-if="visibleCameras.length" class="camera-strip">
      <h3>摄像头快照</h3>
      <div class="camera-grid">
        <figure v-for="c in visibleCameras" :key="c.device_id" class="camera-card">
          <img v-if="snaps[c.device_id]" :src="snaps[c.device_id]" class="camera-thumb" :alt="`摄像头 ${c.device_id} 最新快照`" />
          <div v-else class="camera-thumb camera-empty">暂无快照<br /><small>等待终端推送</small></div>
          <figcaption><strong>{{c.device_id}}</strong><span class="muted">{{c.camera?.latest?time(c.camera.latest.at):'尚未推送'}} · {{c.room_name||orgName(c.org_id)}}</span></figcaption>
        </figure>
      </div>
    </div>
  </section>
</div>
<el-dialog v-model="dialog.open" :title="dialog.title" width="520px" :close-on-click-modal="false" destroy-on-close>
  <el-form v-if="dialog.kind!=='bind'" label-position="top" @submit.prevent="submitForm">
    <el-form-item v-if="['org-create','room-create','device-create','camera-create'].includes(dialog.kind)" label="编号" required><el-input v-model="dialog.form.code" placeholder="字母、数字、下划线或中划线" /></el-form-item>
    <el-form-item label="名称" :required="dialog.kind==='org-create'||dialog.kind==='room-create'"><el-input v-model="dialog.form.name" /></el-form-item>
    <el-form-item v-if="['device-create','device-edit','camera-create'].includes(dialog.kind)" label="设备类型"><el-select v-model="dialog.form.type" disabled style="width:100%"><el-option v-for="t in deviceTypes" :key="t[0]" :value="t[0]" :label="t[1]" /></el-select></el-form-item>
    <el-form-item v-if="['device-create','device-edit','camera-create'].includes(dialog.kind)" label="推送间隔（秒）" :required="dialog.kind==='camera-create'"><el-input-number v-if="dialog.kind==='camera-create'" v-model="dialog.form.interval_s" :min="1" :max="60" style="width:100%" /></el-form-item>
    <el-form-item v-if="dialog.kind!=='org-create'&&dialog.kind!=='org-edit'" label="所属组织" :required="['room-create'].includes(dialog.kind)"><el-select v-model="dialog.form.org_id" clearable style="width:100%"><el-option v-for="o in orgs.filter(o=>!o.archived)" :key="o.id" :value="o.id" :label="`${o.code} · ${o.name}`" /></el-select></el-form-item>
    <el-form-item v-if="['room-create','room-edit','device-create','device-edit','camera-create'].includes(dialog.kind)" label="所属菌房"><el-select v-model="dialog.form.room_id" clearable style="width:100%"><el-option v-for="r in roomOptions.filter(r=>!r.archived)" :key="r.id" :value="r.id" :label="`${r.code} · ${r.name}`" /></el-select></el-form-item>
    <el-form-item v-if="['org-create','org-edit','room-create','room-edit'].includes(dialog.kind)" label="说明"><el-input v-model="dialog.form.note" type="textarea" :rows="2" /></el-form-item>
    <div class="dialog-actions"><el-button @click="closeForm">取消</el-button><el-button type="primary" native-type="submit">保存</el-button></div>
  </el-form>
  <div v-else>
    <p class="muted">当前绑定批次：{{dialog.form.current||'未绑定'}}</p>
    <el-form label-position="top" @submit.prevent="submitBind">
      <el-form-item label="选择来源批次" required><el-select v-model="dialog.form.batch_id" filterable style="width:100%" placeholder="选择要绑定数据来源的批次"><el-option v-for="b in batches.filter(b=>!b.archived)" :key="b.id" :value="b.id" :label="`${b.code} · ${b.name}（${b.room}）`" /></el-select></el-form-item>
      <div class="dialog-actions"><el-button @click="closeForm">取消</el-button><el-button type="primary" native-type="submit">绑定</el-button></div>
    </el-form>
  </div>
</el-dialog>
<el-dialog :model-value="!!secret" :title="secret?.title" width="520px" @close="closeSecret">
  <el-alert :title="secret?.warning" type="warning" show-icon :closable="false" />
  <p class="secret-value">{{secret?.value}}</p>
  <p class="muted">请立即复制保存。关闭本弹窗后系统不再显示该凭据，也不提供查询。</p>
  <div class="dialog-actions"><el-button type="primary" @click="closeSecret">我已保存</el-button></div>
</el-dialog>
<el-dialog :model-value="!!diag" title="设备诊断" width="560px" @close="diag=null">
  <template v-if="diag">
    <div class="diag-head"><strong>{{diag.device?.device_id}}</strong><el-tag :type="diag.status==='normal'?'success':diag.status==='offline'?'info':'warning'" effect="plain">{{label(diag.status)}}</el-tag></div>
    <p class="muted">{{diag.reason}}</p>
    <el-descriptions :column="2" border size="small" class="space-top">
      <el-descriptions-item label="最近心跳">{{diag.last_seen?time(diag.last_seen):'—'}}</el-descriptions-item>
      <el-descriptions-item label="待回执命令">{{diag.pending_commands?.length??0}} 条</el-descriptions-item>
      <el-descriptions-item label="近期超时">{{diag.recent_timeouts?.length??0}} 条</el-descriptions-item>
      <el-descriptions-item label="绑定批次">{{diag.device?.batch_code||'未绑定'}}</el-descriptions-item>
    </el-descriptions>
    <el-table v-if="diag.pending_commands?.length" :data="diag.pending_commands" size="small" class="space-top"><el-table-column label="待执行命令"><template #default="{row}">{{row.device}} · {{row.action}} · {{JSON.stringify(row.params)}}</template></el-table-column></el-table>
    <p class="muted space-top">{{diag.note}}</p>
  </template>
</el-dialog>
</template>
<style scoped>
.device-cell{display:flex;flex-direction:column;line-height:1.4}
.device-cell small{color:#8a9791;font-size:11px}
.camera-strip{margin-top:18px;border-top:1px solid #edf1ef;padding-top:14px}
.camera-card{margin:0}
.camera-card figcaption{display:flex;justify-content:space-between;gap:8px;font-size:12px;margin-top:6px}
.camera-card figcaption strong{color:#253430}
.camera-empty{display:flex;flex-direction:column;align-items:center;justify-content:center;color:#9fb0a8;font-size:13px;text-align:center}
.camera-empty small{font-size:11px}
.diag-head{display:flex;align-items:center;gap:10px}
.secret-value{font-family:ui-monospace,Consolas,monospace;background:#f5f8f6;border:1px solid #dce4e1;border-radius:7px;padding:12px 14px;margin:14px 0 8px;overflow-wrap:anywhere;font-size:14px}
</style>
