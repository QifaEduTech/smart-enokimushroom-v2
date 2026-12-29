<script setup>
import {computed,reactive,ref,onMounted} from 'vue'
import {ElMessage,ElMessageBox} from 'element-plus'
import {display,label} from '../api.mjs'

const props=defineProps({api:{type:Function,required:true},isAdmin:Boolean,user:Object})
const users=ref([]),orgs=ref([])
const busy=ref(false),error=ref('')
const dialog=reactive({open:false,kind:'',form:{}})
const canManage=computed(()=>props.isAdmin)
const orgLabel=row=>row.org_name||'全局'
async function refresh(){
  if(!canManage.value)return
  busy.value=true;error.value=''
  try{
    const [u,o]=await Promise.all([props.api('/users'),props.api('/orgs')])
    users.value=u;orgs.value=o
  }catch(e){if(e.name!=='AbortError')error.value=e.message}
  finally{busy.value=false}
}
function openForm(kind,row){
  if(kind!=='create'&&!row)return
  const forms={
    create:()=>({username:'',password:'',role:'operator',org_id:orgs.value[0]?.id??null,display_name:''}),
    edit:()=>({id:row.id,username:row.username,role:row.role,org_id:row.org_id,display_name:row.display_name||''}),
    password:()=>({id:row.id,username:row.username,password:''}),
  }
  Object.assign(dialog,{open:true,kind,form:forms[kind]()})
}
function closeForm(){dialog.open=false}
async function submitForm(){
  const f=dialog.form
  try{
    if(dialog.kind==='create'){
      if(!f.username.trim()){ElMessage.warning('请填写用户名');return}
      if((f.password||'').length<10){ElMessage.warning('初始密码至少10位');return}
      await props.api('/users',{method:'POST',body:{username:f.username.trim(),password:f.password,role:f.role,org_id:f.org_id,display_name:f.display_name||null}})
    }else if(dialog.kind==='edit'){
      await props.api(`/users/${f.id}`,{method:'PATCH',body:{role:f.role,org_id:f.org_id,display_name:f.display_name||null}})
    }else{
      if((f.password||'').length<10){ElMessage.warning('新密码至少10位');return}
      await props.api(`/users/${f.id}/password`,{method:'POST',body:{password:f.password}})
    }
    closeForm();ElMessage.success('操作完成');await refresh()
  }catch(e){ElMessage.error(e.message)}
}
async function setStatus(row,disable){
  try{
    await ElMessageBox.confirm(`${disable?'停用':'启用'}后该账号${disable?'将无法登录系统':'可重新登录系统'}。`,`${disable?'停用':'启用'}用户 ${row.username}`,{type:'warning'})
    await props.api(`/users/${row.id}/${disable?'disable':'enable'}`,{method:'POST'})
    ElMessage.success('操作完成');await refresh()
  }catch(e){if(e!=='cancel'&&e?.message)ElMessage.error(e.message)}
}
const roleTag=role=>role==='admin'?'danger':role==='operator'?'warning':'info'
onMounted(refresh)
</script>
<template>
<el-alert v-if="!isAdmin" title="用户与权限管理仅管理员账号可见、可操作" type="info" :closable="false" class="page-alert" />
<template v-else>
  <el-alert v-if="error" :title="error" type="error" show-icon :closable="false" class="page-alert"><el-button text @click="refresh">重试</el-button></el-alert>
  <section class="panel" v-loading="busy">
    <div class="section-heading"><h2>用户账号 <el-tag effect="plain" size="small">{{users.length}}</el-tag></h2><el-button type="primary" @click="openForm('create')">新建用户</el-button></div>
    <p class="muted">角色：管理员可管理平台全部配置；操作员可下发控制与复核；只读仅查看。口令至少10位。</p>
    <el-table :data="users" empty-text="暂无用户">
      <el-table-column prop="username" label="用户名" min-width="120" show-overflow-tooltip />
      <el-table-column label="角色" width="100"><template #default="{row}"><el-tag :type="roleTag(row.role)" effect="plain">{{label(row.role)}}</el-tag></template></el-table-column>
      <el-table-column label="组织" min-width="130" show-overflow-tooltip><template #default="{row}">{{orgLabel(row)}}</template></el-table-column>
      <el-table-column label="显示名" min-width="120" show-overflow-tooltip><template #default="{row}">{{display(row.display_name)}}</template></el-table-column>
      <el-table-column label="状态" width="90"><template #default="{row}"><el-tag :type="row.disabled?'danger':'success'" effect="plain">{{row.disabled?'已停用':'正常'}}</el-tag></template></el-table-column>
      <el-table-column label="操作" width="240" fixed="right"><template #default="{row}">
        <el-button link type="primary" @click="openForm('edit',row)">编辑</el-button>
        <el-button link @click="openForm('password',row)">重置密码</el-button>
        <el-button v-if="row.id!==user?.id" link :type="row.disabled?'success':'danger'" @click="setStatus(row,!row.disabled)">{{row.disabled?'启用':'停用'}}</el-button>
        <span v-else class="muted">当前账号</span>
      </template></el-table-column>
    </el-table>
  </section>
  <el-dialog v-model="dialog.open" :title="dialog.kind==='create'?'新建用户':dialog.kind==='edit'?'编辑用户':`重置密码 ${dialog.form.username||''}`" width="520px" :close-on-click-modal="false" destroy-on-close>
    <el-form label-position="top" @submit.prevent="submitForm">
      <el-form-item v-if="dialog.kind==='create'" label="用户名" required><el-input v-model="dialog.form.username" placeholder="字母、数字、下划线或中划线" autocomplete="off" /></el-form-item>
      <el-form-item v-if="['create','password'].includes(dialog.kind)" label="口令（至少10位）" required><el-input v-model="dialog.form.password" type="password" show-password autocomplete="new-password" /></el-form-item>
      <el-form-item v-if="['create','edit'].includes(dialog.kind)" label="角色" required><el-select v-model="dialog.form.role" style="width:100%"><el-option label="管理员" value="admin" /><el-option label="操作员" value="operator" /><el-option label="只读" value="viewer" /></el-select></el-form-item>
      <el-form-item v-if="['create','edit'].includes(dialog.kind)" label="所属组织"><el-select v-model="dialog.form.org_id" clearable placeholder="不选择则为全局账号" style="width:100%"><el-option v-for="o in orgs" :key="o.id" :value="o.id" :label="`${o.code} · ${o.name}`" /></el-select></el-form-item>
      <el-form-item v-if="['create','edit'].includes(dialog.kind)" label="显示名"><el-input v-model="dialog.form.display_name" placeholder="报告中展示的姓名" /></el-form-item>
      <div class="dialog-actions"><el-button @click="closeForm">取消</el-button><el-button type="primary" native-type="submit">保存</el-button></div>
    </el-form>
  </el-dialog>
</template>
</template>
<style scoped>
.muted{margin-bottom:10px}
</style>
