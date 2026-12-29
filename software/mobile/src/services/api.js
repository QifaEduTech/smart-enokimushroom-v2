import { errorMessage, validServerUrl } from '../utils/format.mjs'

const TOKEN = 'enoki.mobile.token'
const SERVER = 'enoki.mobile.server'
const USER = 'enoki.mobile.user'
let sessionVersion = 0
let previewUrl = ''

export function token() { return uni.getStorageSync(TOKEN) || '' }
export function profile() { return uni.getStorageSync(USER) || null }
export function server() { return uni.getStorageSync(SERVER) || '' }
export function saveToken(value) {
  sessionVersion++
  if (value) uni.setStorageSync(TOKEN, value)
  else { uni.removeStorageSync(TOKEN); uni.removeStorageSync(USER) }
}
export function saveSession(data) {
  saveToken(data.token)
  uni.setStorageSync(USER, data.user)
}
export function saveServer(value) {
  const origin = validServerUrl(value)
  uni.setStorageSync(SERVER, origin)
  saveToken('')
}
export function url(path) {
  if (!path.startsWith('/api/')) throw new Error('仅允许访问项目 API')
  return `${server()}${path}`
}
function context() { return { version: sessionVersion, token: token(), server: server() } }
function current(ctx) { return ctx.version === sessionVersion && ctx.token === token() && ctx.server === server() }
function headers(ctx) { return ctx.token ? { Authorization: `Bearer ${ctx.token}` } : {} }
function staleError() { return Object.assign(new Error('连接或登录状态已更换，请重新操作'), { cancelled: true }) }
function responseError(res, ctx) {
  let payload = res.data
  if (payload instanceof ArrayBuffer) {
    try { payload = JSON.parse(new TextDecoder().decode(payload)) } catch { payload = null }
  }
  const error = Object.assign(new Error(errorMessage(payload, `服务返回 ${res.statusCode}`)), { status: res.statusCode })
  if (res.statusCode === 401 && current(ctx)) saveToken('')
  return error
}
export function request(path, options = {}) {
  const ctx = context()
  return new Promise((resolve, reject) => uni.request({
    url: url(path), method: options.method || 'GET', data: options.data,
    timeout: options.timeout || 30000, responseType: options.responseType || 'text',
    header: { 'Content-Type': 'application/json', ...headers(ctx) },
    success(res) {
      if (!current(ctx)) { reject(staleError()); return }
      if (res.statusCode >= 200 && res.statusCode < 300) resolve(res.data)
      else reject(responseError(res, ctx))
    },
    fail() { reject(new Error('无法连接服务，请检查后端是否启动、服务器地址和网络')) }
  }))
}

export async function chooseFile({ kind = 'document', extensions = [], maxSize = 20 * 1024 * 1024 } = {}) {
  let selected
  if (kind === 'image') {
    selected = await new Promise((resolve, reject) => uni.chooseImage({
      count: 1, sizeType: ['original'], sourceType: ['album', 'camera'],
      success(res) { const item = res.tempFiles[0]; resolve({ path: res.tempFilePaths[0], name: item.name || 'photo.jpg', size: item.size, file: item.file }) },
      fail(e) { if (/cancel/i.test(e.errMsg || '')) resolve(null); else reject(new Error('无法选择图片，请检查相册或相机权限')) }
    }))
  } else if (kind === 'video') {
    selected = await new Promise((resolve, reject) => uni.chooseVideo({
      sourceType: ['album', 'camera'], compressed: false,
      success(res) { resolve({ path: res.tempFilePath, name: res.name || 'video.mp4', size: res.size, file: res.tempFile }) },
      fail(e) { if (/cancel/i.test(e.errMsg || '')) resolve(null); else reject(new Error('无法选择视频，请检查浏览器或设备权限')) }
    }))
  } else {
    // #ifdef H5
    selected = await new Promise((resolve, reject) => uni.chooseFile({
      count: 1, extension: extensions,
      success(res) { const item = res.tempFiles[0]; resolve({ path: item.path, name: item.name, size: item.size, file: item.file || item }) },
      fail(e) { if (/cancel/i.test(e.errMsg || '')) resolve(null); else reject(new Error('无法选择文件，请在系统文件选择器重试')) }
    }))
    // #endif
    // #ifndef H5
    throw new Error('当前平台的通用文档选择器尚未接入，请使用 HBuilderX 运行到浏览器进行文档或 CSV 导入；图片和视频可在 App 中选择。')
    // #endif
  }
  if (!selected) return null
  if (selected.size > maxSize) throw new Error(`文件不能超过 ${Math.round(maxSize / 1024 / 1024)} MB`)
  if (extensions.length && !extensions.some(ext => selected.name?.toLowerCase().endsWith(`.${ext.toLowerCase()}`))) {
    throw new Error(`请选择 ${extensions.join(' / ')} 格式的文件`)
  }
  return selected
}

export function upload(path, selected, formData = {}, fieldName = 'file') {
  const ctx = context()
  return new Promise((resolve, reject) => uni.uploadFile({
    url: url(path), filePath: selected.path,
    // #ifdef H5
    file: selected.file,
    // #endif
    name: fieldName, formData, header: headers(ctx), timeout: 120000,
    success(res) {
      if (!current(ctx)) { reject(staleError()); return }
      try { res.data = JSON.parse(res.data) } catch { res.data = { detail: '服务器返回了无法解析的上传结果' } }
      if (res.statusCode >= 200 && res.statusCode < 300) resolve(res.data)
      else reject(responseError(res, ctx))
    },
    fail() { reject(new Error('上传未完成，请检查文件、网络和服务器状态后重试')) }
  }))
}
export function uploadVision(batchId, filePath) { return upload(`/api/batches/${batchId}/vision`, { path: filePath }) }

async function authenticatedFile(path) {
  const ctx = context()
  return new Promise((resolve, reject) => uni.downloadFile({
    url: url(path), header: headers(ctx), timeout: 120000,
    success(res) {
      if (!current(ctx)) { reject(staleError()); return }
      if (res.statusCode >= 200 && res.statusCode < 300) resolve(res.tempFilePath)
      else reject(responseError({ ...res, data: { detail: res.statusCode === 401 ? '登录已过期，请重新登录' : '文件下载失败或文件不存在' } }, ctx))
    },
    fail() { reject(new Error('文件下载失败，请检查网络后重试')) }
  }))
}
export async function downloadFile(path, filename, mime) {
  // #ifdef H5
  const bytes = await request(path, { responseType: 'arraybuffer', timeout: 120000 })
  const blobUrl = URL.createObjectURL(new Blob([bytes], { type: mime || (filename.endsWith('.csv') ? 'text/csv;charset=utf-8' : filename.endsWith('.zip') ? 'application/zip' : 'text/html;charset=utf-8') }))
  const anchor = document.createElement('a')
  anchor.href = blobUrl; anchor.download = filename; document.body.appendChild(anchor); anchor.click(); anchor.remove()
  setTimeout(() => URL.revokeObjectURL(blobUrl), 1000)
  return filename
  // #endif
  // #ifndef H5
  const filePath = await authenticatedFile(path)
  const saved = await new Promise((resolve, reject) => uni.saveFile({ tempFilePath: filePath, success: resolve, fail: () => reject(new Error('文件已下载，但保存失败，请检查设备存储权限')) }))
  uni.showModal({ title: '报告已保存', content: `文件保存在：${saved.savedFilePath}`, showCancel: false })
  return saved.savedFilePath
  // #endif
}
export async function authenticatedImage(path) {
  // #ifdef H5
  const bytes = await request(path, { responseType: 'arraybuffer', timeout: 120000 })
  return URL.createObjectURL(new Blob([bytes], { type: 'image/jpeg' }))
  // #endif
  // #ifndef H5
  return authenticatedFile(path)
  // #endif
}
export function releaseAuthenticatedImage(path) {
  // #ifdef H5
  if (path?.startsWith('blob:')) URL.revokeObjectURL(path)
  // #endif
}
export async function previewImage(path) {
  let imagePath
  // #ifdef H5
  const bytes = await request(path, { responseType: 'arraybuffer', timeout: 120000 })
  if (previewUrl) URL.revokeObjectURL(previewUrl)
  previewUrl = URL.createObjectURL(new Blob([bytes], { type: 'image/jpeg' }))
  imagePath = previewUrl
  // #endif
  // #ifndef H5
  imagePath = await authenticatedFile(path)
  // #endif
  uni.previewImage({ urls: [imagePath], current: imagePath })
}
