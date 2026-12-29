<script setup>
import { onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'

const props = defineProps({api:{type:Function,required:true}})
const form = reactive({})
const status = ref(null)
const dashboard = ref('')
const ready = ref(false)
const busy = ref(false)
const error = ref('')

function apply(data) {
  const {mqtt,emqx_password_configured,...values} = data
  Object.assign(form,values,{emqx_password:''})
  status.value = mqtt
  dashboard.value = values.emqx_dashboard_url
  ready.value = true
}

async function request({save=false,refresh=false} = {}) {
  busy.value = true
  error.value = ''
  try {
    const {emqx_password,...values} = form
    const data = await props.api('/hardware/settings',save
      ? {method:'PUT',body:emqx_password ? {...values,emqx_password} : values}
      : {})
    if (refresh) status.value = data.mqtt
    else apply(data)
    if (save) ElMessage.success(data.mqtt.restart_required ? '已保存，重启平台后应用 MQTT 配置' : '配置已保存')
  } catch (failure) {
    error.value = failure.message
  } finally {
    busy.value = false
  }
}

onMounted(() => request())
</script>

<template>
  <section class="panel" v-loading="busy">
    <div class="section-heading">
      <h2>EMQX 与照片接收</h2>
      <div class="button-row">
        <el-button v-if="dashboard" tag="a" :href="dashboard" target="_blank" rel="noopener noreferrer">打开 EMQX Dashboard</el-button>
        <el-button :disabled="busy" @click="request({refresh:ready})">检查连接状态</el-button>
      </div>
    </div>
    <el-alert v-if="error" :title="error" type="error" :closable="false" />
    <template v-if="ready">
      <p v-if="status" class="muted">{{ status.backend === 'emqx' ? 'EMQX' : '内置 MQTT' }} · {{ status.host }}:{{ status.port }} · {{ status.running ? '已连接并订阅遥测与回执' : (status.reason || '未连接') }}</p>
      <el-alert v-if="status?.restart_required" title="MQTT 连接参数已保存，重启平台后生效" type="warning" :closable="false" />
      <el-form label-position="top" class="hardware-form" @submit.prevent="request({save:true})">
        <el-form-item label="MQTT 接入"><el-switch v-model="form.mqtt_enabled" /></el-form-item>
        <el-form-item label="Broker"><el-select v-model="form.mqtt_backend"><el-option value="embedded" label="内置 MQTT" /><el-option value="emqx" label="外部 EMQX" /></el-select></el-form-item>
        <template v-if="form.mqtt_backend==='emqx'">
          <el-form-item label="EMQX 主机"><el-input v-model.trim="form.emqx_host" placeholder="192.168.1.20" /></el-form-item>
          <el-form-item label="MQTT 端口"><el-input-number v-model="form.emqx_port" :min="1" :max="65535" /></el-form-item>
          <el-form-item label="平台 MQTT 账号"><el-input v-model.trim="form.emqx_username" /></el-form-item>
          <el-form-item label="平台 MQTT 密码（留空保留原值）"><el-input v-model="form.emqx_password" type="password" autocomplete="new-password" /></el-form-item>
          <el-form-item label="使用 TLS"><el-switch v-model="form.emqx_tls" /></el-form-item>
          <el-form-item label="EMQX Dashboard 地址"><el-input v-model.trim="form.emqx_dashboard_url" placeholder="http://192.168.1.20:18083" /></el-form-item>
        </template>
        <el-form-item label="P4 照片服务地址"><el-input v-model.trim="form.camera_public_origin" placeholder="http://192.168.1.20:8088" /></el-form-item>
        <el-form-item label="照片接收路径别名（选填）"><el-input v-model.trim="form.camera_upload_alias" maxlength="40" placeholder="例如 workshop" /></el-form-item>
        <p class="muted full-row">保存后，到「病虫害事件」摄像头卡片复制上传地址，并更新 P4 的目标 URL。</p>
        <el-button class="save-button" type="primary" native-type="submit" :loading="busy">保存硬件配置</el-button>
      </el-form>
    </template>
  </section>
</template>

<style scoped>
.hardware-form{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:0 18px;max-width:800px;margin-top:12px}
.full-row{grid-column:1/-1}
.save-button{justify-self:start}
@media(max-width:750px){.hardware-form{grid-template-columns:1fr}}
</style>
