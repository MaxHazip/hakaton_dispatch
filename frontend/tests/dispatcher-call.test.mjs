import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import ts from 'typescript'
import { CallRequestError } from '../src/calls/callApi.ts'

const source = readFileSync(new URL('../src/calls/DispatcherCall.tsx', import.meta.url), 'utf8')
const { outputText } = ts.transpileModule(source, { compilerOptions: {
  jsx: ts.JsxEmit.ReactJSX, module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022,
} })

function fixture() {
  const hooks = []
  const effects = []
  let hook = 0
  const useEffect = (setup, dependencies) => {
    const index = hook++
    const previous = hooks[index]
    if (previous && dependencies.every((value, i) => Object.is(value, previous.dependencies[i]))) return
    effects.push(() => {
      previous?.cleanup?.()
      hooks[index] = { dependencies, cleanup: setup() }
    })
  }
  const react = {
    useState(value) {
      const index = hook++
      if (!(index in hooks)) hooks[index] = value
      return [hooks[index], next => { hooks[index] = next }]
    },
    useRef(value) { return hooks[hook++] ??= { current: value } },
    useEffect,
    useLayoutEffect: useEffect,
  }
  const remoteStream = {}
  const voice = { status: 'connected', remoteStream, getStreams: () => ({ remote: remoteStream, local: {} }) }
  const started = []
  const created = []
  const errors = []
  const callApi = {
    CallRequestError,
    async ensureShift() {},
    async createVoiceCall() {
      created.push('new')
      if (errors.length) throw await errors.shift()
      return { call: { id: 'new', status: 'active' }, speech_status: 'open', revision: 0 }
    },
  }
  const modules = {
    react,
    'react/jsx-runtime': { jsx() {}, jsxs() {} },
    './CallPanel': {},
    './useVoiceCall': { useVoiceCall: () => voice },
    './callApi': callApi,
    '../audio/live': { async startLiveCapture(options) {
      const capture = { options, stopped: 0, disposed: 0, stop() { this.stopped++ }, dispose() { this.disposed++ } }
      started.push(capture)
      return capture
    } },
  }
  const exports = {}
  new Function('require', 'exports', outputText)(name => modules[name], exports)
  const cleared = []
  const props = {
    token: 'test', detail: null, onPartial() {}, onClearPartials: id => cleared.push(id),
    setDetail: next => { props.detail = typeof next === 'function' ? next(props.detail) : next },
  }
  async function render(detail) {
    props.detail = detail
    hook = 0
    exports.DispatcherCall(props)
    effects.splice(0).forEach(run => run())
    await new Promise(resolve => setImmediate(resolve))
  }
  return { render, started, created, errors, props, cleared }
}

const previous = status => ({ call: { id: 'previous', status }, speech_status: 'complete', revision: 1 })

test('starts AI when REST accepts a new call despite the stale active Workspace snapshot', async () => {
  const app = fixture()
  await app.render(previous('active'))
  assert.deepEqual(app.created, ['new'])
  assert.equal(app.started[0]?.options.callId, 'new')
  await app.render(app.props.detail)
  assert.deepEqual(app.created, ['new'])
})

for (const status of ['cancelled', 'completed']) {
  test(`waits on actual CALL_ACTIVE and starts once when the previous call is ${status}`, async () => {
    const app = fixture()
    app.errors.push(new CallRequestError('Active call', 'CALL_ACTIVE'))
    await app.render(previous('active'))
    assert.equal(app.created.length, 1)
    assert.equal(app.started.length, 0)

    await app.render({ ...previous('active'), revision: 2 })
    assert.equal(app.created.length, 1)
    await app.render(previous(status))
    assert.equal(app.created.length, 2)
    assert.equal(app.started[0]?.options.callId, 'new')

    const call = app.props.detail
    await app.render({ ...call, call: { ...call.call, status }, speech_status: 'complete' })
    assert.equal(app.started[0].disposed, 1)
    assert.equal(app.created.length, 2)
  })
}

test('retries when the terminal snapshot arrives before the outstanding conflict response', async () => {
  const app = fixture()
  let settleConflict
  app.errors.push(new Promise(resolve => { settleConflict = resolve }))
  await app.render(previous('active'))
  await app.render(previous('cancelled'))
  assert.equal(app.created.length, 1)

  settleConflict(new CallRequestError('Active call', 'CALL_ACTIVE'))
  await app.render(previous('cancelled'))
  assert.equal(app.created.length, 2)
  assert.equal(app.started.length, 1)
})
