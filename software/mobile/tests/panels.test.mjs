import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import vm from 'node:vm'
import { parse, compileScript, compileTemplate, babelParse } from '@vue/compiler-sfc'
import * as vue from 'vue'
import * as format from '../src/utils/format.mjs'

// Compile actual SFC setup code, changing only module linkage in memory. No DOM,
// backend, database, filesystem output, dependency install or real timers are used.
const src = new URL('../src/', import.meta.url)
const NOW = Date.UTC(2026, 10, 20, 8)
const plain = value => JSON.parse(JSON.stringify(value))
const deferred = () => {
  let resolve, reject
  const promise = new Promise((yes, no) => { resolve = yes; reject = no })
  return { promise, resolve, reject }
}

function evaluate(source, filename, resolveImport, globals = {}) {
  const ast = babelParse(source, { sourceType: 'module' })
  const replacements = [], exports = []
  for (const node of ast.program.body) {
    if (node.type === 'ImportDeclaration') {
      const bindings = node.specifiers.map(specifier => {
        const imported = specifier.type === 'ImportDefaultSpecifier' ? 'default'
          : specifier.type === 'ImportNamespaceSpecifier' ? null
            : specifier.imported.name || specifier.imported.value
        return `const ${specifier.local.name} = __import(${JSON.stringify(node.source.value)})${imported === null ? '' : `[${JSON.stringify(imported)}]`};`
      }).join('\n')
      replacements.push({ start: node.start, end: node.end, text: bindings })
    } else if (node.type === 'ExportDefaultDeclaration') {
      replacements.push({ start: node.start, end: node.declaration.start, text: 'globalThis.__default = ' })
    } else if (node.type === 'ExportNamedDeclaration') {
      assert.ok(node.declaration, 'The harness must explicitly support new export syntax')
      const declaration = node.declaration
      if (declaration.id) exports.push(declaration.id.name)
      else for (const item of declaration.declarations) exports.push(item.id.name)
      replacements.push({ start: node.start, end: declaration.start, text: '' })
    }
  }
  for (const replacement of replacements.sort((a, b) => b.start - a.start)) {
    source = source.slice(0, replacement.start) + replacement.text + source.slice(replacement.end)
  }
  source += `\n;globalThis.__named = { ${exports.join(', ')} };`
  const context = vm.createContext({ ...globals, __import: resolveImport })
  new vm.Script(source, { filename }).runInContext(context, { timeout: 2000 })
  return { default: context.__default, ...context.__named }
}

function overview(id = 7) {
  return {
    batch: { id, code: `B-${id}`, name: '测试批次', room: '测试菌房', stage: '培育期', source: 'simulated', mode: 'MANUAL', archived: false },
    latest: { id: 1, batch_id: id, at: NOW / 1000, quality: 'VALID', source: 'simulated', temperature: 0, humidity: 0, co2: 0, lux: 0 },
    commands: [], alarms: [], counts: {}
  }
}
const recipe = () => ({ temperature_max: 24, humidity_min: 80, humidity_recover: 85, co2_max: 2000, co2_recover: 1500, lux_min: 0, lux_recover: 0, hold_seconds: 0, cooldown_seconds: 5, stage: '培育期', version: 1, note: '测试配方' })

function panel(t, name, options = {}) {
  const props = vue.reactive({ batchId: 7, overview: overview(), isAdmin: true, ...options.props })
  const data = {
    overview: props.overview || overview(), samples: [], alarms: [], recipe: recipe(),
    documents: [], archive: { report: [], event: [], growth: [], answer: [], inference: [] },
    growth: { items: [], observed_height_change_mm_per_day: null },
    health: { app: 'mushroom-v2', database: 'ready', embedding: { ready: false, reason: '测试替身' } },
    settings: { llm_base_url: 'https://llm.example/v1', llm_model: 'test-llm', embedding_base_url: '', embedding_model: '', llm_key_configured: true, embedding_key_configured: true },
    ...options.data
  }
  const calls = [], events = [], unexpected = [], pending = new Set(), modals = [], timers = new Map(), clearedTimers = []
  const hooks = Object.fromEntries(['mounted', 'beforeUnmount', 'show', 'hide', 'unload', 'pullDown'].map(key => [key, []]))
  const clock = { now: NOW }
  let nextTimer = 1, modalReply = true
  const routes = options.routes || {}
  const reads = {
    '/api/batches': () => [data.overview.batch], '/api/health': () => data.health,
    '/api/settings': () => data.settings, '/api/knowledge/documents': () => data.documents,
    '/api/models': () => ({ items: [], model_ready: false }), '/api/jobs': () => [], '/api/experiments': () => []
  }
  for (const id of [7, 8]) {
    reads[`/api/batches/${id}/overview`] = () => id === data.overview.batch.id ? data.overview : overview(id)
    reads[`/api/batches/${id}/telemetry?limit=100`] = () => data.samples
    reads[`/api/batches/${id}/telemetry?limit=40`] = () => data.samples
    reads[`/api/batches/${id}/recipe`] = () => data.recipe
    reads[`/api/alarms?batch_id=${id}`] = () => data.alarms
    reads[`/api/batches/${id}/growth`] = () => data.growth
    reads[`/api/batches/${id}/archive`] = () => data.archive
    reads[`/api/batches/${id}/inferences`] = () => []
  }
  function tracked(fn, work) {
    return (...args) => {
      calls.push({ fn, args: plain(args) })
      const promise = Promise.resolve().then(() => work(...args))
      pending.add(promise)
      promise.then(() => pending.delete(promise), () => pending.delete(promise))
      return promise
    }
  }
  const api = {
    request: tracked('request', (path, requestOptions = {}) => {
      const method = requestOptions.method || 'GET', key = `${method} ${path}`
      let response
      if (Object.hasOwn(routes, key)) response = routes[key]
      else if (method === 'GET' && Object.hasOwn(reads, path)) response = reads[path]
      else {
        unexpected.push(key)
        throw new Error(`Unexpected mocked API call: ${key}`)
      }
      if (response instanceof Error) throw response
      return typeof response === 'function' ? response(requestOptions, path) : response
    }),
    chooseFile: tracked('chooseFile', (...args) => options.chooseFile?.(...args) ?? null),
    upload: tracked('upload', (...args) => options.upload ? options.upload(...args) : Promise.reject(new Error('Unexpected upload'))),
    downloadFile: tracked('downloadFile', (...args) => options.downloadFile ? options.downloadFile(...args) : Promise.reject(new Error('Unexpected download'))),
    previewImage: tracked('previewImage', (...args) => options.previewImage?.(...args)),
    authenticatedImage: tracked('authenticatedImage', (...args) => options.authenticatedImage?.(...args) ?? 'memory://image'),
    releaseAuthenticatedImage: tracked('releaseAuthenticatedImage', (...args) => options.releaseAuthenticatedImage?.(...args)),
    token: () => 'test-session', profile: () => ({ username: 'tester', role: 'admin' }), server: () => '',
    saveToken: value => calls.push({ fn: 'saveToken', args: [value] }),
    saveSession: value => calls.push({ fn: 'saveSession', args: [plain(value)] }),
    saveServer: value => calls.push({ fn: 'saveServer', args: [value] }),
    ...options.api
  }
  const uni = {
    // uni is a VM global, not a Vue import. Exercise success/fail callbacks,
    // including delayed confirmation, rather than replacing confirm handlers.
    showModal(config) {
      modals.push(config)
      if (typeof modalReply === 'function') modalReply(config)
      else if (modalReply === 'fail') config.fail?.({ errMsg: 'showModal:fail' })
      else config.success?.({ confirm: modalReply, cancel: !modalReply })
    },
    stopPullDownRefresh: () => calls.push({ fn: 'stopPullDownRefresh', args: [] }),
    pageScrollTo: config => calls.push({ fn: 'pageScrollTo', args: [plain(config)] }),
    ...options.uni
  }
  const lifecycleVue = {
    ...vue, onMounted: fn => hooks.mounted.push(fn), onBeforeUnmount: fn => hooks.beforeUnmount.push(fn)
  }
  const uniHooks = {
    onShow: fn => hooks.show.push(fn), onHide: fn => hooks.hide.push(fn),
    onUnload: fn => hooks.unload.push(fn), onPullDownRefresh: fn => hooks.pullDown.push(fn)
  }
  class TestDate extends Date {
    constructor(...args) { super(...(args.length ? args : [clock.now])) }
    static now() { return clock.now }
  }
  const path = new URL(name === 'index' ? 'pages/index/index.vue' : `components/${name}.vue`, src)
  const filename = fileURLToPath(path)
  const parsed = parse(readFileSync(path, 'utf8'), { filename })
  assert.deepEqual(parsed.errors, [])
  const compiled = compileScript(parsed.descriptor, { id: `test-${name}` })
  const component = evaluate(compiled.content, filename, specifier => {
    if (specifier === 'vue') return lifecycleVue
    if (specifier === '@dcloudio/uni-app') return uniHooks
    if (specifier.endsWith('/services/api.js')) return api
    if (specifier.endsWith('/utils/format.mjs')) return format
    if (specifier.endsWith('.vue')) return { default: { name: specifier } }
    throw new Error(`Unmocked import: ${specifier}`)
  }, {
    uni, Date: TestDate, URLSearchParams,
    setInterval(fn, delay) { const id = nextTimer++; timers.set(id, { fn, delay }); return id },
    clearInterval(id) { clearedTimers.push(id); timers.delete(id) },
    setTimeout(fn, delay) { const id = nextTimer++; timers.set(id, { fn, delay }); return id },
    clearTimeout(id) { clearedTimers.push(id); timers.delete(id) }
  }).default
  const scope = vue.effectScope()
  const state = scope.run(() => component.setup(props, { expose() {}, emit: (...args) => events.push(plain(args)) }))
  let unmounted = false
  function unmount() {
    if (unmounted) return
    unmounted = true
    for (const fn of hooks.beforeUnmount) fn()
    for (const fn of hooks.unload) fn()
    scope.stop()
    timers.clear()
  }
  t.after(() => { unmount(); assert.deepEqual(unexpected, [], 'Every API interaction must have an explicit fixture') })
  async function flush() {
    // Mounted callbacks sometimes start async work without returning it.
    // Drain mocked I/O and Vue's actual watcher queue, without sleeping.
    for (let turn = 0; turn < 12; turn++) {
      await Promise.allSettled([...pending])
      await vue.nextTick()
    }
  }
  async function runHook(key) { for (const fn of hooks[key]) await fn(); await flush() }
  let renderTemplate
  function render() {
    if (!renderTemplate) {
      const template = compileTemplate({
        source: parsed.descriptor.template.content, filename, id: `test-${name}`,
        compilerOptions: { bindingMetadata: compiled.bindings, isCustomElement: tag => ['view', 'text', 'button', 'input', 'textarea', 'picker', 'scroll-view'].includes(tag) }
      })
      assert.deepEqual(template.errors, [])
      renderTemplate = evaluate(template.code, filename, specifier => {
        assert.equal(specifier, 'vue')
        return vue
      }).render
    }
    // Give native v-model directives a render context, without mounting a DOM.
    const context = vue.proxyRefs(state)
    return vue.withCtx(() => renderTemplate({}, [], props, context, {}, {}), { type: {}, proxy: context, appContext: { app: null } })()
  }
  return {
    state, props, data, calls, events, clock, modals, timers, clearedTimers, routes, unmount, flush, runHook, render,
    mount: () => runHook('mounted'),
    reply: value => { modalReply = value },
    requests: (path, method = 'POST') => calls.filter(call => call.fn === 'request' && call.args[0] === path && (call.args[1]?.method || 'GET') === method),
    writes: () => calls.filter(call => call.fn === 'request' && (call.args[1]?.method || 'GET') !== 'GET')
  }
}

async function mounted(t, name, options) {
  const harness = panel(t, name, options)
  await harness.mount()
  return harness
}
const body = call => call.args[1].data
const validBatch = state => Object.assign(state.create, { code: ' B-NEW_1 ', name: ' 新批次 ', room: ' A室 ', stage: ' 培育期 ' })
const validGrowth = state => Object.assign(state.form, { stage: '培育期', method: ' 标尺测量 ', note: ' 实际观察 ' })
const validRecipe = state => Object.assign(state.recipeForm, Object.fromEntries(Object.entries(recipe()).filter(([key]) => !['stage', 'version', 'note'].includes(key)).map(([key, value]) => [key, String(value)])), { note: ' 人工核验阈值 ' })
const validModel = state => Object.assign(state.modelForm, { name: '实测模型', version: 'v1', path: 'models/enoki.onnx', classes: '正常,候选异常', license: '测试授权', metrics: '' })
const validExperiment = state => Object.assign(state.experimentForm, { name: '独立评估', dataset_version: 'd1', model_version: 'm1', split: 'test', metrics: '{"precision":0,"recall":1}', source: '离线评估记录' })

for (const name of ['BatchPanel', 'ControlPanel', 'GrowthPanel', 'KnowledgePanel', 'ReportsPanel', 'SettingsPanel', 'VisionPanel']) {
  test(`${name}: actual compiled setup runs mounted reads without a write`, async t => {
    const h = await mounted(t, name)
    assert.ok(h.calls.some(call => call.fn === 'request'))
    assert.deepEqual(h.writes(), [])
    for (const key of ['loading', 'healthLoading', 'settingsLoading']) {
      if (h.state[key]) assert.equal(h.state[key].value, false)
    }
  })
}

test('Batch: creation trims payload, selects result, and prevents duplicate resubmission', async t => {
  const row = { ...overview(9).batch, code: 'B-NEW_1' }
  const h = await mounted(t, 'BatchPanel', { routes: { 'POST /api/batches': row } })
  validBatch(h.state)
  await h.state.createBatch()
  assert.deepEqual(plain(body(h.requests('/api/batches')[0])), { code: 'B-NEW_1', name: '新批次', room: 'A室', source: 'simulated', stage: '培育期' })
  assert.equal(h.state.batches.value[0].id, 9)
  assert.ok(h.events.some(event => event[0] === 'select-batch' && event[1] === 9))
  assert.ok(h.events.some(event => event[0] === 'refresh'))
  await h.state.createBatch()
  assert.equal(h.requests('/api/batches').length, 1)
  assert.match(h.state.error.value, /已创建成功/)
  assert.equal(h.state.busy.value, '')
})

for (const code of ['', '中文', 'bad/code', 'bad code', 'A'.repeat(81)]) {
  test(`Batch: invalid code ${JSON.stringify(code)} is rejected by createBatch`, async t => {
    const h = await mounted(t, 'BatchPanel')
    validBatch(h.state); h.state.create.code = code
    await h.state.createBatch()
    assert.equal(h.writes().length, 0)
    assert.match(h.state.error.value, /批次编号/)
  })
}

for (const field of ['name', 'room', 'stage']) {
  test(`Batch: whitespace-only ${field} cannot be created`, async t => {
    const h = await mounted(t, 'BatchPanel')
    validBatch(h.state); h.state.create[field] = '  '
    await h.state.createBatch()
    assert.equal(h.writes().length, 0)
    assert.ok(h.state.error.value)
  })
}

test('Batch: stage/archive confirmations cancel safely, then PATCH actual changes', async t => {
  const h = await mounted(t, 'BatchPanel', { routes: { 'PATCH /api/batches/7': options => ({ ...overview().batch, ...options.data }) } })
  h.state.stage.value = ' 出菇期 '
  h.reply(false); await h.state.saveStage(); await h.state.archiveBatch()
  assert.equal(h.writes().length, 0)
  h.reply(true); await h.state.saveStage(); await h.state.archiveBatch()
  assert.deepEqual(h.writes().map(call => plain(body(call))), [{ stage: '出菇期' }, { archived: true }])
  assert.equal(h.state.current.value.archived, true)
  assert.equal(h.modals.length, 4)
})

test('Batch: device binding requires both administrator and device source', async t => {
  const h = await mounted(t, 'BatchPanel', { routes: { 'POST /api/devices/bind': { ok: true } } })
  h.state.deviceId.value = 'controller-1'
  await h.state.bind()
  assert.match(h.state.error.value, /仅管理员/)
  h.state.batches.value[0].source = 'device'; h.props.isAdmin = false
  await h.state.bind(); assert.equal(h.writes().length, 0)
  h.props.isAdmin = true; h.reply(true); await h.state.bind()
  assert.deepEqual(plain(body(h.writes()[0])), { device_id: 'controller-1', batch_id: 7 })
})

const alarmStates = {
  open: ['ack', 'resolve', 'false_positive'], acknowledged: ['resolve', 'false_positive'],
  resolved: ['close'], recovered: ['close'], closed: [], false_positive: [], unknown: []
}
for (const [status, actions] of Object.entries(alarmStates)) {
  test(`Control: ${status} exposes only valid alarm actions and rejects invalid review`, async t => {
    const alarm = { id: 10, batch_id: 7, status, type: 'ENV:CO2' }
    const h = await mounted(t, 'ControlPanel', { data: { alarms: [alarm] } })
    assert.deepEqual(plain(h.state.actionsFor(status)), actions)
    h.state.drafts[10].note = '现场核查'
    const invalid = ['ack', 'resolve', 'false_positive', 'close'].find(action => !actions.includes(action))
    await h.state.review(alarm, invalid)
    assert.match(h.state.error.value, /当前告警状态不允许/)
    assert.equal(h.writes().length, 0)
    assert.equal(h.modals.length, 0)
  })
}

for (const [status, actions] of Object.entries(alarmStates).filter(([, actions]) => actions.length)) {
  test(`Control: review handler submits each permitted action for ${status}`, async t => {
    const alarm = { id: 10, batch_id: 7, status, type: 'ENV:CO2' }
    const h = await mounted(t, 'ControlPanel', { data: { alarms: [alarm] }, routes: { 'POST /api/alarms/10/review': {} } })
    h.state.drafts[10].note = ' 核对后的处理依据 '
    for (const action of actions) await h.state.review(alarm, action)
    assert.deepEqual(h.writes().map(call => plain(body(call))), actions.map(action => ({ action, note: '核对后的处理依据' })))
    assert.equal(h.modals.length, actions.length)
  })
}

for (const risk of ['PENDING', 'LOW', 'MEDIUM', 'HIGH']) {
  test(`Control: VISION review preserves explicit manual risk ${risk} without inference`, async t => {
    const alarm = { id: 10, batch_id: 7, status: 'open', type: 'VISION:candidate' }
    const h = await mounted(t, 'ControlPanel', { data: { alarms: [alarm] }, routes: { 'POST /api/alarms/10/review': {} } })
    h.state.drafts[10] = { note: '人工复核依据', risk }
    await h.state.review(alarm, 'ack')
    assert.equal(body(h.writes()[0]).risk_level, risk)
  })
}

test('Control: review requires evidence, cancels, and submits manually selected VISION risk', async t => {
  const alarm = { id: 10, batch_id: 7, status: 'open', type: 'VISION:candidate' }
  const h = await mounted(t, 'ControlPanel', { data: { alarms: [alarm] }, routes: { 'POST /api/alarms/10/review': {} } })
  h.state.drafts[10].note = '  '
  await h.state.review(alarm, 'ack')
  assert.match(h.state.error.value, /处理依据/)
  h.state.drafts[10].note = 'x'.repeat(1001)
  await h.state.review(alarm, 'ack'); assert.equal(h.writes().length, 0)
  h.state.drafts[10].note = ' 原图经人工复核 '; h.state.drafts[10].risk = 'HIGH'
  h.reply(false); await h.state.review(alarm, 'ack'); assert.equal(h.writes().length, 0)
  h.reply(true); await h.state.review(alarm, 'ack')
  assert.deepEqual(plain(body(h.writes()[0])), { action: 'ack', note: '原图经人工复核', risk_level: 'HIGH' })
  assert.equal(h.state.drafts[10].note, ' 原图经人工复核 ')
})

test('Control: environmental review omits risk and propagates backend state conflict', async t => {
  const alarm = { id: 10, batch_id: 7, status: 'acknowledged', type: 'HIGH_CO2' }
  const h = await mounted(t, 'ControlPanel', {
    data: { alarms: [alarm] }, routes: { 'POST /api/alarms/10/review': new Error('状态已变化，请刷新') }
  })
  h.state.drafts[10] = { note: '复核依据', risk: 'HIGH' }
  await h.state.review(alarm, 'resolve')
  assert.deepEqual(plain(body(h.writes()[0])), { action: 'resolve', note: '复核依据' })
  assert.equal(h.state.error.value, '状态已变化，请刷新')
  assert.equal(h.state.busy.value, '')
})

const blockedSamples = [
  ['missing', null], ['expired', { at: NOW / 1000 - 20.001, quality: 'VALID' }],
  ['future', { at: NOW / 1000 + 0.001, quality: 'VALID' }],
  ...['OFFLINE', 'INVALID', 'STALE'].map(quality => [quality, { at: NOW / 1000, quality }])
]
for (const [label, sample] of blockedSamples) {
  test(`Control: ${label} sample blocks the real sendCommand handler`, async t => {
    const info = overview(); info.latest = sample
    const h = await mounted(t, 'ControlPanel', { data: { overview: info } })
    h.state.commandValue.value = '0'
    await h.state.sendCommand()
    assert.equal(h.writes().length, 0)
    assert.equal(h.modals.length, 0)
    assert.match(h.state.error.value, /新鲜有效采样/)
    assert.equal(h.state.fresh(), false)
  })
}

for (const [label, changes] of [['archived', { archived: true }], ['replay', { source: 'replay' }], ['automatic', { mode: 'AUTO' }]]) {
  test(`Control: ${label} batch cannot send manual commands`, async t => {
    const info = overview(); Object.assign(info.batch, changes)
    const h = await mounted(t, 'ControlPanel', { data: { overview: info } })
    h.state.commandValue.value = '30'; await h.state.sendCommand()
    assert.ok(h.state.error.value); assert.equal(h.writes().length, 0)
  })
}

for (const value of ['', '-1', '101', '1.5', '1e2', 'NaN']) {
  test(`Control: invalid manual target ${JSON.stringify(value)} never opens confirmation`, async t => {
    const h = await mounted(t, 'ControlPanel')
    h.state.commandValue.value = value; await h.state.sendCommand()
    assert.ok(h.state.error.value); assert.equal(h.writes().length, 0); assert.equal(h.modals.length, 0)
  })
}

test('Control: zero target is valid; cancellation/failing modal does not send; confirmed command awaits receipt', async t => {
  const h = await mounted(t, 'ControlPanel', { routes: { 'POST /api/batches/7/commands': { status: 'dispatched' } } })
  h.state.commandValue.value = ' 0 '
  h.reply(false); await h.state.sendCommand()
  h.reply('fail'); await h.state.sendCommand()
  assert.equal(h.writes().length, 0)
  h.reply(true); await h.state.sendCommand()
  assert.deepEqual(plain(body(h.writes()[0])), { device: 'fan', value: 0 })
  assert.match(h.state.success.value, /发送成功不等于执行成功/)
})

test('Control: one-second local clock expires cached blocked state without network and clears its timer on unmount', async t => {
  const h = panel(t, 'ControlPanel')
  assert.equal(h.timers.size, 0)
  await h.mount()
  assert.equal(h.timers.size, 1)
  const [timerId, timer] = [...h.timers.entries()][0]
  assert.equal(timer.delay, 1000)
  assert.equal(h.state.clock.value, NOW)
  assert.equal(h.state.blocked.value, '') // Populate the computed cache before time advances.
  const calls = plain(h.calls), events = plain(h.events), info = h.state.local.value
  for (let second = 1; second <= 20; second++) {
    h.clock.now += 1000
    timer.fn()
  }
  assert.equal(h.state.clock.value, NOW + 20000)
  assert.equal(h.state.blocked.value, '')
  h.clock.now += 1000
  timer.fn()
  await h.flush()
  assert.equal(h.state.clock.value, NOW + 21000)
  assert.match(h.state.blocked.value, /新鲜有效采样/)
  assert.equal(h.state.fresh(), false)
  assert.equal(h.state.local.value, info)
  assert.deepEqual(plain(h.calls), calls, 'Clock ticks must neither read nor write the network')
  assert.deepEqual(plain(h.events), events)
  h.unmount()
  assert.deepEqual(h.clearedTimers, [timerId], 'Require actual clearInterval, not harness timers.clear cleanup')
  assert.equal(h.timers.size, 0)
})

test('Control: sample TTL is checked again after asynchronous uni confirmation', async t => {
  const h = await mounted(t, 'ControlPanel')
  h.state.commandValue.value = '50'
  let modal
  h.reply(config => { modal = config })
  const sending = h.state.sendCommand()
  assert.ok(modal)
  assert.equal(h.state.busy.value, 'command')
  h.clock.now += 20001
  modal.success({ confirm: true })
  await sending
  assert.equal(h.writes().length, 0)
  assert.match(h.state.error.value, /新鲜有效采样/)
  assert.equal(h.state.busy.value, '')
})

test('Control: unmounting while confirmation is open must prevent the old component sending a command', async t => {
  const h = await mounted(t, 'ControlPanel', { routes: { 'POST /api/batches/7/commands': { status: 'dispatched' } } })
  h.state.commandValue.value = '50'
  let modal
  h.reply(config => { modal = config })
  const sending = h.state.sendCommand()
  assert.ok(modal)
  // The parent keys panels by tab/batch; switching either unmounts this setup.
  h.unmount()
  modal.success({ confirm: true })
  await sending
  assert.equal(h.writes().length, 0, 'An obsolete/unmounted control panel must not issue a device command after confirmation')
  assert.equal(h.events.some(event => event[0] === 'refresh'), false)
})

test('Control: dispatched command for same actuator blocks, but other batch does not', async t => {
  const info = overview()
  info.commands = [{ batch_id: 8, device: 'fan', status: 'dispatched' }, { batch_id: 7, device: 'fan', status: 'dispatched' }]
  const h = await mounted(t, 'ControlPanel', { data: { overview: info }, routes: { 'POST /api/batches/7/commands': {} } })
  h.state.commandValue.value = '100'; await h.state.sendCommand()
  assert.match(h.state.error.value, /待回执/); assert.equal(h.writes().length, 0)
  h.state.local.value.commands = [info.commands[0]]
  await h.state.sendCommand(); assert.equal(h.writes().length, 1)
})

for (const [field, value, message] of [
  ['humidity_recover', '80', /有效回差/], ['co2_recover', '2000', /有效回差/],
  ['lux_min', '300', /有效回差/], ['lux_recover', '500', /关闭自动补光/],
  ['hold_seconds', '0.5', /整数/], ['cooldown_seconds', '4', /范围/],
  ['temperature_max', '', /有效数值/], ['note', ' ', /修改依据/]
]) {
  test(`Control: recipe rejects ${field}=${JSON.stringify(value)} before writing`, async t => {
    const h = await mounted(t, 'ControlPanel')
    validRecipe(h.state); h.state.recipeForm[field] = value
    await h.state.saveRecipe()
    assert.match(h.state.error.value, message); assert.equal(h.writes().length, 0)
  })
}

test('Control: valid hysteresis and zero hold time submit typed recipe, preserving edits on reload', async t => {
  const h = await mounted(t, 'ControlPanel', { routes: { 'POST /api/batches/7/recipe': {} } })
  validRecipe(h.state)
  h.reply(false); await h.state.saveRecipe(); assert.equal(h.writes().length, 0)
  h.reply(true); await h.state.saveRecipe()
  assert.deepEqual(plain(body(h.writes()[0])), { temperature_max: 24, humidity_min: 80, humidity_recover: 85, co2_max: 2000, co2_recover: 1500, lux_min: 0, lux_recover: 0, hold_seconds: 0, cooldown_seconds: 5, note: '人工核验阈值' })
  assert.equal(h.state.recipeForm.note, ' 人工核验阈值 ')
  h.state.recipeForm.humidity_min = '77'
  await h.state.load(); assert.equal(h.state.recipeForm.humidity_min, '77')
})

test('Control: mount filters other-batch alarms/samples and sorts telemetry by sample time', async t => {
  const h = await mounted(t, 'ControlPanel', { data: {
    samples: [{ id: 1, batch_id: 7, at: 1 }, { id: 2, batch_id: 8, at: 3 }, { id: 3, batch_id: 7, at: 2 }],
    alarms: [{ id: 1, batch_id: 7 }, { id: 2, batch_id: 8 }]
  } })
  assert.deepEqual(plain(h.state.telemetry.value.map(row => row.id)), [3, 1])
  assert.deepEqual(plain(h.state.alarms.value.map(row => row.id)), [1])
})

test('Growth: blank measurements become null, while measured zero remains numeric zero', async t => {
  const h = await mounted(t, 'GrowthPanel', { routes: { 'POST /api/batches/7/growth': {} } })
  validGrowth(h.state); h.state.form.height_mm = ' '; h.state.form.count = ''
  await h.state.save()
  assert.deepEqual(plain(body(h.writes()[0])), { stage: '培育期', method: '标尺测量', note: '实际观察', height_mm: null, count: null })
  h.state.form.height_mm = '0'; h.state.form.count = '0'; await h.state.save()
  assert.equal(body(h.writes()[1]).height_mm, 0); assert.equal(body(h.writes()[1]).count, 0)
  assert.equal(h.state.items.value.length, 0)
  assert.equal(h.state.form.note, ' 实际观察 ')
})

for (const [field, value] of [['stage', ' '], ['method', ' '], ['note', ' '], ['height_mm', '-1'], ['height_mm', '1000.1'], ['count', '1.2'], ['count', '100001'], ['height_mm', '1e2']]) {
  test(`Growth: handler rejects invalid ${field}=${JSON.stringify(value)}`, async t => {
    const h = await mounted(t, 'GrowthPanel')
    validGrowth(h.state); h.state.form[field] = value; await h.state.save()
    assert.ok(h.state.error.value); assert.equal(h.writes().length, 0); assert.equal(h.state.busy.value, false)
  })
}

test('Growth: changed stage needs modal confirmation and sends only after approval', async t => {
  const h = await mounted(t, 'GrowthPanel', { routes: { 'POST /api/batches/7/growth': {} } })
  validGrowth(h.state); h.state.form.stage = '出菇期'
  h.reply(false); await h.state.save(); assert.equal(h.writes().length, 0)
  h.reply(true); await h.state.save()
  assert.equal(body(h.writes()[0]).stage, '出菇期')
  assert.equal(h.modals.length, 2)
})

test('Knowledge: import requires source/file/size, then uploads with source and refreshes documents', async t => {
  const file = { path: 'memory://knowledge.md', name: '资料.md', size: 100 }
  const h = await mounted(t, 'KnowledgePanel', {
    chooseFile: () => file, upload: () => ({ id: 20 }), data: { documents: { items: [{ id: 20, name: '资料.md' }] } }
  })
  await h.state.importDocument(); assert.match(h.state.actionError.value, /资料来源/)
  h.state.source.value = ' 机构 / 版本 '
  await h.state.importDocument(); assert.match(h.state.actionError.value, /选择资料/)
  h.state.selected.value = { ...file, size: 20 * 1024 * 1024 + 1 }
  await h.state.importDocument(); assert.match(h.state.actionError.value, /20MB/)
  assert.equal(h.calls.filter(call => call.fn === 'upload').length, 0)
  await h.state.selectDocument(); await h.state.importDocument()
  const uploaded = h.calls.find(call => call.fn === 'upload')
  assert.deepEqual(uploaded.args, ['/api/knowledge/documents', file, { source: '机构 / 版本' }])
  assert.equal(h.state.selected.value, null); assert.equal(h.state.source.value, '')
  assert.equal(h.state.documents.value[0].id, 20)
  assert.match(h.state.notice.value, /导入不等于/)
})

test('Knowledge: ask validates question and batch, submits typed batch context and retains citations', async t => {
  const answer = { answer: '依据资料', mode: 'vector_evidence', citations: [{ name: '规范', text: '原文', source: '机构', chunk: 0 }] }
  const h = await mounted(t, 'KnowledgePanel', { routes: { 'POST /api/knowledge/ask': answer } })
  h.state.question.value = ' '; await h.state.ask(); assert.match(h.state.askError.value, /至少/)
  h.state.question.value = ' 如何操作 '; h.props.batchId = 'invalid'
  await h.state.ask(); assert.match(h.state.askError.value, /批次无效/); assert.equal(h.writes().length, 0)
  h.props.batchId = '7'; await h.state.ask()
  assert.deepEqual(plain(body(h.writes()[0])), { question: '如何操作', batch_id: 7 })
  assert.equal(h.writes()[0].args[1].timeout, 120000)
  assert.deepEqual(plain(h.state.answer.value), answer)
  h.props.batchId = null; await h.state.ask(); assert.equal(body(h.writes()[1]).batch_id, null)
})

test('Knowledge: non-admin cannot index/delete; admin cancellation leaves data unchanged', async t => {
  const h = await mounted(t, 'KnowledgePanel', { props: { isAdmin: false }, routes: { 'POST /api/knowledge/index': { chunks: 0 }, 'DELETE /api/knowledge/documents/1': {} } })
  await h.state.buildIndex(); await h.state.removeDocument({ id: 1, name: '规范' })
  assert.equal(h.writes().length, 0); assert.equal(h.modals.length, 0)
  h.props.isAdmin = true; h.reply(false)
  await h.state.buildIndex(); await h.state.removeDocument({ id: 1, name: '规范' }); assert.equal(h.writes().length, 0)
  h.reply(true); await h.state.buildIndex(); await h.state.removeDocument({ id: 1, name: '规范' })
  assert.equal(h.writes().length, 2); assert.equal(h.state.indexing.value, false); assert.equal(h.state.removing.value, null)
})

test('Reports: generate day/week reports and cancel duplicate replacement before clearing old explanations', async t => {
  let version = 0
  const h = await mounted(t, 'ReportsPanel', { routes: {
    'POST /api/batches/7/reports?date=2026-11-20&period=day': () => ({ id: 30, date: '2026-11-20', period: 'day', version: ++version }),
    'POST /api/batches/7/reports?date=2026-11-20&period=week': { id: 31, date: '2026-11-20', period: 'week' }
  } })
  h.state.date.value = 'bad'; await h.state.generate(); assert.match(h.state.generationError.value, /YYYY-MM-DD/)
  h.state.date.value = '2026-11-20'; await h.state.generate()
  assert.equal(h.state.reports.value.length, 1); assert.equal(h.state.opened.value[30], true)
  h.state.explanations.value[30] = { answer: '旧解释' }
  h.reply(false); await h.state.generate()
  assert.equal(version, 1); assert.equal(h.state.explanations.value[30].answer, '旧解释')
  h.reply(true); await h.state.generate()
  assert.equal(version, 2); assert.equal(h.state.reports.value.length, 1); assert.equal(h.state.explanations.value[30], undefined)
  h.state.period.value = 'week'; await h.state.generate()
  assert.equal(h.state.reports.value.length, 2)
  assert.equal(h.requests('/api/batches/7/archive', 'GET').length, 1)
  assert.equal(h.state.hasSamples({ temperature: { count: 0, min: 0 } }), false)
  assert.equal(h.state.hasSamples({ temperature: { count: 1, min: 0 } }), true)
})

test('Reports: initial archive failure blocks POST until a successful retry restores duplicate confirmation', async t => {
  const report = { id: 30, date: '2026-11-20', period: 'day' }
  const h = await mounted(t, 'ReportsPanel', { routes: {
    'GET /api/batches/7/archive': new Error('档案读取失败'),
    'POST /api/batches/7/reports?date=2026-11-20&period=day': report
  } })
  h.state.date.value = report.date
  assert.equal(h.state.archiveLoaded.value, false)
  assert.equal(h.state.loadError.value, '档案读取失败')
  await h.state.generate()
  assert.match(h.state.generationError.value, /先成功读取档案/)
  assert.equal(h.writes().length, 0)
  assert.equal(h.modals.length, 0)
  const response = deferred()
  h.routes['GET /api/batches/7/archive'] = () => response.promise
  const retry = h.state.loadArchive()
  assert.equal(h.state.loading.value, true)
  await h.state.generate()
  assert.equal(h.state.archiveLoaded.value, false)
  assert.equal(h.writes().length, 0)
  response.resolve({ report: [report] })
  await retry
  assert.equal(h.state.archiveLoaded.value, true)
  assert.equal(h.state.loadError.value, '')
  h.reply(false); await h.state.generate()
  assert.equal(h.writes().length, 0)
  h.reply(true); await h.state.generate()
  assert.equal(h.requests('/api/batches/7/reports?date=2026-11-20&period=day').length, 1)
  assert.equal(h.requests('/api/batches/7/archive', 'GET').length, 2)
  assert.equal(h.modals.length, 2)
  assert.equal(h.state.generationError.value, '')
  assert.equal(h.state.generating.value, false)
})

test('Reports: handlers call authenticated download abstraction for HTML/CSV and surface 401', async t => {
  const h = await mounted(t, 'ReportsPanel', { downloadFile: (path, filename) => {
    if (filename.endsWith('.csv')) throw Object.assign(new Error('登录已过期'), { status: 401 })
    return filename
  } })
  await h.state.exportReport({ id: 30 }, 'html'); await h.state.exportReport({ id: 30 }, 'csv')
  assert.deepEqual(h.calls.filter(call => call.fn === 'downloadFile').map(call => call.args), [
    ['/api/reports/30/export?format=html', 'report-30.html'], ['/api/reports/30/export?format=csv', 'report-30.csv']
  ])
  assert.equal(h.state.operationErrors.value[30], '登录已过期')
  assert.ok(h.events.some(event => event[0] === 'unauthorized')); assert.equal(h.state.exporting.value, '')
})

test('Reports: explanation and archive handlers preserve evidence and clear selected detail on kind change', async t => {
  const answer = { mode: 'no_evidence', answer: '依据不足', citations: [] }
  const h = await mounted(t, 'ReportsPanel', { routes: { 'POST /api/reports/30/explain': answer } })
  await h.state.explain({ id: 30 }); assert.deepEqual(plain(h.state.explanations.value[30]), answer)
  h.state.selectedRecord.value = 1; h.state.changeKind({ detail: { value: '1' } })
  assert.equal(h.state.selectedKind.value, 'growth'); assert.equal(h.state.selectedRecord.value, null)
  assert.deepEqual(JSON.parse(h.state.detail({ detail: { height_mm: 0 } })), { height_mm: 0 })
  assert.match(h.state.savedAnswer({ analysis: answer }).warnings[0], /历史解释/)
})

function apiDownloadHarness(t, status = 200) {
  const storage = new Map([['enoki.mobile.token', 'private-test-token'], ['enoki.mobile.server', 'https://project.example']])
  const requests = [], anchors = [], blobs = [], revoked = [], scheduled = []
  const errorMessage = status === 401 ? '登录已过期，请重新登录' : '文件下载失败或文件不存在'
  const bytes = status === 200 ? new Uint8Array([65, 66]).buffer
    : new TextEncoder().encode(JSON.stringify({ detail: errorMessage })).buffer
  const uni = {
    getStorageSync: key => storage.get(key), setStorageSync: (key, value) => storage.set(key, value), removeStorageSync: key => storage.delete(key),
    request(config) { requests.push(config); config.success({ statusCode: status, data: bytes }) },
    downloadFile() { assert.fail('H5 must not enter the native download branch') }
  }
  const document = {
    createElement(tag) { assert.equal(tag, 'a'); const anchor = { click() { this.clicked = true }, remove() { this.removed = true } }; anchors.push(anchor); return anchor },
    body: { appendChild(anchor) { anchor.appended = true } }
  }
  const apiPath = new URL('services/api.js', src)
  const api = evaluate(readFileSync(apiPath, 'utf8'), fileURLToPath(apiPath), specifier => {
    assert.equal(specifier, '../utils/format.mjs'); return format
  }, {
    uni, document, Blob, ArrayBuffer, TextDecoder,
    URL: { createObjectURL(blob) { blobs.push(blob); return 'blob:memory-test' }, revokeObjectURL: value => revoked.push(value) },
    setTimeout(fn, delay) { scheduled.push({ fn, delay }) }
  })
  t.after(() => { for (const item of scheduled) item.fn() })
  return { api, storage, requests, anchors, blobs, revoked, scheduled }
}

test('Reports: real API download sends Bearer header and saves authenticated bytes, never a token URL', async t => {
  const download = apiDownloadHarness(t)
  const h = await mounted(t, 'ReportsPanel', { downloadFile: download.api.downloadFile })
  await h.state.exportReport({ id: 30 }, 'csv')
  assert.equal(download.requests.length, 1)
  const request = download.requests[0]
  assert.equal(request.url, 'https://project.example/api/reports/30/export?format=csv')
  assert.equal(request.header.Authorization, 'Bearer private-test-token')
  assert.equal(request.responseType, 'arraybuffer'); assert.equal(request.timeout, 120000)
  assert.equal(request.url.includes('private-test-token'), false)
  assert.equal(download.anchors[0].download, 'report-30.csv')
  assert.equal(download.anchors[0].href, 'blob:memory-test')
  assert.equal(download.anchors[0].clicked, true); assert.equal(download.anchors[0].removed, true)
  assert.equal(download.blobs[0].type, 'text/csv;charset=utf-8'); assert.equal(await download.blobs[0].text(), 'AB')
  assert.equal(download.scheduled[0].delay, 1000)
  download.scheduled.shift().fn(); assert.deepEqual(download.revoked, ['blob:memory-test'])
})

test('Reports: real API 401 download clears session and emits unauthorized without saving a file', async t => {
  const download = apiDownloadHarness(t, 401)
  const h = await mounted(t, 'ReportsPanel', { downloadFile: download.api.downloadFile })
  await h.state.exportReport({ id: 30 }, 'html')
  assert.equal(download.requests.length, 1)
  assert.equal(download.requests[0].responseType, 'arraybuffer')
  assert.equal(download.storage.has('enoki.mobile.token'), false)
  assert.equal(download.anchors.length, 0); assert.equal(download.blobs.length, 0)
  assert.equal(download.scheduled.length, 0)
  assert.ok(h.events.some(event => event[0] === 'unauthorized'))
  assert.equal(h.state.operationErrors.value[30], '登录已过期，请重新登录')
  assert.equal(h.state.exporting.value, '')
})

test('Reports: real API UTF-8 ArrayBuffer 404 displays file error without download or logout', async t => {
  const download = apiDownloadHarness(t, 404)
  const h = await mounted(t, 'ReportsPanel', { downloadFile: download.api.downloadFile })
  await h.state.exportReport({ id: 30 }, 'csv')
  assert.equal(download.requests.length, 1)
  assert.equal(download.requests[0].responseType, 'arraybuffer')
  assert.equal(h.state.operationErrors.value[30], '文件下载失败或文件不存在')
  assert.equal(h.state.exporting.value, '')
  assert.equal(download.storage.get('enoki.mobile.token'), 'private-test-token')
  assert.equal(h.events.some(event => event[0] === 'unauthorized'), false)
  assert.equal(download.anchors.length, 0); assert.equal(download.blobs.length, 0)
  assert.equal(download.scheduled.length, 0)
})

test('Settings: operator mount and direct handlers cannot read or save administrator settings', async t => {
  const h = await mounted(t, 'SettingsPanel', { props: { isAdmin: false } })
  await h.state.loadSettings(); h.state.settingsLoaded.value = true; await h.state.save()
  assert.equal(h.requests('/api/settings', 'GET').length, 0); assert.equal(h.writes().length, 0)
  assert.equal(h.requests('/api/health', 'GET').length, 1)
})

test('Settings: blank/whitespace secrets are omitted, existing keys never populate the form', async t => {
  const h = await mounted(t, 'SettingsPanel', { routes: { 'PUT /api/settings': {} } })
  assert.equal(h.state.form.llm_api_key, ''); assert.equal(h.state.form.embedding_api_key, '')
  assert.deepEqual(plain(h.state.configured), { llm: true, embedding: true })
  h.state.form.llm_api_key = ' '; h.state.form.embedding_api_key = '\t'
  h.reply(false); await h.state.save(); assert.equal(h.writes().length, 0)
  h.reply(true); await h.state.save()
  const payload = plain(body(h.writes()[0]))
  assert.deepEqual(payload, { llm_base_url: 'https://llm.example/v1', llm_model: 'test-llm', embedding_base_url: '', embedding_model: '' })
  assert.equal(Object.hasOwn(payload, 'llm_api_key'), false); assert.equal(Object.hasOwn(payload, 'embedding_api_key'), false)
  assert.equal(h.state.form.llm_api_key, ''); assert.equal(h.state.form.embedding_api_key, '')
})

test('Settings: new secret is trimmed, retained after failure, and cleared only on successful save', async t => {
  const routes = { 'PUT /api/settings': new Error('保存失败') }
  const h = await mounted(t, 'SettingsPanel', { routes })
  h.state.form.llm_api_key = ' new-private-key '
  await h.state.save()
  assert.equal(h.state.form.llm_api_key, ' new-private-key '); assert.equal(h.state.saveError.value, '保存失败')
  routes['PUT /api/settings'] = {}; await h.state.save()
  assert.equal(body(h.writes()[1]).llm_api_key, 'new-private-key')
  assert.equal(h.state.form.llm_api_key, ''); assert.equal(h.state.saving.value, false)
})

for (const [field, value, message] of [
  ['llm_base_url', 'http://remote.example:8088/v1', /HTTPS/],
  ['llm_base_url', 'http://localhost/v1', /端口/],
  ['embedding_base_url', 'https://embedding.example/v1', /同时填写/],
  ['llm_model', 'x'.repeat(2001), /最多2000/]
]) {
  test(`Settings: invalid ${field} is blocked before confirmation`, async t => {
    const h = await mounted(t, 'SettingsPanel')
    h.state.form[field] = value; await h.state.save()
    assert.match(h.state.saveError.value, message); assert.equal(h.writes().length, 0); assert.equal(h.modals.length, 0)
  })
}

test('Settings: readiness projection excludes private paths, fingerprints and raw payload fields', async t => {
  const h = await mounted(t, 'SettingsPanel', { data: { health: {
    database: 'ready', instance: 'PRIVATE-INSTANCE', model_path: 'PRIVATE-PATH', fingerprint: 'PRIVATE-HASH',
    embedding: { ready: true, reason: '离线就绪', model: 'test-model', path: 'PRIVATE-EMBEDDING-PATH' }
  } } })
  const visible = JSON.stringify(h.state.readiness.value)
  assert.equal(visible.includes('PRIVATE'), false)
  assert.ok(h.state.readiness.value.some(row => row.value === '已就绪'))
})

test('Vision: dataset check sends normalized server path and ordered classes, preserving invalid backend result', async t => {
  const result = { valid: false, errors: ['标签越界'], cross_split_duplicates: [['train/a.jpg', 'test/a.jpg']], counts: { images: 2 } }
  const h = await mounted(t, 'VisionPanel', { routes: { 'POST /api/datasets/validate': result } })
  Object.assign(h.state.datasetForm, { path: ' datasets\\enoki-v1 ', classes: ' 正常，候选异常 ' })
  await h.state.validateDataset()
  assert.deepEqual(plain(body(h.writes()[0])), { path: 'datasets/enoki-v1', classes: ['正常', '候选异常'] })
  assert.equal(h.writes()[0].args[1].timeout, 120000)
  assert.deepEqual(plain(h.state.datasetResult.value), result)
})

for (const [path, classes, message] of [
  ['C:/phone/photos', '正常', /相对路径/], ['datasets/../private', '正常', /相对路径/],
  ['datasets//enoki', '正常', /相对路径/], ['datasets/enoki', 'a,,b', /空类别/],
  ['datasets/enoki', 'a,a', /不能重复/]
]) {
  test(`Vision: invalid dataset boundary ${JSON.stringify([path, classes])} is rejected`, async t => {
    const h = await mounted(t, 'VisionPanel')
    Object.assign(h.state.datasetForm, { path, classes }); await h.state.validateDataset()
    assert.match(h.state.error.value, message); assert.equal(h.writes().length, 0)
  })
}

for (const metrics of ['{bad', '[]', 'null', '1', '{"nested":{"value":1e400}}']) {
  test(`Vision: model registration rejects invalid/non-object/non-finite metrics ${metrics}`, async t => {
    const h = await mounted(t, 'VisionPanel')
    validModel(h.state); h.state.modelForm.metrics = metrics
    await h.state.registerModel()
    assert.match(h.state.error.value, /JSON|无穷大/); assert.equal(h.writes().length, 0)
  })
}

test('Vision: model registration accepts optional blank metrics but does not activate automatically', async t => {
  const h = await mounted(t, 'VisionPanel', { routes: { 'POST /api/models': { id: 50 } } })
  validModel(h.state); await h.state.registerModel()
  const payload = plain(body(h.writes()[0]))
  assert.deepEqual(payload.metrics, {}); assert.deepEqual(payload.classes, ['正常', '候选异常'])
  assert.equal(payload.conf_threshold, 0.25); assert.equal(payload.iou_threshold, 0.45)
  assert.equal(h.writes().length, 1); assert.match(h.state.success.value, /尚未激活/)
})

for (const metrics of ['{bad', '[]', '{}', '{"precision":"0.8"}', '{"precision":true}', '{"precision":1.1}', '{"recall":-0.1}', '{"latency":1e400}']) {
  test(`Vision: importExperiment rejects invalid metrics ${metrics}`, async t => {
    const h = await mounted(t, 'VisionPanel')
    validExperiment(h.state); h.state.experimentForm.metrics = metrics
    await h.state.importExperiment()
    assert.ok(h.state.error.value); assert.equal(h.writes().length, 0)
  })
}

test('Vision: external evaluation submits real numeric boundary metrics; invalid split is blocked', async t => {
  const h = await mounted(t, 'VisionPanel', { routes: { 'POST /api/experiments': { id: 40 } } })
  validExperiment(h.state); h.state.experimentForm.split = 'train'
  await h.state.importExperiment(); assert.match(h.state.error.value, /test 或 val/)
  h.state.setSplit({ detail: { value: 1 } }); await h.state.importExperiment()
  assert.deepEqual(plain(body(h.writes()[0]).metrics), { precision: 0, recall: 1 })
  assert.equal(body(h.writes()[0]).split, 'val'); assert.match(h.state.success.value, /未经本应用独立验证/)
})

test('Vision: operator cannot call administrator model/dataset/evaluation handlers', async t => {
  const h = await mounted(t, 'VisionPanel', { props: { isAdmin: false } })
  for (const operation of [() => h.state.registerModel(), () => h.state.activateModel({ id: 1 }), () => h.state.validateDataset(), () => h.state.importExperiment()]) {
    await operation(); assert.match(h.state.error.value, /仅管理员/)
  }
  assert.equal(h.writes().length, 0); assert.equal(h.modals.length, 0)
})

test('Vision: current-batch preview/cancel handlers ignore foreign records and completed jobs', async t => {
  const h = await mounted(t, 'VisionPanel', { previewImage: () => {}, routes: { 'POST /api/jobs/4/cancel': {} } })
  await h.state.preview({ id: 1, batch_id: 8 }, false)
  await h.state.preview({ id: 2, batch_id: 7 }, true)
  assert.deepEqual(h.calls.filter(call => call.fn === 'previewImage').map(call => call.args), [['/api/inferences/2/image?annotated=true']])
  await h.state.cancelJob({ id: 3, batch_id: 8, status: 'running' })
  await h.state.cancelJob({ id: 4, batch_id: 7, status: 'succeeded' })
  h.reply(false); await h.state.cancelJob({ id: 4, batch_id: 7, status: 'running' }); assert.equal(h.writes().length, 0)
  h.reply(true); await h.state.cancelJob({ id: 4, batch_id: 7, status: 'running' }); assert.equal(h.writes().length, 1)
})

test('Vision: changing batch while choosing media prevents old-batch upload (real Vue watcher)', async t => {
  const selected = deferred()
  const h = await mounted(t, 'VisionPanel', { chooseFile: () => selected.promise })
  const uploading = h.state.uploadMedia('image')
  await Promise.resolve()
  h.props.batchId = 8; await vue.nextTick()
  selected.resolve({ path: 'memory://image.jpg', name: 'image.jpg', size: 100 })
  await uploading; await h.flush()
  assert.equal(h.calls.filter(call => call.fn === 'upload').length, 0)
  assert.equal(h.state.currentInferences.value.length, 0); assert.equal(h.state.busy.value, '')
})

test('Vision: unmounted dataset response cannot publish stale results or refresh events', async t => {
  const response = deferred()
  const h = await mounted(t, 'VisionPanel', { routes: { 'POST /api/datasets/validate': () => response.promise } })
  Object.assign(h.state.datasetForm, { path: 'datasets/enoki', classes: '正常' })
  const validating = h.state.validateDataset(); await Promise.resolve()
  h.unmount(); response.resolve({ valid: true }); await validating
  assert.equal(h.state.datasetResult.value, null); assert.equal(h.events.length, 0)
})

const demoRoutes = {
  'GET /api/disease-codes': [{ id: 1, code: 'green_mold', name: '绿霉菌', risk_hint: 'HIGH', note: '' }],
  'GET /api/disease-events?batch_id=7&limit=20': { items: [], total: 0 }
}

test('AgentConversation: mount lists batch sessions and checks model status with exact paths', async t => {
  const h = await mounted(t, 'AgentConversation', {
    routes: {
      'GET /api/agent/sessions?batch_id=7': [{ id: 5, title: '菌房会话', archived: false }],
      'GET /api/agent/status': { ready: true, reason: '模型服务连接正常', agent_model: 'test-llm' },
      'GET /api/agent/sessions/5': { session: { id: 5, archived: false }, turns: [] }
    }
  })
  assert.equal(h.requests('/api/agent/sessions?batch_id=7', 'GET').length, 1)
  assert.equal(h.requests('/api/agent/status', 'GET').length, 1)
  assert.equal(h.requests('/api/agent/sessions/5', 'GET').length, 1)
  assert.deepEqual(plain(h.state.sessions.value.map(row => row.id)), [5])
  assert.equal(h.state.sid.value, 5)
  assert.equal(h.state.status.value.ready, true)
  assert.equal(h.state.loading.value, false)
  assert.deepEqual(h.writes(), [])
})

test('AgentConversation: send is blocked until model ready, then posts a deduplicated request_id', async t => {
  const h = await mounted(t, 'AgentConversation', {
    routes: {
      'GET /api/agent/sessions?batch_id=7': [],
      'GET /api/agent/status': { ready: false, reason: '模型服务未连接' }
    }
  })
  h.state.draft.value = '现在的温度合适吗'
  await h.state.send()
  assert.equal(h.writes().length, 0)
  assert.equal(h.state.sending.value, false)
  assert.equal(h.state.draft.value, '现在的温度合适吗')
  h.routes['POST /api/agent/sessions'] = { id: 9 }
  h.routes['POST /api/agent/sessions/9/messages'] = { status: 'succeeded', answer: '温度在目标区间' }
  h.routes['GET /api/agent/sessions/9'] = { session: { id: 9, archived: false }, turns: [{ id: 1, message: '现在的温度合适吗', status: 'succeeded', answer: '温度在目标区间', model: 'test-llm', at: NOW / 1000 }] }
  h.state.status.value = { ready: true, agent_model: 'test-llm' }
  await h.state.send()
  const posts = h.writes()
  assert.deepEqual(posts.map(call => call.args[0]), ['/api/agent/sessions', '/api/agent/sessions/9/messages'])
  assert.deepEqual(plain(body(posts[0])), { batch_id: 7 })
  const payload = plain(body(posts[1]))
  assert.equal(payload.message, '现在的温度合适吗')
  assert.match(payload.request_id, /^\d{13}-[0-9a-z]+$/, 'request_id must be generated once per new question')
  assert.equal(h.state.draft.value, '')
  assert.equal(h.state.turns.value[0].answer, '温度在目标区间')
  assert.equal(h.state.sending.value, false)
})

test('Vision: demo submit is blocked without a disease code or image before any upload', async t => {
  const h = await mounted(t, 'VisionPanel', { routes: { ...demoRoutes } })
  h.state.section.value = 'demo'; await h.flush()
  assert.deepEqual(plain(h.state.demoCodes.value.map(row => row.code)), ['green_mold'])
  assert.deepEqual(h.writes(), [])
  await h.state.submitDemo()
  assert.match(h.state.error.value, /请选择演示病害类别/)
  h.state.setDemoCode({ detail: { value: 0 } })
  assert.equal(h.state.demoForm.disease_code, 'green_mold')
  await h.state.submitDemo()
  assert.match(h.state.error.value, /请先选择演示图片/)
  assert.equal(h.calls.filter(call => call.fn === 'upload').length, 0)
  assert.equal(h.writes().length, 0)
})

test('Vision: demo submit uploads with terminal demo fields, rotates message_id, and generates scenarios', async t => {
  const h = await mounted(t, 'VisionPanel', {
    routes: { ...demoRoutes, 'POST /api/batches/7/disease-demo': { id: 32, disease_name: '黑斑病', boxes: [{ label: '黑斑病' }, { label: '绿霉菌' }], note: '合成演示' } },
    upload: () => ({ id: 31, disease_name: '绿霉菌', media_url: '/api/disease-events/31/image', deduplicated: false })
  })
  h.state.section.value = 'demo'; await h.flush()
  const messageId = h.state.demoForm.message_id
  assert.match(messageId, /^mob-\d{13}-[0-9a-z]{4}$/)
  h.state.setDemoCode({ detail: { value: 0 } })
  h.state.demoForm.risk_level = 'HIGH'
  h.state.demoSelected.value = { path: 'memory://demo.jpg', name: 'demo.jpg', size: 2048 }
  await h.state.submitDemo()
  const uploaded = h.calls.find(call => call.fn === 'upload')
  assert.ok(uploaded, 'demo submit must call the upload abstraction exactly once')
  assert.equal(uploaded.args[0], '/api/batches/7/disease-events')
  assert.equal(uploaded.args[1].name, 'demo.jpg')
  assert.deepEqual(plain(uploaded.args[2]), { message_id: messageId, disease_code: 'green_mold', risk_level: 'HIGH', risk_source: 'terminal', source: 'demo' })
  assert.match(h.state.success.value, /演示识别结果已提交/)
  assert.match(h.state.success.value, /绿霉菌/)
  assert.equal(h.state.demoSelected.value, null)
  assert.notEqual(h.state.demoForm.message_id, messageId)
  assert.ok(h.events.some(event => event[0] === 'refresh'))
  h.routes['GET /api/disease-events?batch_id=7&limit=20'] = { items: [{ id: 31, disease_name: '绿霉菌', detection_time: NOW / 1000, risk_level: 'HIGH', source: 'demo', review_status: 'open', alarm_status: 'open', media_url: '/api/disease-events/31/image' }], total: 1 }
  await h.state.generateDemo()
  assert.match(h.state.success.value, /已生成合成演示场景/)
  assert.match(h.state.success.value, /2 个演示框/)
  assert.deepEqual(plain(body(h.writes().filter(call => call.args[0].endsWith('/disease-demo'))[0])), { scenario: 'mixed' })
  assert.deepEqual(plain(h.state.demoEvents.value.map(row => row.id)), [31])
  await h.state.previewDemo(h.state.demoEvents.value[0])
  assert.deepEqual(h.calls.filter(call => call.fn === 'previewImage').map(call => call.args), [['/api/disease-events/31/image']])
})

test('Vision: viewer role cannot submit demo data or generate scenarios, but the list stays readable', async t => {
  const demoEvent = { id: 31, disease_name: '绿霉菌', detection_time: NOW / 1000, risk_level: 'HIGH', source: 'demo', review_status: 'open', alarm_status: 'open', media_url: '/api/disease-events/31/image' }
  const h = await mounted(t, 'VisionPanel', {
    props: { userRole: 'viewer' },
    routes: { ...demoRoutes, 'GET /api/disease-events?batch_id=7&limit=20': { items: [demoEvent], total: 1 } }
  })
  h.state.section.value = 'demo'; await h.flush()
  h.state.setDemoCode({ detail: { value: 0 } })
  h.state.demoSelected.value = { path: 'memory://demo.jpg', name: 'demo.jpg', size: 100 }
  await h.state.submitDemo()
  assert.match(h.state.error.value, /只读账号不能提交演示数据/)
  await h.state.generateDemo()
  assert.match(h.state.error.value, /只读账号不能生成演示数据/)
  assert.equal(h.calls.filter(call => call.fn === 'upload').length, 0)
  assert.equal(h.writes().length, 0)
  assert.deepEqual(plain(h.state.demoEvents.value.map(row => row.id)), [31])
  assert.equal(h.state.demoSelected.value?.name, 'demo.jpg')
})

test('Vision: duplicated demo message_id reports no new record without rotating a new message id silently', async t => {
  const h = await mounted(t, 'VisionPanel', {
    routes: { ...demoRoutes },
    upload: () => ({ id: 30, disease_name: '绿霉菌', media_url: '/api/disease-events/30/image', deduplicated: true })
  })
  h.state.section.value = 'demo'; await h.flush()
  const reusedId = h.state.demoForm.message_id
  h.state.setDemoCode({ detail: { value: 0 } })
  h.state.demoSelected.value = { path: 'memory://same.jpg', name: 'same.jpg', size: 100 }
  await h.state.submitDemo()
  assert.match(h.state.success.value, /该消息编号已存在，未重复生成记录/)
  assert.equal(h.state.demoResult.value.deduplicated, true)
  assert.equal(h.state.demoResult.value.media_url, '/api/disease-events/30/image')
  assert.notEqual(h.state.demoForm.message_id, reusedId, 'message id rotates after a duplicate so retries cannot collide again')
  assert.ok(h.events.some(event => event[0] === 'refresh'))
})

for (const [name, path, field] of [
  ['BatchPanel', '/api/batches', 'error'], ['ControlPanel', '/api/batches/7/overview', 'error'],
  ['GrowthPanel', '/api/batches/7/growth', 'error'], ['KnowledgePanel', '/api/knowledge/documents', 'listError'],
  ['ReportsPanel', '/api/batches/7/archive', 'loadError'], ['SettingsPanel', '/api/health', 'healthError'],
  ['VisionPanel', '/api/models', null]
]) {
  test(`${name}: mounted 401 is routed to parent unauthorized handler`, async t => {
    const h = await mounted(t, name, { routes: { [`GET ${path}`]: Object.assign(new Error('测试登录过期'), { status: 401 }) } })
    assert.ok(h.events.some(event => event[0] === 'unauthorized'))
    if (field) assert.match(h.state[field].value, /测试登录过期/)
  })
}

test('Index: uni lifecycle starts only monitor polling, hides/unloads cleanly, and role follows profile', async t => {
  const h = panel(t, 'index')
  await h.runHook('show')
  assert.equal(h.state.isAdmin.value, true); assert.equal(h.state.batchId.value, 7)
  assert.equal(h.timers.size, 1); assert.equal([...h.timers.values()][0].delay, 10000)
  h.state.activate('control'); assert.equal(h.timers.size, 0)
  assert.equal(h.state.currentPanel.value.name, '../../components/ControlPanel.vue')
  h.state.activate('monitor'); assert.equal(h.timers.size, 1)
  await h.runHook('hide'); assert.equal(h.timers.size, 0)
  h.state.user.value = { role: 'operator' }; assert.equal(h.state.isAdmin.value, false)
  await h.runHook('show'); assert.equal(h.timers.size, 1)
  h.state.logout(); assert.equal(h.timers.size, 0); assert.equal(h.state.batchId.value, null)
  assert.equal(h.state.authenticated.value, false); assert.deepEqual(plain(h.state.overview.value), {})
})

test('Index: old batch response cannot overwrite newer selected batch', async t => {
  const response = deferred()
  const h = panel(t, 'index')
  await h.runHook('show')
  h.routes['GET /api/batches/7/overview'] = () => response.promise
  const old = h.state.selectId(7)
  await h.state.selectId(8)
  response.resolve(overview(7)); await old
  assert.equal(h.state.batchId.value, 8); assert.equal(h.state.overview.value.batch.id, 8)
})

test('Index: selecting batch 8 invalidates an older in-flight reload list that omits it', async t => {
  const response = deferred()
  const h = panel(t, 'index')
  await h.runHook('show')
  const originalList = plain(h.state.batches.value)
  h.routes['GET /api/batches'] = () => response.promise
  const reloading = h.state.reload()
  await Promise.resolve()
  await h.state.selectId(8)
  assert.equal(h.state.batchId.value, 8)
  assert.equal(h.state.overview.value.batch.id, 8)
  const callsAfterSelection = h.calls.length
  response.resolve([overview(7).batch])
  await reloading
  assert.equal(h.state.batchId.value, 8)
  assert.equal(h.state.overview.value.batch.id, 8)
  assert.deepEqual(plain(h.state.batches.value), originalList)
  assert.equal(h.calls.length, callsAfterSelection + 1) // Only stopPullDownRefresh, no stale refreshBatch.
  assert.equal(h.calls.at(-1).fn, 'stopPullDownRefresh')
  assert.equal(h.state.loading.value, false)
})

test('Index: independent overview refresh does not invalidate the newest reload list', async t => {
  const response = deferred()
  const h = panel(t, 'index')
  await h.runHook('show')
  h.routes['GET /api/batches'] = () => response.promise
  const reloading = h.state.reload()
  await Promise.resolve()
  await h.state.refreshBatch()
  response.resolve([overview(7).batch, overview(8).batch])
  await reloading
  assert.deepEqual(plain(h.state.batches.value.map(row => row.id)), [7, 8])
  assert.equal(h.state.batchId.value, 7)
  assert.equal(h.state.overview.value.batch.id, 7)
  assert.equal(h.state.loading.value, false)
})

test('Index: text select DOM event cannot turn selected batch 8 into NaN or issue requests', async t => {
  const h = panel(t, 'index')
  await h.runHook('show')
  await h.state.selectId(8)
  const calls = plain(h.calls), selected = h.state.overview.value
  await h.state.selectId({ type: 'click', target: { tagName: 'UNI-TEXT', textContent: '选择此批次' } })
  assert.equal(h.state.batchId.value, 8)
  assert.equal(Number.isNaN(h.state.batchId.value), false)
  assert.equal(h.state.overview.value, selected)
  assert.equal(h.state.loading.value, false)
  assert.deepEqual(plain(h.calls), calls)
  await h.state.selectId('7')
  assert.equal(h.state.batchId.value, 7)
  assert.equal(h.state.overview.value.batch.id, 7)
})

test('Index: invalid server keeps session; valid server logs out and clears business state', async t => {
  const h = panel(t, 'index'); await h.runHook('show')
  h.state.serverInput.value = 'https://example.com/api'; h.state.changeServer()
  assert.equal(h.state.authenticated.value, true); assert.equal(h.calls.some(call => call.fn === 'saveServer'), false)
  h.state.serverInput.value = 'https://example.com/'; h.state.changeServer()
  assert.equal(h.state.authenticated.value, false); assert.equal(h.state.batchId.value, null)
  assert.equal(h.calls.find(call => call.fn === 'saveServer').args[0], 'https://example.com')
})

test('EvidenceAnswer: shared evidence component setup compiles and accepts no-evidence payload', t => {
  const h = panel(t, 'EvidenceAnswer', { props: { answer: { mode: 'no_evidence', answer: '依据不足', citations: [] } } })
  assert.equal(h.state.modes.no_evidence, '依据不足')
})

// Walk real compiled-template VNodes when a contract lives in template wiring,
// rather than inferring UI behavior from matching source text.
function nodes(tree) {
  if (Array.isArray(tree)) return tree.flatMap(nodes)
  if (!vue.isVNode(tree)) return []
  return [tree, ...nodes(tree.children)]
}
const ids = rows => plain(rows.map(row => row.id))
const rows = (count, extra = {}) => Array.from({ length: count }, (_, index) => ({ id: index + 1, ...extra }))
const vnodeText = node => typeof node === 'string' ? node : Array.isArray(node) ? node.map(vnodeText).join('') : vue.isVNode(node) && node.type !== vue.Comment ? vnodeText(node.children) : ''
function button(h, label) {
  const found = nodes(h.render()).find(node => node.type === 'button' && vnodeText(node).trim() === label)
  assert.ok(found, `Expected rendered button: ${label}`)
  return found
}
function assertPages(state, pageKey, currentKey, countKey, visibleKey, first, last) {
  assert.equal(state[pageKey].value, 1)
  assert.equal(state[countKey].value, 2)
  assert.deepEqual(ids(state[visibleKey].value), first)
  state[pageKey].value = 2
  assert.deepEqual(ids(state[visibleKey].value), last)
  state[pageKey].value = 99
  assert.equal(state[currentKey].value, 2)
  assert.deepEqual(ids(state[visibleKey].value), last)
}

test('Redesign: all seven panels mount in their overview/list views with forms and disclosures inactive', async t => {
  const defaults = [
    ['BatchPanel', { section: 'list', filter: 'active', showHelp: false }],
    ['ControlPanel', { section: 'environment', showScenario: false, showReplay: false, showRecipeHelp: false, showEnvironmentHelp: false }],
    ['VisionPanel', { section: 'detect', modelView: 'list', readinessOpen: false, videoHelpOpen: false, datasetDetailsOpen: false }],
    ['GrowthPanel', { section: 'history', expandedRecord: null, showRateInfo: false }],
    ['KnowledgePanel', { section: 'ask', view: 'list', helpOpen: false, documentId: null }],
    ['ReportsPanel', { section: 'reports', view: 'list', reportId: null, selectedRecord: null, explanationOpen: false, helpOpen: false }],
    ['SettingsPanel', { view: 'home', detailsOpen: false, advancedOpen: false, helpOpen: false, disclaimerOpen: false, formHelpOpen: false }]
  ]
  for (const [name, expected] of defaults) {
    const h = await mounted(t, name)
    for (const [key, value] of Object.entries(expected)) assert.equal(h.state[key].value, value, `${name}.${key}`)
    const fields = nodes(h.render()).filter(node => ['input', 'textarea', 'picker'].includes(node.type))
    assert.deepEqual(fields.map(node => node.type), name === 'BatchPanel' ? ['input'] : name === 'KnowledgePanel' ? ['textarea'] : [], `${name}: only list search or question composer may be visible`)
    assert.deepEqual(h.writes(), [])
    assert.equal(h.calls.some(call => ['chooseFile', 'upload', 'downloadFile'].includes(call.fn)), false)
  }
})

test('Redesign Batch: active/archive and trimmed case-insensitive code/name search stay within four-row pages', async t => {
  const batches = rows(7).map(row => ({ ...overview(row.id).batch, name: row.id === 7 ? '特别菌房' : '普通批次', archived: row.id > 5 }))
  const h = await mounted(t, 'BatchPanel', { routes: { 'GET /api/batches': batches } })
  assertPages(h.state, 'page', 'currentPage', 'pageCount', 'visibleBatches', [1, 2, 3, 4], [5])
  h.state.filter.value = 'archived'
  assert.equal(h.state.currentPage.value, 1)
  assert.deepEqual(ids(h.state.visibleBatches.value), [6, 7])
  h.state.search.value = '  b-6  '
  assert.deepEqual(ids(h.state.visibleBatches.value), [6])
  h.state.search.value = ' 特别 '
  assert.deepEqual(ids(h.state.visibleBatches.value), [7])
  h.state.filter.value = 'active'
  assert.deepEqual(ids(h.state.visibleBatches.value), [])
  assert.equal(h.state.pageCount.value, 1)
  assert.deepEqual(h.writes(), [])
})

test('Redesign Control: four rendered sections default to environment; alarms filter and paginate by three', async t => {
  const info = overview(); info.commands = rows(4, { batch_id: 7 })
  const alarms = rows(6, { batch_id: 7, status: 'open' })
  alarms[4].status = 'closed'; alarms[5].status = 'false_positive'
  const h = await mounted(t, 'ControlPanel', { data: { overview: info, alarms } })
  const tabs = nodes(h.render()).find(node => Array.isArray(node.props?.items))
  assert.deepEqual(plain(tabs.props.items.map(item => item.value)), ['environment', 'v2', 'control', 'alarms', 'recipe'])
  assert.equal(tabs.props.modelValue, 'environment')
  for (const value of ['v2', 'control', 'alarms', 'recipe', 'environment']) {
    tabs.props['onUpdate:modelValue'](value)
    assert.equal(h.state.section.value, value)
  }
  assertPages(h.state, 'alarmPage', 'currentAlarmPage', 'alarmPageCount', 'visibleAlarms', [1, 2, 3], [4])
  h.state.alarmFilter.value = 'all'
  assert.deepEqual(ids(h.state.visibleAlarms.value), [4, 5, 6])
  assert.deepEqual(ids(h.state.visibleCommands.value), [1, 2, 3])
  h.state.showAllCommands.value = true
  assert.deepEqual(ids(h.state.visibleCommands.value), [1, 2, 3, 4])
  assert.deepEqual(h.writes(), []); assert.equal(h.modals.length, 0)
})

test('Redesign Vision: real changePage uses four records/models/evaluations or five jobs and clears expanded detail', async t => {
  const h = await mounted(t, 'VisionPanel', { routes: {
    'GET /api/models': { items: rows(5) }, 'GET /api/experiments': rows(5),
    'GET /api/jobs': [...rows(6, { batch_id: 7 }), { id: 99, batch_id: 8 }],
    'GET /api/batches/7/inferences': [...rows(5, { batch_id: 7 }), { id: 99, batch_id: 8 }]
  } })
  for (const [key, opened, size] of [['records', 'openedRecord', 4], ['jobs', 'openedJob', 5], ['models', 'openedModel', 4], ['experiments', 'openedExperiment', 4]]) {
    assert.equal(h.state.pagination.value[key].total, 2)
    assert.equal(h.state.pagination.value[key].count, size + 1)
    assert.deepEqual(ids(h.state.pagination.value[key].items), Array.from({ length: size }, (_, index) => index + 1))
    h.state[opened].value = 1
    h.state.changePage(key, 1)
    assert.equal(h.state[opened].value, null)
    assert.deepEqual(ids(h.state.pagination.value[key].items), [size + 1])
    h.state.changePage(key, 100)
    assert.equal(h.state.pagination.value[key].page, 2)
    h.state.changePage(key, -100)
    assert.equal(h.state.pagination.value[key].page, 1)
  }
  assert.deepEqual(h.writes(), [])
})

test('Redesign Vision: openModelView restricts forms, reacts to role revocation, and resets on section change', async t => {
  const h = await mounted(t, 'VisionPanel', { props: { isAdmin: false } })
  for (const view of ['register', 'dataset', 'experimentForm']) {
    h.state.openModelView(view)
    assert.equal(h.state.modelView.value, 'list')
  }
  h.state.openModelView('experiments')
  assert.equal(h.state.modelView.value, 'experiments')
  h.props.isAdmin = true; await h.flush()
  for (const view of ['register', 'dataset', 'experimentForm']) {
    h.state.openModelView(view)
    assert.equal(h.state.modelView.value, view)
  }
  h.props.isAdmin = false; await h.flush()
  assert.equal(h.state.modelView.value, 'list')
  h.props.isAdmin = true; await h.flush()
  h.state.openModelView('dataset'); h.state.section.value = 'records'; await h.flush()
  assert.equal(h.state.modelView.value, 'list')
  assert.deepEqual(h.writes(), []); assert.equal(h.modals.length, 0)
})

test('Redesign Growth: history has four-row pages and empty refreshed history clamps safely', async t => {
  const h = await mounted(t, 'GrowthPanel', { data: { growth: { items: rows(5) } } })
  assertPages(h.state, 'page', 'currentPage', 'pageCount', 'visibleItems', [1, 2, 3, 4], [5])
  h.data.growth = { items: [] }; await h.state.load()
  assert.equal(h.state.currentPage.value, 1)
  assert.equal(h.state.pageCount.value, 1)
  assert.deepEqual(ids(h.state.visibleItems.value), [])
  assert.equal(h.state.section.value, 'history')
  assert.deepEqual(h.writes(), [])
})

test('Redesign Knowledge: five-row search pages reset via real watcher and detail resolves selected document', async t => {
  const documents = rows(6).map(row => ({ ...row, name: `Guide-${row.id}`, source: row.id === 6 ? '机构规范' : '来源' }))
  const h = await mounted(t, 'KnowledgePanel', { data: { documents: { items: documents } } })
  assertPages(h.state, 'page', 'currentPage', 'pageCount', 'visibleDocuments', [1, 2, 3, 4, 5], [6])
  h.state.search.value = ' GUIDE-6 '; await h.flush()
  assert.equal(h.state.page.value, 1)
  assert.deepEqual(ids(h.state.visibleDocuments.value), [6])
  h.state.openDocument(h.state.visibleDocuments.value[0])
  assert.equal(h.state.view.value, 'document')
  assert.equal(h.state.currentDocument.value.id, 6)
  h.state.search.value = ' 机构 '; await h.flush()
  assert.deepEqual(ids(h.state.visibleDocuments.value), [6])
  h.state.search.value = 'missing'; await h.flush()
  assert.equal(h.state.pageCount.value, 1)
  assert.deepEqual(ids(h.state.visibleDocuments.value), [])
})

test('Redesign Knowledge: failed import stays in form; successful import returns to documents list', async t => {
  const file = { path: 'memory://guide.md', name: 'guide.md', size: 100 }
  let failUpload = true
  const h = await mounted(t, 'KnowledgePanel', {
    chooseFile: () => file, upload: () => { if (failUpload) throw new Error('解析失败'); return { id: 6 } },
    data: { documents: rows(6) }
  })
  h.state.section.value = 'documents'; h.state.view.value = 'import'; h.state.source.value = ' 实际来源 '
  await h.state.selectDocument(); await h.state.importDocument()
  assert.equal(h.state.view.value, 'import')
  assert.equal(h.state.actionError.value, '解析失败')
  assert.deepEqual(plain(h.state.selected.value), file)
  assert.equal(h.state.source.value, ' 实际来源 ')
  failUpload = false; await h.state.importDocument()
  assert.equal(h.state.section.value, 'documents'); assert.equal(h.state.view.value, 'list')
  assert.equal(h.state.selected.value, null); assert.equal(h.state.source.value, '')
  assert.equal(h.state.visibleDocuments.value.length, 5)
  assert.ok(h.events.some(event => event[0] === 'refresh'))
})

test('Redesign Reports: four reports/five archive rows, detail handlers and kind changes use actual state', async t => {
  const h = await mounted(t, 'ReportsPanel', { data: { archive: { report: rows(5), event: rows(6), growth: [{ id: 20, height_mm: 0 }] } } })
  assertPages(h.state, 'reportPage', 'currentReportPage', 'reportPages', 'visibleReports', [1, 2, 3, 4], [5])
  assertPages(h.state, 'recordPage', 'currentRecordPage', 'recordPages', 'visibleRecords', [1, 2, 3, 4, 5], [6])
  h.state.explanationOpen.value = true
  h.state.openReport(h.state.visibleReports.value[0])
  assert.equal(h.state.view.value, 'report'); assert.equal(h.state.currentReport.value.id, 5)
  assert.equal(h.state.opened.value[5], true); assert.equal(h.state.explanationOpen.value, false)
  h.state.openRecord(h.state.visibleRecords.value[0])
  assert.equal(h.state.view.value, 'record'); assert.equal(h.state.currentRecord.value.id, 6)
  h.state.changeKind({ detail: { value: '1' } })
  assert.equal(h.state.selectedKind.value, 'growth'); assert.equal(h.state.recordPage.value, 1)
  assert.equal(h.state.selectedRecord.value, null); assert.equal(h.state.view.value, 'list')
  assert.deepEqual(ids(h.state.visibleRecords.value), [20])
  assert.deepEqual(h.writes(), [])
})

test('Redesign Reports: openGenerator respects load/busy guards; cancel preserves explanation and successful generation opens detail', async t => {
  const report = { id: 30, date: '2026-11-20', period: 'day' }
  const h = await mounted(t, 'ReportsPanel', { data: { archive: { report: [report] } }, routes: {
    'POST /api/batches/7/reports?date=2026-11-20&period=day': report
  } })
  h.state.generationError.value = '保留错误'
  for (const [field, blocked, restored] of [['archiveLoaded', false, true], ['loading', true, false], ['generating', true, false], ['explaining', 30, null]]) {
    h.state[field].value = blocked; h.state.openGenerator()
    assert.equal(h.state.view.value, 'list'); assert.equal(h.state.generationError.value, '保留错误')
    h.state[field].value = restored
  }
  h.state.openGenerator()
  assert.equal(h.state.view.value, 'generate'); assert.equal(h.state.generationError.value, '')
  assert.deepEqual(h.writes(), [])
  h.state.date.value = report.date; h.state.explanations.value[30] = { answer: '原有解释' }
  h.reply(false); await h.state.generate()
  assert.equal(h.state.view.value, 'generate'); assert.equal(h.state.explanations.value[30].answer, '原有解释')
  assert.deepEqual(h.writes(), [])
  h.reply(true); await h.state.generate()
  assert.equal(h.writes().length, 1); assert.equal(h.modals.length, 2)
  assert.equal(h.state.section.value, 'reports'); assert.equal(h.state.view.value, 'report')
  assert.equal(h.state.currentReport.value.id, 30); assert.equal(h.state.explanations.value[30], undefined)
})

test('Redesign Settings: model entry is admin-only and summary projects four safe reactive readiness values', async t => {
  const h = await mounted(t, 'SettingsPanel', { props: { isAdmin: false }, data: { health: {
    database: 'ready', vision: { model_ready: false, reason: '待接入' }, model_ready: true,
    embedding: { ready: true, model: 'offline', path: 'PRIVATE-PATH' }, llm_configured: true,
    instance: 'PRIVATE-INSTANCE', fingerprint: 'PRIVATE-HASH', hardware: 'interfaces_only'
  } } })
  h.state.openSettings()
  assert.equal(h.state.view.value, 'home'); assert.equal(h.requests('/api/settings', 'GET').length, 0)
  assert.deepEqual(plain(h.state.summary.value), [
    { label: '数据库', value: '已就绪', ready: true }, { label: '视觉模型', value: '未就绪', ready: false },
    { label: '向量模型', value: '已就绪', ready: true }, { label: '生成服务', value: '已配置 · 待调用验证', ready: true }
  ])
  assert.equal(h.state.readyCount.value, 3)
  assert.deepEqual(plain(h.state.detailReadiness.value.map(row => row.label)), ['视觉模型说明', '向量模型说明', '向量模型名称', '硬件'])
  assert.equal(JSON.stringify([h.state.summary.value, h.state.detailReadiness.value]).includes('PRIVATE'), false)
  h.props.isAdmin = true; h.state.openSettings()
  assert.equal(h.state.view.value, 'models')
  h.state.health.value.vision.model_ready = true
  assert.equal(h.state.readyCount.value, 4)
  h.state.health.value = null
  assert.deepEqual(plain(h.state.summary.value), []); assert.equal(h.state.readyCount.value, 0)
  assert.deepEqual(h.writes(), [])
})

test('Redesign Index: five bottom entries activate their panels; secondary pages highlight workbench and activation scrolls to top', async t => {
  const h = panel(t, 'index'); await h.runHook('show')
  const bottom = nodes(h.render()).find(node => node.props?.class === 'bottom-nav')
  assert.ok(bottom)
  const buttons = nodes(bottom.children).filter(node => node.type === 'button')
  assert.deepEqual(plain(buttons.map(vnodeText)), ['首页', '控制', '巡检', '知识', '工作台'])
  for (const [index, key] of ['monitor', 'control', 'vision', 'knowledge', 'workbench'].entries()) {
    buttons[index].props.onClick()
    assert.equal(h.state.tab.value, key); assert.equal(h.state.bottomActive.value, key)
    assert.equal(h.state.secondaryPage.value, false)
  }
  for (const key of ['batches', 'growth', 'reports', 'settings']) {
    h.state.activate(key)
    assert.equal(h.state.secondaryPage.value, true); assert.equal(h.state.bottomActive.value, 'workbench')
    assert.equal(h.state.currentPanel.value.name, `../../components/${({ batches: 'Batch', growth: 'Growth', reports: 'Reports', settings: 'Settings' })[key]}Panel.vue`)
  }
  const scrolls = h.calls.filter(call => call.fn === 'pageScrollTo')
  assert.equal(scrolls.length, 9)
  assert.ok(scrolls.every(call => JSON.stringify(call.args) === JSON.stringify([{ scrollTop: 0, duration: 0 }])))
  const before = plain(h.calls)
  h.state.activate('not-a-module')
  assert.equal(h.state.tab.value, 'settings'); assert.deepEqual(plain(h.calls), before)
  const legacy = panel(t, 'index', { uni: { pageScrollTo: undefined } })
  assert.doesNotThrow(() => legacy.state.activate('growth'))
  assert.equal(legacy.state.bottomActive.value, 'workbench')
})

test('Redesign Index: actual model shortcut passes initialSection=models; ordinary inspection resets to detect', async t => {
  const h = panel(t, 'index'); await h.runHook('show')
  h.state.activate('workbench')
  button(h, '模型与任务视觉模型与数据管理').props.onClick()
  assert.equal(h.state.tab.value, 'vision'); assert.equal(h.state.visionStart.value, 'models')
  const vision = nodes(h.render()).find(node => node.type?.name === '../../components/VisionPanel.vue')
  assert.ok(vision)
  const initialSection = vision.props['initial-section'] ?? vision.props.initialSection
  assert.equal(initialSection, 'models')
  const target = await mounted(t, 'VisionPanel', { props: { initialSection } })
  assert.equal(target.state.section.value, 'models'); assert.equal(target.state.modelView.value, 'list')
  h.state.activate('vision')
  assert.equal(h.state.visionStart.value, 'detect')
  const ordinary = nodes(h.render()).find(node => node.type?.name === '../../components/VisionPanel.vue')
  assert.equal(ordinary.props['initial-section'] ?? ordinary.props.initialSection, 'detect')
  assert.deepEqual(h.writes(), []); assert.deepEqual(target.writes(), [])
})

function renderedPanelProps(h, name) {
  const component = nodes(h.render()).find(node => node.type?.name === `../../components/${name}.vue`)
  assert.ok(component, `Expected rendered component: ${name}`)
  return {
    batchId: component.props['batch-id'] ?? component.props.batchId,
    overview: component.props.overview,
    isAdmin: component.props['is-admin'] ?? component.props.isAdmin,
    initialSection: component.props['initial-section'] ?? component.props.initialSection
  }
}

test('Refinement Index: signed-out compiled render has the login form, no plant decoration or slogans', async t => {
  const h = panel(t, 'index', { api: { token: () => '', profile: () => null } })
  await h.runHook('show')
  const tree = h.render(), rendered = nodes(tree)
  assert.equal(h.state.authenticated.value, false)
  assert.ok(rendered.some(node => node.props?.class === 'login-form'))
  const classes = rendered.flatMap(node => String(node.props?.class || '').split(/\s+/))
  assert.deepEqual(classes.filter(name => name.startsWith('login-art') || name === 'plant' || name.startsWith('plant-')), [])
  assert.equal(rendered.some(node => ['plant', 'leaf', 'sprout'].includes(node.props?.name)), false)
  assert.equal(rendered.some(node => ['svg', 'image', 'img'].includes(node.type)), false)
  const text = vnodeText(tree)
  assert.ok(text.includes('账号登录'))
  for (const slogan of ['每一刻生长', '都尽在掌握', '你的随身种植工作区', '连接菌房与数据', '观察 · 记录 · 生长', '与桌面共用账号']) {
    assert.equal(text.includes(slogan), false, `Removed slogan must not render: ${slogan}`)
  }
  assert.deepEqual(h.calls, [])
  assert.equal(h.timers.size, 0)
})

test('Refinement Index: compiled account/password bindings and visibility button preserve entered credentials', t => {
  const h = panel(t, 'index', { api: { token: () => '', profile: () => null } })
  const fields = nodes(h.render()).filter(node => node.type === 'input')
  assert.equal(fields.length, 2)
  const account = fields.find(node => node.props?.placeholder === '请输入账号')
  const password = fields.find(node => node.props?.placeholder === '请输入密码')
  assert.ok(account); assert.ok(password)
  assert.equal(account.props.autocomplete, 'username')
  assert.equal(password.props.password, true, 'uni-app input masks the password via its password prop')
  assert.equal(button(h, '登录').props.disabled, true)
  account.props['onUpdate:modelValue']('  tester  ')
  password.props['onUpdate:modelValue']('private-password')
  assert.equal(h.state.username.value, '  tester  ')
  assert.equal(h.state.password.value, 'private-password')
  assert.equal(button(h, '登录').props.disabled, false)
  for (const [label, visible] of [['显示密码', true], ['隐藏密码', false]]) {
    const toggle = nodes(h.render()).find(node => node.type === 'button' && node.props?.['aria-label'] === label)
    assert.ok(toggle, `Expected password toggle: ${label}`)
    toggle.props.onClick()
    assert.equal(h.state.showPassword.value, visible)
    const updated = nodes(h.render()).find(node => node.type === 'input' && node.props?.placeholder === '请输入密码')
    assert.equal(updated.props.password, !visible)
    assert.equal(h.state.password.value, 'private-password')
  }
  assert.deepEqual(h.calls, [])
})

test('Refinement Index: rendered login/logout handlers retain session behavior and clear password visibility', async t => {
  const session = { token: 'new-session', user: { username: 'tester', role: 'admin' } }
  const h = panel(t, 'index', {
    api: { token: () => '', profile: () => null }, routes: { 'POST /api/auth/login': session }
  })
  await h.runHook('show')
  for (const field of nodes(h.render()).filter(node => node.type === 'input')) {
    field.props['onUpdate:modelValue'](field.props.autocomplete === 'username' ? ' tester ' : 'private-password')
  }
  nodes(h.render()).find(node => node.props?.['aria-label'] === '显示密码').props.onClick()
  await button(h, '登录').props.onClick()
  await h.flush()
  assert.deepEqual(plain(body(h.requests('/api/auth/login')[0])), { username: 'tester', password: 'private-password' })
  assert.deepEqual(h.calls.find(call => call.fn === 'saveSession').args, [session])
  assert.equal(h.state.authenticated.value, true)
  assert.equal(h.state.user.value.username, 'tester')
  assert.equal(h.state.password.value, '')
  assert.equal(h.state.showPassword.value, false)
  assert.equal(h.state.batchId.value, 7)
  assert.equal(h.timers.size, 1)
  assert.ok(vnodeText(h.render()).includes('工作概览'))
  h.state.activate('workbench')
  button(h, '退出登录').props.onClick()
  assert.equal(h.state.authenticated.value, false)
  assert.equal(h.state.user.value, null)
  assert.equal(h.state.batchId.value, null)
  assert.equal(h.state.showPassword.value, false)
  assert.equal(h.timers.size, 0)
  assert.ok(h.calls.some(call => call.fn === 'saveToken' && call.args[0] === ''))
  assert.ok(vnodeText(h.render()).includes('账号登录'))
  assert.equal(h.writes().length, 1)
})

test('Refinement Index: alarm summary click passes actual alarm props into ControlPanel initial section', async t => {
  const h = panel(t, 'index'); await h.runHook('show')
  button(h, '待处理告警0').props.onClick()
  assert.equal(h.state.tab.value, 'control')
  assert.equal(h.state.controlStart.value, 'alarms')
  const props = renderedPanelProps(h, 'ControlPanel')
  assert.equal(props.initialSection, 'alarms')
  assert.equal(props.batchId, 7)
  assert.equal(props.overview, h.state.overview.value)
  assert.equal(props.isAdmin, true)
  const target = await mounted(t, 'ControlPanel', { props })
  assert.equal(target.state.section.value, 'alarms')
  assert.equal(nodes(target.render()).find(node => Array.isArray(node.props?.items)).props.modelValue, 'alarms')
  assert.ok(vnodeText(target.render()).includes('暂无未结束告警'))
  assert.equal(h.timers.size, 0)
  assert.deepEqual(h.writes(), []); assert.deepEqual(target.writes(), [])
})

test('Refinement Index: scan summary click passes records into VisionPanel without changing model shortcut', async t => {
  const h = panel(t, 'index'); await h.runHook('show')
  button(h, '检测记录0').props.onClick()
  assert.equal(h.state.tab.value, 'vision')
  assert.equal(h.state.visionStart.value, 'records')
  const props = renderedPanelProps(h, 'VisionPanel')
  assert.equal(props.initialSection, 'records')
  assert.equal(props.batchId, 7)
  assert.equal(props.overview, h.state.overview.value)
  const target = await mounted(t, 'VisionPanel', { props })
  assert.equal(target.state.section.value, 'records')
  assert.equal(nodes(target.render()).find(node => Array.isArray(node.props?.items)).props.modelValue, 'records')
  h.state.activate('workbench')
  button(h, '模型与任务视觉模型与数据管理').props.onClick()
  assert.equal(renderedPanelProps(h, 'VisionPanel').initialSection, 'models')
  assert.deepEqual(h.writes(), []); assert.deepEqual(target.writes(), [])
})

test('Refinement Index: ordinary control activation after alarm shortcut resets actual child props to environment', async t => {
  const h = panel(t, 'index'); await h.runHook('show')
  button(h, '待处理告警0').props.onClick()
  assert.equal(renderedPanelProps(h, 'ControlPanel').initialSection, 'alarms')
  const bottom = nodes(h.render()).find(node => node.props?.class === 'bottom-nav')
  const control = nodes(bottom).find(node => node.type === 'button' && vnodeText(node) === '控制')
  assert.ok(control)
  control.props.onClick()
  assert.equal(h.state.tab.value, 'control')
  assert.equal(h.state.controlStart.value, 'environment')
  const props = renderedPanelProps(h, 'ControlPanel')
  assert.equal(props.initialSection, 'environment')
  const target = await mounted(t, 'ControlPanel', { props })
  assert.equal(target.state.section.value, 'environment')
  assert.equal(nodes(target.render()).find(node => Array.isArray(node.props?.items)).props.modelValue, 'environment')
  assert.equal(vnodeText(target.render()).includes('暂无未结束告警'), false)
  assert.deepEqual(h.writes(), []); assert.deepEqual(target.writes(), [])
})

test('Parity Insights: summary mounts from real stats endpoint without writes', async t => {
  const h = await mounted(t, 'InsightsPanel', { routes: { 'GET /api/stats/summary': { batches:{active:1,total:2}, devices:{online:1,total:2}, alarms_open:0, disease_today:{total:0,demo:0}, latest:[] } } })
  assert.equal(h.state.summary.value.batches.active, 1)
  assert.deepEqual(h.writes(), [])
})

test('Parity Disease: event filters and camera metadata mount without writes', async t => {
  const h = await mounted(t, 'DiseasePanel', { routes: {
    'GET /api/disease-events?batch_id=7&limit=5&offset=0': { items:[], total:0 },
    'GET /api/disease-codes': [], 'GET /api/cameras?include_archived=true': [], 'GET /api/orgs': [], 'GET /api/rooms': []
  } })
  assert.equal(h.state.events.value.length, 0)
  assert.deepEqual(h.writes(), [])
})

test('Parity Admin: registry tabs mount from shared endpoints without writes', async t => {
  const h = await mounted(t, 'AdminPanel', { routes: { 'GET /api/orgs': [], 'GET /api/rooms': [], 'GET /api/devices?include_archived=true': [], 'GET /api/disease-codes': [] } })
  assert.equal(h.state.tab.value, 'devices')
  assert.deepEqual(h.writes(), [])
})

test('Parity Hardware: workbench and RS485 request mount without writes', async t => {
  const h = await mounted(t, 'HardwarePanel', { routes: {
    'GET /api/hardware/workbench?batch_id=7': { batch:overview().batch, mode:'simulated', latest:null, checklist:[], commands:[], sessions:[] },
    'GET /api/hardware/rs485/request': { frame_hex:'03 03 00 00 00 05 84 2b' }
  } })
  assert.equal(h.state.requestFrame.value.frame_hex, '03 03 00 00 00 05 84 2b')
  assert.deepEqual(h.writes(), [])
})

test('Parity Annotation: empty dataset and training environment mount without writes', async t => {
  const h = await mounted(t, 'AnnotationPanel', { routes: {
    'GET /api/annotation/classes': { classes:[{id:0,code:'green_mold',name:'绿霉菌'}] },
    'GET /api/annotation/datasets': [],
    'GET /api/training/environment': { ultralytics_installed:true, base_model_exists:true },
    'GET /api/training/jobs': []
  } })
  assert.equal(h.state.datasets.value.length, 0)
  assert.equal(h.state.runtimeReady.value, true)
  assert.deepEqual(h.writes(), [])
})
