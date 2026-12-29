import test from 'node:test'
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'

async function service(overrides = {}) {
  const storage = new Map(), requests = [], uploads = [], downloads = []
  globalThis.uni = {
    getStorageSync: key => storage.get(key), setStorageSync: (key,value) => storage.set(key,value), removeStorageSync: key => storage.delete(key),
    request: options => requests.push(options), uploadFile: options => uploads.push(options), downloadFile: options => downloads.push(options), ...overrides
  }
  const source = (await readFile(new URL('../src/services/api.js', import.meta.url),'utf8')).replace("'../utils/format.mjs'", JSON.stringify(new URL('../src/utils/format.mjs', import.meta.url).href))
  const module = await import(`data:text/javascript;base64,${Buffer.from(source).toString('base64')}#${Math.random()}`)
  return { api: module, storage, requests, uploads, downloads }
}

test('request attaches bearer and parsed user profile without putting token in URL',async()=>{
  const {api,requests}=await service();api.saveSession({token:'private-token',user:{username:'operator',role:'operator'}})
  assert.equal(api.profile().role,'operator')
  const pending=api.request('/api/batches');assert.equal(requests[0].header.Authorization,'Bearer private-token');assert.equal(requests[0].url,'/api/batches')
  requests[0].success({statusCode:200,data:[]});assert.deepEqual(await pending,[])
})
test('401 clears current session and keeps readable backend error',async()=>{
  const {api,requests}=await service();api.saveSession({token:'expired',user:{role:'admin'}})
  const pending=api.request('/api/settings');requests[0].success({statusCode:401,data:{detail:'登录已过期'}})
  await assert.rejects(pending,e=>e.status===401&&e.message==='登录已过期');assert.equal(api.token(),'');assert.equal(api.profile(),null)
})
test('old responses cannot log out a new session after changing server',async()=>{
  const {api,requests}=await service();api.saveToken('old');const pending=api.request('/api/batches')
  api.saveServer('http://192.168.1.20:8088');api.saveSession({token:'new',user:{role:'operator'}})
  requests[0].success({statusCode:401,data:{detail:'old session'}})
  await assert.rejects(pending,e=>e.cancelled===true);assert.equal(api.token(),'new')
})
test('server validates origin before clearing existing credentials',async()=>{
  const {api}=await service();api.saveToken('retain');assert.throws(()=>api.saveServer('https://host/path'));assert.equal(api.token(),'retain')
  assert.throws(()=>api.url('https://attacker.invalid/api/batches'));assert.throws(()=>api.url('/outside'))
})
test('multipart upload preserves selected filename and source and parses structured errors',async()=>{
  const {api,uploads}=await service();api.saveToken('secret')
  const file={name:'资料.md'};const pending=api.upload('/api/knowledge/documents',{path:'blob:local',name:'资料.md',file},{source:'授权资料'});assert.equal(uploads[0].file,file)
  assert.equal(uploads[0].name,'file');assert.equal(uploads[0].formData.source,'授权资料');assert.equal(uploads[0].header.Authorization,'Bearer secret')
  uploads[0].success({statusCode:503,data:JSON.stringify({detail:{message:'模型未就绪'}})});await assert.rejects(pending,/模型未就绪/)
})
test('network failures return actionable error',async()=>{
  const {api,requests}=await service();const pending=api.request('/api/health');requests[0].fail();await assert.rejects(pending,/后端是否启动/)
})
test('image size and extension constraints apply before upload',async()=>{
  let {api}=await service({chooseImage:opts=>opts.success({tempFilePaths:['local.png'],tempFiles:[{name:'local.png',size:11*1024*1024}]})})
  await assert.rejects(api.chooseFile({kind:'image',maxSize:10*1024*1024}),/不能超过 10 MB/)
  ;({api}=await service({chooseImage:opts=>opts.success({tempFilePaths:['local.gif'],tempFiles:[{name:'local.gif',size:10}]})}))
  await assert.rejects(api.chooseFile({kind:'image',extensions:['png']}),/请选择 png/)
})
test('cancelled image picker is not a network failure',async()=>{
  const {api}=await service({chooseImage:opts=>opts.fail({errMsg:'chooseImage:fail cancel'})})
  assert.equal(await api.chooseFile({kind:'image'}),null)
})
