import test from 'node:test'
import assert from 'node:assert/strict'
import {createClient,fresh,errorText,label,diseaseSources,riskSources} from '../src/api.mjs'
test('expired old request cannot clear a new login',async()=>{
  let token='old',resolve,cleared=false
  const api=createClient({getToken:()=>token,onUnauthorized:()=>cleared=true,fetcher:()=>new Promise(r=>resolve=r)})
  const pending=api('/batches');token='new';resolve(new Response(JSON.stringify({detail:'过期'}),{status:401}))
  await assert.rejects(pending,{name:'AbortError'});assert.equal(cleared,false)
})
test('successful late response cannot restore private data after logout',async()=>{
  let token='old',resolve
  const api=createClient({getToken:()=>token,onUnauthorized:()=>{},fetcher:()=>new Promise(r=>resolve=r)})
  const pending=api('/reports/1/explain');token='';resolve(Response.json({answer:'private'}))
  await assert.rejects(pending,{name:'AbortError'})
})
test('late mutation response cannot populate a different batch',async()=>{
  let context='reports:1',resolve
  const api=createClient({getToken:()=>'same-user',getContext:()=>context,onUnauthorized:()=>{},fetcher:()=>new Promise(r=>resolve=r)})
  const pending=api('/reports/1/explain',{method:'POST'});context='reports:2';resolve(Response.json({answer:'batch-one'}))
  await assert.rejects(pending,{name:'AbortError'})
})
test('current unauthorized session is cleared',async()=>{
  let cleared=false
  const api=createClient({getToken:()=>'token',onUnauthorized:()=>cleared=true,fetcher:async()=>new Response('{}',{status:401})})
  await assert.rejects(api('/batches'));assert.equal(cleared,true)
})
test('multipart uses browser boundary and authorization header',async()=>{
  const body=new FormData();body.append('file',new Blob(['image']),'sample.png')
  const api=createClient({getToken:()=>'secret',onUnauthorized:()=>{},fetcher:async(url,options)=>{
    assert.equal(url,'/api/upload');assert.equal(options.headers.Authorization,'Bearer secret');assert.equal(options.headers['Content-Type'],undefined);assert.equal(options.body,body);return Response.json({ok:true})
  }})
  assert.deepEqual(await api('/upload',{method:'POST',body}),{ok:true})
})
test('zero is valid but stale future and invalid readings are not live',()=>{
  assert.equal(fresh({at:100,quality:'VALID',lux:0},105),true)
  for(const sample of [{at:1,quality:'VALID'},{at:106,quality:'VALID'},{at:100,quality:'INVALID'}])assert.equal(fresh(sample,105),false)
})
test('structured validation and model errors stay readable',()=>{
  assert.equal(errorText({message:'模型未就绪'}),'模型未就绪')
  assert.match(errorText([{loc:['body','code'],msg:'invalid'}]),/code: invalid/)
})
test('registry device type status and diagnostics labels resolve',()=>{
  assert.equal(label('controller'),'控制器');assert.equal(label('camera'),'摄像头')
  assert.equal(label('sensor'),'传感器');assert.equal(label('actuator'),'执行器')
  assert.equal(label('registered'),'已登记');assert.equal(label('bound'),'已绑定')
  assert.equal(label('normal'),'正常');assert.equal(label('awaiting_ack'),'待回执确认');assert.equal(label('degraded'),'链路降级')
})
test('disease source and risk source keep demo and manual wording',()=>{
  assert.equal(diseaseSources.demo,'演示');assert.equal(diseaseSources.device,'终端')
  assert.equal(diseaseSources.model,'模型');assert.equal(diseaseSources.manual,'人工')
  assert.equal(riskSources.terminal,'终端');assert.equal(riskSources.model,'模型');assert.equal(riskSources.manual,'人工复核')
  assert.equal(label('demo'),'演示');assert.equal(label('real_photo'),'真实照片')
  assert.equal(label('reviewed'),'已复核');assert.equal(label('manual_review'),'人工复核')
  assert.equal(label('real'),'真实训练');assert.equal(label('dry_run'),'数据流程检查')
})
test('structured command actions roles and quality map to Chinese',()=>{
  for(const [k,v] of [['duty','占空比'],['config','配置'],['move','转动'],['stop','停止'],['home','回零'],['target','目标设定'],['on','开'],['off','关'],['auto','自动'],['power','功率']])assert.equal(label(k),v)
  assert.equal(label('admin'),'管理员');assert.equal(label('operator'),'操作员');assert.equal(label('viewer'),'只读')
  assert.equal(label('VALID'),'有效');assert.equal(label('STALE'),'过期');assert.equal(label('OFFLINE'),'链路中断');assert.equal(label('FUTURE'),'超前')
  assert.equal(label('unknown'),'未知（无反馈）')
})
test('legacy labels stay untouched for existing pages',()=>{
  assert.equal(label('device'),'设备上报');assert.equal(label('simulated'),'模拟数据')
  assert.equal(label('HIGH'),'高风险');assert.equal(label('manual'),'人工记录');assert.equal(label('model'),'模型推理')
  assert.equal(label('open'),'待处理');assert.equal(label('no-such-key'),'no-such-key');assert.equal(label(''),'—')
})
