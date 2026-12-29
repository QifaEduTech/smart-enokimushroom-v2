export function errorText(detail) {
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail)) return detail.map(v=>`${(v.loc||[]).slice(1).join('.')}: ${v.msg}`).join('；')
  return detail?.message || '请求失败，请重试'
}
export function createClient({getToken,onUnauthorized,getContext=()=>null,fetcher=fetch}) {
  return async function request(path,{method='GET',body,blob=false,signal}={}) {
    const token=getToken(),context=getContext(),headers={}
    if(token) headers.Authorization=`Bearer ${token}`
    if(body!==undefined && !(body instanceof Blob) && !(body instanceof FormData)) {headers['Content-Type']='application/json';body=JSON.stringify(body)}
    let response
    try {response=await fetcher(`/api${path}`,{method,headers,body,signal})}
    catch(e){if(e.name==='AbortError')throw e;throw new Error('无法连接服务，请检查网络后重试')}
    // Reject successful late responses too: they must not reopen private details
    // or restore data after logout or a different user signs in.
    if(token!==getToken())throw new DOMException('登录会话已变化','AbortError')
    if(context!==getContext())throw new DOMException('页面或批次已切换','AbortError')
    if(!response.ok){
      if(response.status===401 && token===getToken())onUnauthorized()
      const data=await response.json().catch(()=>({}))
      throw new Error(errorText(data.detail)||`请求失败 (${response.status})`)
    }
    const result=await (blob?response.blob():response.json())
    if(token!==getToken())throw new DOMException('登录会话已变化','AbortError')
    if(context!==getContext())throw new DOMException('页面或批次已切换','AbortError')
    return result
  }
}
export function fresh(sample,now=Date.now()/1000){return sample?.quality==='VALID' && Number.isFinite(sample.at) && now>=sample.at && now-sample.at<=20}
export function time(value){return value?new Date(value*1000).toLocaleString('zh-CN',{hour12:false}):'—'}
export function display(value){return value==null?'—':typeof value==='boolean'?(value?'是':'否'):typeof value==='object'?JSON.stringify(value):String(value)}
export const labels={simulated:'模拟数据',replay:'历史回放',device:'设备上报',manual:'人工记录',model:'模型推理',AUTO:'自动',MANUAL:'手动',PAUSED:'暂停',open:'待处理',acknowledged:'已确认',resolved:'已处置',recovered:'已恢复',closed:'已关闭',false_positive:'误报',pending:'待处理',running:'运行中',succeeded:'成功',failed:'失败',cancelled:'已取消',interrupted:'已中断',dispatched:'已下发',timed_out:'已超时',PENDING:'待评估',LOW:'低风险',MEDIUM:'中风险',HIGH:'高风险',fan:'风机',light_upper:'上排灯',light_lower:'下排灯',fan_upper:'上层风机',fan_lower:'下层风机',irrigation:'灌溉',humidifier:'加湿器',light:'补光灯',cooler:'制冷接口',
registered:'已登记',bound:'已绑定',controller:'控制器',camera:'摄像头',sensor:'传感器',actuator:'执行器',
normal:'正常',offline:'离线',awaiting_ack:'待回执确认',degraded:'链路降级',
demo:'演示',terminal:'终端',admin:'管理员',operator:'操作员',viewer:'只读',real_photo:'真实照片',synthetic:'合成演示',upload:'上传图片',reviewed:'已复核',draft:'草稿',manual_review:'人工复核',real:'真实训练',dry_run:'数据流程检查',
duty:'占空比',config:'配置',move:'转动',stop:'停止',home:'回零',target:'目标设定',on:'开',off:'关',auto:'自动',power:'功率',solid:'常亮',breath:'呼吸',flow:'流光',cw:'顺时针',ccw:'逆时针',
VALID:'有效',INVALID:'无效',STALE:'过期',OFFLINE:'链路中断',FUTURE:'超前',
mold:'霉菌',spot:'斑点',pest:'虫害',mixed:'混合',
unknown:'未知（无反馈）',software_link_only:'仅软件链路'}
export const diseaseSources={demo:'演示',device:'终端',model:'模型',manual:'人工'}
export const riskSources={terminal:'终端',model:'模型',manual:'人工复核'}
export const label=value=>labels[value]||value||'—'
