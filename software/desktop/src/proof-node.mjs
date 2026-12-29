import {ed25519} from '@noble/curves/ed25519.js'
import {sha256 as nobleSha256} from '@noble/hashes/sha2.js'

const protocol = 'enoki-report-chain/v1'
const demoProtocol = 'enoki-report-demo/v1'
const encoder = new TextEncoder()

// WebCrypto 的 crypto.subtle 只在安全上下文（HTTPS/localhost）可用。
// 通过局域网 IP 的 HTTP 打开工作台时，自动降级到 @noble 纯 JS 实现（RFC 8032 标准 Ed25519），
// 签名与验签结果和原生实现互通，正式链与演示链行为完全一致。
const subtleEngine = () => (globalThis.crypto?.subtle && !globalThis.__enokiHttpCrypto) ? globalThis.crypto.subtle : null
const toHex = bytes => Array.from(bytes, byte => byte.toString(16).padStart(2, '0')).join('')

export const proofSamples = [
  {id:1, label:'环境监测日报 · HTML', format:'html', title:'环境监测日报', rows:[['记录项','示例值'],['温度','17.6 °C'],['湿度','86%'],['光照','220 lx']]},
  {id:2, label:'环境统计七日报告 · CSV', format:'csv', title:'环境统计七日报告', rows:[['指标','最小值','平均值','最大值'],['温度 °C','15.8','17.2','18.6'],['相对湿度 %','80','86','93']]},
  {id:3, label:'生长观察日报 · HTML', format:'html', title:'生长观察日报', rows:[['记录项','示例值'],['生长阶段','培育期'],['样本数量','12'],['平均株高','82 mm']]},
]

// The signed protocol contains strings and safe integers, with UTF-8 and sorted object keys.
function sorted(value) {
  if (Array.isArray(value)) return value.map(sorted)
  if (value === null || typeof value !== 'object') return value
  return Object.fromEntries(Object.keys(value).sort().map(key => [key, sorted(value[key])]))
}
function encoded(value) {
  return encoder.encode(JSON.stringify(sorted(value)))
}
function fromHex(text, byteLength) {
  if (typeof text !== 'string' || text.length !== byteLength * 2 || !/^[0-9a-f]+$/.test(text)) {
    throw new Error('凭证中的公钥或签名编码无效')
  }
  return Uint8Array.from(text.match(/../g), pair => parseInt(pair, 16))
}
async function sha256(bytes) {
  if (!(bytes instanceof Uint8Array)) bytes = new Uint8Array(bytes) // ArrayBuffer 归一化（noble 只收 Uint8Array）
  const engine = subtleEngine()
  if (engine) {
    const buffer = await engine.digest('SHA-256', bytes)
    return toHex(new Uint8Array(buffer))
  }
  return toHex(nobleSha256(bytes))
}
function randomId() {
  if (globalThis.crypto?.randomUUID && !globalThis.__enokiHttpCrypto) return globalThis.crypto.randomUUID()
  const bytes = globalThis.crypto.getRandomValues(new Uint8Array(16))
  bytes[6] = bytes[6] & 15 | 64
  bytes[8] = bytes[8] & 63 | 128
  const hex = toHex(bytes)
  return `${hex.slice(0,8)}-${hex.slice(8,12)}-${hex.slice(12,16)}-${hex.slice(16,20)}-${hex.slice(20)}`
}

export const stages = [
  {name:'读取报告', station:0, question:'这次交付的是哪份报告？',
    purpose:'先选准批次、版本和文件格式。后续所有核对都以这份文件为准，避免把昨天的日报当成今天的原件。'},
  {name:'计算指纹', station:2, question:'怎样辨认同名的不同文件？',
    purpose:'给文件内容算出一枚指纹。只改文件名不会改变指纹，改动正文中的一个字节就会得到不同结果。'},
  {name:'取得回执', station:1, question:'收件人凭什么回查这次交付？',
    purpose:'用签发回执把批次、报告版本和文件指纹放在一起。日后有了新版，收件人仍可凭交易编号找到当时交付的那一版。'},
  {name:'重算交易', station:2, question:'这张回执对应的还是原来那笔交易吗？',
    purpose:'把回执中的批次、报告编号、版本和文件指纹一起核对。如果有人替换其中一项，重算的交易编号就对不上。'},
  {name:'连接前块', station:2, question:'这次签发排在历史记录的什么位置？',
    purpose:'沿着当前区块找到上一条签发记录；首条记录接到创世起点。核对高度和前块指纹，可以发现这里的记录被错接。'},
  {name:'验证签名', station:2, question:'能确认是本平台签发的吗？',
    purpose:'收件人用平台公钥检查签名。签名通过，说明掌握对应私钥的签发节点签署了这个区块；签名无效，流程会中断。'},
  {name:'核验原件', station:2, question:'收到的文件可以按这个版本归档吗？',
    purpose:'把交付文件的实际内容与签发时的指纹比对。一致时，收件人可以把这份文件和回执一起归档。'},
  {name:'修改版对照', station:2, question:'细小的改动也能发现吗？',
    purpose:'演示给副本末尾加一个换行符。即使阅读时看不出区别，核验也会指出不一致，提醒收件人重新索取原件。'},
]

async function makeSigner() {
  const engine = subtleEngine()
  if (engine) {
    try {
      const pair = await engine.generateKey('Ed25519', false, ['sign', 'verify'])
      const publicBytes = await engine.exportKey('raw', pair.publicKey)
      return {kind:'subtle', key:pair.privateKey, authority: toHex(new Uint8Array(publicBytes))}
    } catch (e) {
      if (e.name !== 'NotSupportedError') throw e
      // Ed25519 不可用时自动转入纯 JS 实现
    }
  }
  const priv = ed25519.utils.randomPrivateKey()
  return {kind:'noble', priv, authority: toHex(ed25519.getPublicKey(priv))}
}

async function signBytes(signer, data) {
  if (signer.kind === 'subtle') return new Uint8Array(await subtleEngine().sign('Ed25519', signer.key, data))
  return ed25519.sign(data, signer.priv)
}

async function verifyHex(authorityHex, signatureHex, data) {
  const engine = subtleEngine()
  if (engine) {
    try {
      const publicKey = await engine.importKey('raw', fromHex(authorityHex, 32), 'Ed25519', false, ['verify'])
      return await engine.verify('Ed25519', publicKey, fromHex(signatureHex, 64), data)
    } catch (e) {
      if (e.name !== 'NotSupportedError') throw e
    }
  }
  return ed25519.verify(fromHex(signatureHex, 64), data, fromHex(authorityHex, 32))
}

export function createProofDemo() {
  let signer, previous
  async function ensureSigner() {
    signer ??= await makeSigner()
    return signer
  }
  return {
    async issue(transaction, signal) {
      const {authority} = await ensureSigner()
      signal.throwIfAborted()
      const parent_height = previous?.header.height ?? 0
      const parent_hash = previous?.block_hash ?? await sha256(encoded({protocol:demoProtocol, authority, height:0}))
      transaction = {...transaction, version:parent_height+1, run_id:randomId()}
      const header = {protocol:demoProtocol, authority, height:parent_height+1, previous:parent_hash,
        tx_id:await sha256(encoded(transaction))}
      const signature = await signBytes(signer, encoded(header))
      const receipt = {transaction, header, block_hash:await sha256(encoded(header)),
        signature:toHex(signature)}
      signal.throwIfAborted()
      previous = receipt
      return {receipt, context:{authority, parent_height, parent_hash, head_height:header.height}}
    },
  }
}

function sampleFile(sample) {
  if (sample.format === 'csv') {
    return new Blob(['演示样例（非生产数据）\r\n', sample.title+'\r\n',
      ...sample.rows.map(row=>row.join(',')+'\r\n')],{type:'text/csv;charset=utf-8'})
  }
  return new Blob([`<!doctype html><meta charset="utf-8"><h1>${sample.title}（演示样例）</h1><p>非生产数据，不用于正式存证。</p><table>`,
    ...sample.rows.map(row=>'<tr>'+row.map(cell=>`<td>${cell}</td>`).join('')+'</tr>'), '</table>'],{type:'text/html;charset=utf-8'})
}

// Each next() executes one displayed operation; no signing occurs until the receipt step.
// 签名与哈希在 HTTPS/localhost 走原生 WebCrypto，局域网 HTTP 下自动走 @noble 纯 JS 实现。
export async function* inspectReport({api, reportId, format, receipt, signal, onIssue, demo, sample}) {
  const get = (path, options={}) => {
    signal.throwIfAborted()
    return api(path, {...options,signal})
  }
  signal.throwIfAborted()
  const source = receipt ? '/report-proofs/'+receipt.header.tx_id+'/file' : '/reports/'+reportId+'/export?format='+format
  const file = demo ? sampleFile(sample) : await get(source,{blob:true})
  const bytes = await file.arrayBuffer()
  yield {title:demo?'已读取内置演示样例':receipt?'已读取签发版本快照':'已读取当前导出文件', fields:[
    ['报告', demo?sample.label:'#'+reportId+' · '+format.toUpperCase()], ['文件长度', bytes.byteLength+' 字节']]}

  const actual = await sha256(bytes)
  yield {title:'浏览器已计算原始字节的 SHA-256', fields:[['文件指纹',actual]]}

  let issuance='已读取现有签发回执', demoContext
  if (demo) {
    const result = await demo.issue({report_id:sample.id, format, size:bytes.byteLength, file_sha256:actual}, signal)
    receipt = result.receipt
    demoContext = result.context
    issuance = '浏览器已签署新的演示区块'
  } else if (receipt) {
    const targetId = receipt.header.tx_id
    receipt = await get('/report-proofs/'+targetId)
    requireMatch(receipt.header.tx_id===targetId, '返回的凭证与选中版本不一致')
  } else {
    const result = await get('/reports/'+reportId+'/proofs?format='+format,{method:'POST'})
    signal.throwIfAborted()
    receipt = result.receipt
    issuance=result.created?'平台已签署并保存新区块':'文件相同，平台已返回现有回执'
    onIssue(result)
  }
  const {header,transaction:tx} = receipt
  requireMatch(tx.report_id===(demo?sample.id:reportId) && tx.format===format, '回执中的报告或文件格式不匹配')
  requireMatch(tx.size===bytes.byteLength && tx.file_sha256===actual, '已读取文件与签发回执不一致，请重新选择版本')
  yield {title:issuance, fields:[['签发版本','v'+tx.version+' · 区块 #'+header.height],['交易编号',header.tx_id]]}

  const txHash = await sha256(encoded(tx))
  requireMatch(txHash===header.tx_id,'本地重算的交易摘要与区块头不一致')
  yield {title:'交易内容与区块头记录一致', fields:[['重算交易摘要',txHash],['回执交易摘要',header.tx_id]]}

  const context = demo ? demoContext : await get('/reports/'+reportId+'/proofs/'+header.tx_id+'/node-context')
  const expectedProtocol = demo ? demoProtocol : protocol
  const blockHash = await sha256(encoded(header))
  requireMatch(header.protocol===expectedProtocol && header.authority===context.authority,'协议版本或节点公钥不匹配')
  requireMatch(blockHash===receipt.block_hash,'本区块摘要校验失败')
  requireMatch(header.height===context.parent_height+1 && header.previous===context.parent_hash,'前块高度或哈希不连续')
  if (context.parent_height===0) {
    const genesis = await sha256(encoded({protocol:expectedProtocol,authority:context.authority,height:0}))
    requireMatch(genesis===context.parent_hash,'创世摘要校验失败')
  }
  yield {title:(context.parent_height===0?'创世起点':'区块 #'+context.parent_height)+' → 区块 #'+header.height,link:{parent:context.parent_height,child:header.height},fields:[
    ['前块哈希',context.parent_hash],['本块哈希',blockHash],['读取时链高','#'+context.head_height]]}

  const valid=await verifyHex(context.authority, receipt.signature, encoded(header))
  requireMatch(valid,'Ed25519 签名校验失败')
  yield {title:demo?'浏览器已使用临时公钥验证演示签名':'浏览器已使用平台公钥验证区块签名',fields:[['节点公钥',context.authority],['Ed25519 签名',receipt.signature]]}

  const base='/report-proofs/'+header.tx_id+'/verify'
  async function verify(file) {
    signal.throwIfAborted()
    if (!demo) return get(base,{method:'POST',body:file})
    const actual = await sha256(await file.arrayBuffer())
    return {tx_id:header.tx_id, actual, expected:tx.file_sha256, matched:actual===tx.file_sha256}
  }
  const original=await verify(file)
  requireMatch(original.matched && original.tx_id===header.tx_id && original.actual===actual && original.expected===actual,'原件在线核验失败')
  yield {title:'原件与存证一致',fields:[['浏览器指纹',actual],[demo?'本地核验指纹':'平台实测指纹',original.actual]]}

  const copy=new Blob([file,'\n'])
  const changedHash=await sha256(await copy.arrayBuffer())
  const changed=await verify(copy)
  requireMatch(changed.matched===false && changed.tx_id===header.tx_id && changed.actual===changedHash &&
    changed.expected===actual && changedHash!==actual,'修改版对照核验结果异常')
  yield {title:'修改版与存证不一致',fields:[['文件变化',bytes.byteLength+' → '+copy.size+' 字节（追加换行符）'],
    ['原件指纹',actual],['修改版指纹',changedHash]]}
}

function requireMatch(value, message) {
  if (!value) throw new Error(message)
}
