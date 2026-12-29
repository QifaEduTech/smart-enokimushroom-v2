export function listOf(value){if(Array.isArray(value))return value;return value?.items||value?.data||value?.results||[]}
export function metric(value,suffix=''){if(value===null||value===undefined||value===''||!Number.isFinite(Number(value)))return '—';return `${Math.round(Number(value)*10)/10}${suffix}`}
export function sourceLabel(value){return({simulated:'模拟采样',replay:'历史回放',device:'设备采集',manual:'人工录入',imported:'导入记录',imported_demo:'导入演示',demo:'演示',model:'模型',real_photo:'真实照片',synthetic:'合成演示',upload:'上传图片'})[value]||value||'来源未标注'}
export function timeLabel(value){if(!value)return '暂无记录';const date=new Date(typeof value==='number'&&value<1e11?value*1000:value);if(Number.isNaN(date.getTime()))return String(value);return date.toLocaleString('zh-CN',{hour12:false})}
export function statusLabel(value){return({open:'待确认',acknowledged:'已确认',ack:'已确认',resolved:'待关闭',closed:'已关闭',false_positive:'误报',dispatched:'已发送待回执',cancelled:'已取消',timed_out:'回执超时',recovered:'已恢复',pending:'等待执行',running:'正在处理',succeeded:'已完成',failed:'失败',interrupted:'已中断',timeout:'超时',simulated:'模拟执行',ready:'已就绪',not_ready:'未就绪'})[value]||value||'待处理'}
export function riskLabel(value){return({LOW:'低风险',MEDIUM:'中风险',HIGH:'高风险',PENDING:'待定'})[value]||value||'待定'}
export function diseaseStatusLabel(value){return({pending:'待处理',draft:'草稿',reviewed:'已复核',open:'待处理',acknowledged:'已确认',resolved:'已处置',closed:'已关闭',false_positive:'误报',recovered:'已恢复'})[value]||value||'待处理'}
export function errorMessage(payload,fallback='请求失败，请稍后重试'){if(typeof payload==='string')return payload.slice(0,240);const msg=payload?.detail||payload?.error||payload?.message;if(typeof msg==='string')return msg.slice(0,240);if(msg&&typeof msg==='object'&&!Array.isArray(msg))return errorMessage(msg,fallback);if(Array.isArray(msg))return msg.map(x=>x.msg||String(x)).join('；').slice(0,240);return fallback}
export function validServerUrl(value){const text=value.trim().replace(/\/$/,'');if(!text)return '';if(!/^https?:\/\/(?:\[[0-9a-f:]+\]|[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?)(?::\d{1,5})?$/i.test(text))throw new Error('请输入 http(s)://主机:端口，不包含路径');return text}
export function isFreshSample(sample, now=Date.now(), ttl=20000){
  const value=sample?.captured_at??sample?.sampled_at??sample?.created_at??sample?.at
  if(!value)return false
  const stamp=new Date(typeof value==='number'&&value<1e11?value*1000:value).getTime()
  return Number.isFinite(stamp)&&stamp<=now&&now-stamp<ttl&&String(sample.quality||'').toUpperCase()==='VALID'
}
export function modeLabel(value){return({AUTO:'自动控制',MANUAL:'手动控制',PAUSED:'暂停控制'})[value]||value||'未设置'}
export function alarmActions(status){if(['closed','false_positive'].includes(status))return [];return [...(status==='open'?['ack']:[]),...(status!=='resolved'?['resolve']:[]),'false_positive',...(['resolved','recovered'].includes(status)?['close']:[])]}
export function today(){const date=new Date();return `${date.getFullYear()}-${String(date.getMonth()+1).padStart(2,'0')}-${String(date.getDate()).padStart(2,'0')}`}
export function valueOrNull(value){if(value===null||value===undefined||String(value).trim()==='')return null;const number=Number(value);if(!Number.isFinite(number))throw new Error('请输入有效数字');return number}
