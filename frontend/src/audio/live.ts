import type { AudioChunk, CallDetail, CallServerFrame, Speaker } from '../types/contracts'

export interface LiveCapture {
  stop(): void
  dispose(): void
}

interface BaseOptions {
  callId: string
  token: string
  onSnapshot(detail: CallDetail): void
  onError(message: string): void
}
type Options = BaseOptions & (
    | {
        devices: Record<Speaker, string>
        replay?: never
        callerOnly?: never
        streams?: never
    }
    | {
        replay: Record<Speaker, ArrayBuffer>
        devices?: never
        callerOnly?: never
        streams?: never
    }
    | {
        callerOnly: string
        devices?: never
        replay?: never
        streams?: never
    }
    | {
        streams: Record<Speaker, MediaStream>
        devices?: never
        replay?: never
        callerOnly?: never
    }
)

function base64(buffer: ArrayBuffer): string {
  return btoa(String.fromCharCode(...new Uint8Array(buffer)))
}

/** Two distinct microphones, one authenticated socket, independent channel counters. */
export async function startLiveCapture(options: Options): Promise<LiveCapture> {
  const speakers: Speaker[] = options.callerOnly !== undefined ? ['caller'] : ['caller', 'dispatcher']
  if (options.callerOnly !== undefined && !options.callerOnly) throw Error('Выберите микрофон заявителя')
  if (options.devices && (!options.devices.caller || !options.devices.dispatcher || options.devices.caller === options.devices.dispatcher)) {
    throw new Error('Выберите два разных микрофона')
  }
  if (options.replay && (options.replay.caller.byteLength !== options.replay.dispatcher.byteLength ||
      options.replay.caller.byteLength < 640 || options.replay.caller.byteLength > 720000 * 32 || options.replay.caller.byteLength % 32)) {
    throw new Error('Дорожки WAV должны иметь одинаковую допустимую длительность')
  }
  const microphones: MediaStream[] = []
  const ownedStreams: MediaStream[] = []
  let context: AudioContext | undefined
  let socket: WebSocket | undefined
  const channels: { speaker: Speaker; source: MediaStreamAudioSourceNode; worklet: AudioWorkletNode }[] = []
  const stopped = new Set<Speaker>()
  let ping: ReturnType<typeof setInterval> | undefined
  let retry: ReturnType<typeof setTimeout> | undefined
  let ackTimer: ReturnType<typeof setTimeout> | undefined
  let readyTimer: ReturnType<typeof setTimeout> | undefined
  let replayTimer: ReturnType<typeof setTimeout> | undefined
  let stopping = false, ended = false, disposed = false, ready = false, normal = false, inFlight = false
  const next = { caller: { seq: 0, time: 0 }, dispatcher: { seq: 0, time: 0 } }
  const pending: AudioChunk[] = []
  function stopMedia() {
    ownedStreams.forEach(stream => {
        stream.getTracks().forEach(track => {
            track.stop()
        })
    })

    channels.forEach(({ source, worklet }) => {
        source.disconnect()
        worklet.disconnect()
        worklet.port.onmessage = null
    })

    if (context && context.state !== 'closed') {
        void context.close()
    }
}
  function dispose() {
    if (disposed) return
    disposed = true
    clearInterval(ping); clearTimeout(retry); clearTimeout(readyTimer); clearTimeout(ackTimer); clearTimeout(replayTimer)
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
  function enqueue(speaker: Speaker, pcm: ArrayBuffer) {
    if (disposed || normal) return
    if (pending.length >= 20) { fail('Распознавание не успевает за аудио; используйте ручной режим'); return }
    const counter = next[speaker]
    pending.push({ call_id: options.callId, speaker, seq: counter.seq++, start_ms: counter.time,
      pcm_s16le_b64: base64(pcm) })
    counter.time += pcm.byteLength / 32
    pump()
  }
  function replayNext() {
    if (!options.replay || disposed || stopping) return
    const start = next.caller.time * 32, remaining = options.replay.caller.byteLength - start
    if (!remaining) { stopping = true; ended = true; pump(); return }
    const length = remaining <= 8000 + 640 ? remaining : 8000
    for (const speaker of speakers) enqueue(speaker, options.replay[speaker].slice(start, start + length))
    if (!disposed) replayTimer = setTimeout(replayNext, length / 32)
  }
  try {
    if (
        options.streams
        || options.devices
        || options.callerOnly !== undefined
    ) {
        if (options.streams) {
            for (const speaker of speakers) {
                const stream = options.streams[speaker]

                const hasAudio = stream.getAudioTracks()
                    .some(track => track.readyState === 'live')

                if (!hasAudio) {
                    throw new Error(
                        `Нет аудиодорожки: ${speaker}`,
                    )
                }

                microphones.push(stream)
            }
        } else {
            for (const speaker of speakers) {
                const deviceId =
                    options.callerOnly
                    ?? options.devices![speaker]

                const stream =
                    await navigator.mediaDevices.getUserMedia({
                        audio: {
                            deviceId: { exact: deviceId },
                            channelCount: 1,
                        },
                    })

                if (disposed) {
                    stream.getTracks().forEach(track => {
                        track.stop()
                    })

                    throw new Error('Захват аудио прерван')
                }

                microphones.push(stream)
                ownedStreams.push(stream)

                stream.getAudioTracks().forEach(track => {
                    track.addEventListener('ended', () => {
                        fail(
                            'Микрофон отключён; проверьте состояние вызова',
                        )
                    })
                })
            }

            const physicalIds = microphones.map(
                stream =>
                    stream.getAudioTracks()[0]
                        ?.getSettings().deviceId,
            )

            if (
                physicalIds[0]
                && physicalIds[0] === physicalIds[1]
            ) {
                throw new Error(
                    'Выберите два разных физических микрофона',
                )
            }
        }
    context = new AudioContext({ sampleRate: 16000 })
    if (context.sampleRate !== 16000) throw new Error('Браузер не поддержал 16 кГц')
    await context.suspend()
    await context.audioWorklet.addModule('/live-pcm.js')
    const mute = context.createGain()
    mute.gain.value = 0
    mute.connect(context.destination)
    for (const [index, speaker] of speakers.entries()) {
      const worklet = new AudioWorkletNode(context, 'live-pcm')
      const source = context.createMediaStreamSource(microphones[index])
      worklet.connect(mute)
      channels.push({ speaker, source, worklet })
      worklet.port.onmessage = ({ data }) => {
        if (disposed || normal) return
        if (data.stopped) {
          stopped.add(speaker)
          if (stopped.size === speakers.length) { ended = true; stopMedia(); pump() }
          return
        }
        if (!(data.pcm instanceof ArrayBuffer)) return
        enqueue(speaker, data.pcm)
      }
    }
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
        if (speakers.some(speaker => frame.next_seq[speaker] !== 0)) { fail('Начните новый учебный вызов'); return }
        ready = true
      } else if (frame.type === 'call.snapshot') {
        options.onSnapshot(frame.data)
        if (frame.data.speech_status === 'failed') { fail('Распознавание недоступно; возможен ручной режим'); return }
        if (frame.data.speech_status === 'complete' || frame.data.call.status !== 'active') {
          normal = true; dispose(); return
        }
        if (ready && !ping && !stopping) {
          clearTimeout(readyTimer)
          ping = setInterval(() => send({ type: 'ping' }), 20000)
          if (options.replay) replayNext()
          else {
            channels.forEach(({ source, worklet }) => source.connect(worklet))
            void context!.resume().catch(() => fail('Не удалось запустить микрофоны'))
          }
        }
      } else if (frame.type === 'audio.ack' && pending.length) {
        if (frame.speaker !== pending[0].speaker || frame.seq !== pending[0].seq || frame.next_seq !== frame.seq + 1) { fail('Нарушена последовательность ACK'); return }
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
    return { stop() { if (!stopping && !disposed) {
      if (!ping) { fail('Аудиопоток ещё не запущен'); return }
      stopping = true
      if (options.replay) { clearTimeout(replayTimer); ended = true; pump() }
      else channels.forEach(({worklet}) => worklet.port.postMessage('stop'))
    } }, dispose }
  } catch (error) {
    dispose(); throw error
  }
}
