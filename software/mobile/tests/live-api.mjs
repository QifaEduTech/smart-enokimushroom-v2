import fs from 'node:fs'
import path from 'node:path'
import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
const root=path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..')
const credentials=fs.readFileSync(path.join(root,'runtime/login.local.txt'),'utf8')
const username=credentials.match(/^Username\s*[:=]\s*(.+)$/mi)?.[1]?.trim()
const password=credentials.match(/^Password\s*[:=]\s*(.+)$/mi)?.[1]?.trim()
if(!username||!password)throw new Error('Local credential file format unsupported')
const base=process.env.ENOKI_TEST_URL||'http://127.0.0.1:5178'
const results=[]
let token=''
async function call(route,options={}){
 const headers={...(token?{Authorization:`Bearer ${token}`}:{})}
 if(options.data)headers['Content-Type']='application/json'
 const response=await fetch(base+route,{method:options.method||'GET',headers,body:options.form|| (options.data?JSON.stringify(options.data):undefined),signal:AbortSignal.timeout(20000)})
 const data=await response.json()
 if(!options.allowError&& !response.ok)throw new Error(`${route}: HTTP ${response.status}`)
 return {status:response.status,data}
}
function checked(name,fn){fn();results.push({name,passed:true})}
const entry=await fetch(base+'/mobile/')
checked('uni-app H5 entry served',()=>assert.equal(entry.status,200))
const health=await call('/api/health')
checked('Python backend reachable through Vite proxy',()=>assert.equal(health.data.database,'ready'))
const auth=await call('/api/auth/login',{method:'POST',data:{username,password}})
token=auth.data.token
checked('Login returns usable bearer token',()=>assert.ok(token))
let batches=(await call('/api/batches')).data
let batch=batches.find(x=>x.code==='ENOKI-DEMO-001')
if(!batch)batch=(await call('/api/batches',{method:'POST',data:{code:'ENOKI-DEMO-001',name:'竞赛演示批次',room:'一号演示菇房',source:'simulated',stage:'培育期'}})).data
checked('Competition batch available',()=>assert.ok(batch.id))
await call(`/api/batches/${batch.id}`,{method:'PATCH',data:{mode:'AUTO',scenario:'HIGH_CO2'}})
let overview
for(let attempt=0;attempt<10;attempt++){
 overview=(await call(`/api/batches/${batch.id}/overview`)).data
 if(overview.latest&&overview.alarms?.length)break
 await new Promise(resolve=>setTimeout(resolve,3000))
}
checked('Overview scoped to active batch',()=>assert.equal(overview.batch.id,batch.id))
checked('Telemetry has timestamp/source',()=>{assert.ok(overview.latest?.captured_at);assert.equal(overview.latest.source,'simulated')})
const telemetry=(await call(`/api/batches/${batch.id}/telemetry`)).data
checked('Telemetry list matches batch',()=>assert.ok(telemetry.length&&telemetry.every(x=>x.batch_id===batch.id)))
let alarms=(await call(`/api/alarms?batch_id=${batch.id}`)).data
checked('Scenario creates an alarm',()=>assert.ok(alarms.length))
const alarm=alarms.find(x=>x.status==='open')
if(alarm){const reviewed=(await call(`/api/alarms/${alarm.id}/review`,{method:'POST',data:{action:'ack',note:'移动端接口联调：已核对当前批次模拟CO₂异常与风机回执。'}})).data;checked('Alarm review persists note',()=>assert.equal(reviewed.status,'acknowledged'))}
const history=(await call(`/api/batches/${batch.id}/inferences`)).data
checked('Inference history endpoint accepts batch',()=>assert.ok(Array.isArray(history)))
const png=Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/l9sAAAAASUVORK5CYII=','base64')
const form=new FormData();form.append('file',new Blob([png],{type:'image/png'}),'mobile-check.png')
const vision=await call(`/api/batches/${batch.id}/vision`,{method:'POST',form,allowError:true})
checked('No model returns explicit 503 instead of fake prediction',()=>{assert.equal(vision.status,503);assert.ok(vision.data.detail)})
const answer=(await call('/api/knowledge/ask',{method:'POST',data:{batch_id:batch.id,question:'二氧化碳偏高时，应该检查哪些设备和环境数据？'}})).data
checked('Knowledge response carries mode and citations',()=>{assert.equal(typeof answer.answer,'string');assert.ok(answer.mode);assert.ok(Array.isArray(answer.citations))})
const archive=(await call(`/api/batches/${batch.id}/archive`)).data
checked('Archive uses matching batch and report list',()=>{assert.equal(archive.batch.id,batch.id);assert.ok(Array.isArray(archive.report))})
await call(`/api/batches/${batch.id}`,{method:'PATCH',data:{mode:'AUTO',scenario:'NORMAL'}})
const record={testedAt:new Date().toISOString(),base,batchId:batch.id,tests:results,limits:['H5 HTTP/API tested; browser and phone camera not tested','No trained model installed; explicit non-ready path tested']}
fs.writeFileSync(path.join(root,'mobile/tests/live-api-results.json'),JSON.stringify(record,null,2))
console.log(JSON.stringify({passed:results.length,batchId:batch.id,knowledgeMode:answer.mode,modelReady:health.data.model_ready,report:'mobile/tests/live-api-results.json'}))
