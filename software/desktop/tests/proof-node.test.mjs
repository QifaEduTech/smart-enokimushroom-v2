import test from 'node:test'
import assert from 'node:assert/strict'
import {createHash, generateKeyPairSync, sign} from 'node:crypto'
import {createProofDemo, inspectReport, proofSamples} from '../src/proof-node.mjs'

const canonical = o => JSON.stringify(o,Object.keys(o).sort())
const hash = value => createHash('sha256').update(value).digest('hex')

function fixture(){
  const {privateKey,publicKey}=generateKeyPairSync('ed25519')
  const authority=Buffer.from(publicKey.export({format:'jwk'}).x,'base64url').toString('hex')
  const text='演示原件\n'
  const transaction={report_id:3,format:'html',version:1,size:Buffer.byteLength(text),file_sha256:hash(text)}
  const protocol='enoki-report-chain/v1', previous=hash(canonical({protocol,height:0,authority}))
  const header={height:1,protocol,authority,previous,tx_id:hash(canonical(transaction))}
  const receipt={transaction,header,block_hash:hash(canonical(header)),signature:sign(null,Buffer.from(canonical(header)),privateKey).toString('hex')}
  const context={authority,parent_height:0,parent_hash:previous,head_height:1}
  const calls=[]
  const options={reportId:3,format:'html',receipt,signal:new AbortController().signal,
    api:async(path,opts)=>{
      calls.push([path,opts.method])
      if(path.endsWith('/file')||path.includes('/export?'))return new Blob([text])
      if(path.endsWith('/node-context'))return context
      if(path.endsWith('/verify')){
        const actual=hash(Buffer.from(await opts.body.arrayBuffer()))
        return {tx_id:header.tx_id,actual,expected:transaction.file_sha256,matched:actual===transaction.file_sha256}
      }
      if(opts.method==='POST')return {receipt,created:true}
      return receipt
    }}
  return {receipt,context,options,calls}
}

test('manual steps read an existing proof, verify the signature and compare the actual files',async()=>{
  const {options,calls}=fixture(),node=inspectReport(options)
  await node.next()
  assert.equal(calls.length,1)
  await node.next()
  assert.equal(calls.length,1)
  const remaining=[]
  for await(const stage of node)remaining.push(stage.title)
  assert.equal(remaining.length,6)
  assert.equal(remaining.at(-1),'修改版与存证不一致')
  assert.equal(calls.filter(([path,method])=>method==='POST'&&!path.endsWith('/verify')).length,0)
})

test('unsigned report is signed only on the issuance step',async()=>{
  const {options}=fixture()
  let issued=0
  const node=inspectReport({...options,receipt:null,onIssue:()=>issued++})
  await node.next();await node.next()
  assert.equal(issued,0)
  await node.next()
  assert.equal(issued,1)
  await node.return()
})

test('demo samples can be signed repeatedly without any formal API calls', async()=>{
  const demo=createProofDemo()
  const receipts=[]
  for (const sample of [proofSamples[0], ...proofSamples]) {
    const opts={demo,sample,format:sample.format,signal:new AbortController().signal,
      api:()=>assert.fail('demo must not call the formal API'),onIssue:()=>assert.fail('demo must not publish a formal receipt')}
    const run=[]
    for await (const step of inspectReport(opts)) run.push(step)
    assert.equal(run.length,8)
    assert.match(run[2].title,/新的演示区块/)
    assert.match(run[5].title,/临时公钥/)
    assert.equal(run[6].title,'原件与存证一致')
    assert.equal(run[7].title,'修改版与存证不一致')
    receipts.push({tx:run[2].fields[1][1], digest:run[1].fields[0][1], link:run[4].link})
  }
  assert.equal(receipts[0].digest,receipts[1].digest)
  assert.equal(new Set(receipts.map(r=>r.tx)).size,4)
  assert.deepEqual(receipts.map(r=>r.link),[0,1,2,3].map(parent=>({parent,child:parent+1})))
})

test('cancelled demo does not add a block',async()=>{
  const demo=createProofDemo(), sample=proofSamples[0], controller=new AbortController()
  const options={demo,sample,format:sample.format,signal:controller.signal}
  const run=inspectReport(options)
  await run.next();await run.next();controller.abort()
  await assert.rejects(run.next(),{name:'AbortError'})
  const next=inspectReport({...options,signal:new AbortController().signal})
  await next.next();await next.next()
  assert.match((await next.next()).value.fields[0][1],/区块 #1$/)
  await next.return()
})

for(const [name,damage,reason] of [
  ['signature',f=>{f.receipt.signature='00'.repeat(64)},/签名校验失败/],
  ['previous',f=>{f.context.parent_hash='00'.repeat(32)},/不连续/],
  ['authority',f=>{f.context.authority='00'.repeat(32)},/公钥不匹配/],
]){
  test('node stops on invalid '+name,async()=>{
    const f=fixture();damage(f)
    await assert.rejects(async()=>{for await(const _ of inspectReport(f.options)){}},reason)
    assert.ok(!f.calls.some(([path])=>path.endsWith('/verify')))
  })
}

test('HTTP（非安全上下文）下自动降级到纯 JS 实现，动态演示完整可用',async()=>{
  globalThis.__enokiHttpCrypto = true
  try {
    const demo=createProofDemo(), sample=proofSamples[1]
    const run=[]
    for await (const step of inspectReport({demo,sample,format:sample.format,
      signal:new AbortController().signal,
      api:()=>assert.fail('demo must not call the formal API')})) run.push(step)
    assert.equal(run.length,8)
    assert.match(run[2].title,/新的演示区块/)
    assert.match(run[5].title,/临时公钥/)
    assert.equal(run[6].title,'原件与存证一致')
    assert.equal(run[7].title,'修改版与存证不一致')
    const sig=run[5].fields[1][1], pub=run[5].fields[0][1]
    assert.match(sig,/^[0-9a-f]{128}$/)
    assert.match(pub,/^[0-9a-f]{64}$/)
  } finally {
    delete globalThis.__enokiHttpCrypto
  }
})

test('降级实现与 Node 原生 Ed25519 签名互通（验证平台正式凭证）',async()=>{
  globalThis.__enokiHttpCrypto = true
  try {
    const {options}=fixture()
    const node=inspectReport(options)
    const titles=[]
    for await(const stage of node)titles.push(stage.title)
    assert.equal(titles.at(-1),'修改版与存证不一致')
  } finally {
    delete globalThis.__enokiHttpCrypto
  }
})
