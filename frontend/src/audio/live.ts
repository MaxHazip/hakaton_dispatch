import type { AudioChunk, CallDetail, CallServerFrame, Speaker } from '../types/contracts'

export interface LiveCapture {
  stop(): void
  dispose(): void
}

interface Options {
  callId: string
  token: string
  speaker?: Speaker
  onSnapshot(detail: CallDetail): void
  onError(message: string): void
}

function base64(buffer: ArrayBuffer): string {
  return btoa(String.fromCharCode(...new Uint8Array(buffer)))
}

/** One microphone, one authenticated socket, a bounded ACK-driven queue. */
export async function startLiveCapture(options: Options): Promise<LiveCapture> {
  const speaker = options.speaker ?? 'caller'
  const microphone = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1 } })
  let context: AudioContext | undefined
  let socket: WebSocket | undefined
  let worklet: AudioWorkletNode | undefined
  let ping: ReturnType<typeof setInterval> | undefined
  let retry: ReturnType<typeof setTimeout> | undefined
  let ackTimer: ReturnType<typeof setTimeout> | undefined
  let readyTimer: ReturnType<typeof setTimeout> | undefined
  let stopping = false, ended = false, disposed = false, ready = false, normal = false, inFlight = false
  let seq = 0, time = 0
  const pending: AudioChunk[] = []
  function stopMedia() {
    microphone.getTracks().forEach(track => track.stop())
    if (context && context.state !== 'closed') void context.close()
  }
  function dispose() {
    if (disposed) return
    disposed = true
    clearInterval(ping); clearTimeout(retry); clearTimeout(readyTimer); clearTimeout(ackTimer)
    stopMedia()
    if (socket && socket.readyState < WebSocket.CLOSING) socket.close()
    pending.length = 0
  }
  function fail(message: string) {
    if (!disposed && !normal) options.onError(message)
    dispose()
  }
  function send(frame: unknown) {
    if (socket?.readyState === WebSocket.OPEN) socket.send(JSON.stringify(frame))
  }
  function pump() {
    if (!ready || disposed || inFlight) return
    if (pending.length) {
      inFlight = true
      send({ type: 'audio.chunk', data: pending[0] })
      ackTimer = setTimeout(() => fail('Сервер не подтвердил аудиочанк'), 15000)
    } else if (stopping && ended) {
      send({ type: 'audio.end' })
      ended = false
    }
  }
  try {
    context = new AudioContext({ sampleRate: 16000 })
    if (context.sampleRate !== 16000) throw new Error('Браузер не поддержал 16 кГц')
    await context.audioWorklet.addModule('/live-pcm.js')
    worklet = new AudioWorkletNode(context, 'live-pcm')
    const source = context.createMediaStreamSource(microphone)
    const mute = context.createGain()
    mute.gain.value = 0
    worklet.connect(mute).connect(context.destination)
    worklet.port.onmessage = ({ data }) => {
      if (disposed || normal) return
      if (data.stopped) { ended = true; stopMedia(); pump(); return }
      if (!(data.pcm instanceof ArrayBuffer)) return
      if (pending.length >= 10) { fail('Распознавание не успевает за микрофоном; используйте ручной режим'); return }
      const chunk: AudioChunk = { call_id: options.callId, speaker, seq: seq++, start_ms: time,
        pcm_s16le_b64: base64(data.pcm) }
      time += data.pcm.byteLength / 32
      pending.push(chunk)
      pump()
    }
    const url = new URL(`/ws/v1/calls/${options.callId}`, location.href)
    url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:'
    socket = new WebSocket(url)
    socket.onopen = () => send({ type: 'auth', access_token: options.token })
    socket.onclose = () => { if (!disposed && !normal) fail('Соединение разорвано; проверьте состояние вызова') }
    socket.onerror = () => fail('Ошибка подключения аудиопотока')
    socket.onmessage = ({ data }) => {
      let frame: CallServerFrame
      try { frame = JSON.parse(data) as CallServerFrame } catch { fail('Некорректный ответ сервера'); return }
      if (frame.type === 'call.ready') {
        if (frame.next_seq[speaker] !== 0) { fail('Начните новый учебный вызов'); return }
        ready = true
      } else if (frame.type === 'call.snapshot') {
        options.onSnapshot(frame.data)
        if (frame.data.speech_status === 'failed') { fail('Распознавание недоступно; возможен ручной режим'); return }
        if (frame.data.speech_status === 'complete' || frame.data.call.status !== 'active') {
          normal = true; dispose(); return
        }
        if (ready && !ping && !stopping) {
          clearTimeout(readyTimer)
          source.connect(worklet!)
          void context!.resume().catch(() => fail('Не удалось запустить микрофон'))
          ping = setInterval(() => send({ type: 'ping' }), 20000)
        }
      } else if (frame.type === 'audio.ack' && pending.length && frame.speaker === speaker) {
        if (frame.seq !== pending[0].seq || frame.next_seq !== frame.seq + 1) { fail('Нарушена последовательность ACK'); return }
        clearTimeout(retry)
        clearTimeout(ackTimer)
        pending.shift(); inFlight = false; pump()
      } else if (frame.type === 'error') {
        if (frame.error.code === 'AUDIO_BACKPRESSURE' && pending.length) {
          clearTimeout(retry)
          clearTimeout(ackTimer)
          retry = setTimeout(() => { inFlight = false; pump() }, 250)
        } else fail(frame.error.message)
      }
    }
    readyTimer = setTimeout(() => fail('Сервер не подтвердил готовность аудиопотока'), 10000)
    return { stop() { if (!stopping && !disposed) { stopping = true; worklet!.port.postMessage('stop') } }, dispose }
  } catch (error) {
    dispose(); throw error
  }
}
