import type { AudioChunk, CallDetail, CallServerFrame, Speaker, WSTranscriptPartial } from '../types/contracts'

export interface LiveCapture {
  stop(): void
  dispose(): void
}

interface BaseOptions {
  callId: string
  token: string
  onPartial?(partial: WSTranscriptPartial): void
  onClearPartials?(callId: string): void
  onMetrics?(metrics: AudioMetrics): void
  onBacklog?(delayed: boolean): void
  onSnapshot(detail: CallDetail): void
  onError(message: string): void
}

interface AudioMetrics {
  chunks: number
  pending: number
  queuePeak: number
  pcmMsPerSecond: number
  ackMeanMs: number
  ackMaxMs: number
  captureToAckMaxMs: number
  backpressure: number
  levels: Partial<Record<Speaker, { rmsDbfs: number; peakDbfs: number; clippedPct: number; zeroPct: number }>>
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
  let snapshot: CallDetail | undefined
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
  let delayed = false
  function setDelayed(value: boolean) {
    if (delayed === value) return
    delayed = value
    options.onBacklog?.(value)
  }
  const next = { caller: { seq: 0, time: 0 }, dispatcher: { seq: 0, time: 0 } }
  const pending: { chunk: AudioChunk; capturedAt: number }[] = []
  let beganAt: number | undefined
  let chunks = 0, audioMs = 0, queuePeak = 0, backpressure = 0
  let sentAt = 0, ackCount = 0, ackTotalMs = 0, ackMaxMs = 0, captureToAckMaxMs = 0
  const emptyLevels = () => ({ samples: 0, energy: 0, peak: 0, clipped: 0, zeros: 0 })
  const levels = { caller: emptyLevels(), dispatcher: emptyLevels() }
  function measure(speaker: Speaker, pcm: ArrayBuffer) {
    const state = levels[speaker]
    const samples = new DataView(pcm)
    for (let offset = 0; offset < samples.byteLength; offset += 2) {
      const sample = samples.getInt16(offset, true)
      state.samples++
      state.energy += (sample / 32768) ** 2
      state.peak = Math.max(state.peak, Math.abs(sample) / 32768)
      if (Math.abs(sample) >= 32760) state.clipped++
      if (sample === 0) state.zeros++
    }
  }
  function reportMetrics() {
    if (beganAt === undefined) return
    const audioLevels: AudioMetrics['levels'] = {}
    for (const speaker of speakers) {
      const state = levels[speaker]
      if (!state.samples) continue
      const dbfs = (amplitude: number) => Math.round(20 * Math.log10(Math.max(amplitude, 0.000001)) * 10) / 10
      audioLevels[speaker] = {
        rmsDbfs: dbfs(Math.sqrt(state.energy / state.samples)),
        peakDbfs: dbfs(state.peak),
        clippedPct: Math.round(state.clipped / state.samples * 10000) / 100,
        zeroPct: Math.round(state.zeros / state.samples * 10000) / 100,
      }
      levels[speaker] = emptyLevels()
    }
    const metrics = {
      chunks, pending: pending.length, queuePeak, backpressure,
      pcmMsPerSecond: Math.round(audioMs * 1000 / Math.max(1, performance.now() - beganAt)),
      ackMeanMs: Math.round(ackTotalMs / Math.max(1, ackCount)),
      ackMaxMs: Math.round(ackMaxMs),
      captureToAckMaxMs: Math.round(captureToAckMaxMs),
      levels: audioLevels,
    }
    console.debug('[audio-stream]', metrics)
    options.onMetrics?.(metrics)
  }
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
    reportMetrics()
    clearInterval(ping); clearTimeout(retry); clearTimeout(readyTimer); clearTimeout(ackTimer); clearTimeout(replayTimer)
    stopMedia()
    if (socket && socket.readyState < WebSocket.CLOSING) socket.close()
    pending.length = 0
    setDelayed(false)
    options.onClearPartials?.(options.callId)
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
      sentAt = performance.now()
      send({ type: 'audio.chunk', data: pending[0].chunk })
      ackTimer = setTimeout(() => fail('Сервер не подтвердил аудиочанк'), 15000)
    } else if (stopping && ended) {
      send({ type: 'audio.end' })
      ended = false
    }
  }
  function enqueue(speaker: Speaker, pcm: ArrayBuffer) {
    if (disposed || normal) return
    // Retain up to a minute of two-channel PCM during temporary server backpressure.
    if (pending.length >= 480) { fail('Буфер аудио заполнен: сервер длительно не успевает обработать запись'); return }
    const counter = next[speaker]
    const capturedAt = performance.now()
    beganAt ??= capturedAt
    measure(speaker, pcm)
    pending.push({ capturedAt, chunk: { call_id: options.callId, speaker, seq: counter.seq++, start_ms: counter.time,
      pcm_s16le_b64: base64(pcm) } })
    if (pending.length >= 20) setDelayed(true)
    chunks++
    audioMs += pcm.byteLength / 32
    queuePeak = Math.max(queuePeak, pending.length)
    counter.time += pcm.byteLength / 32
    pump()
  }
  function replayNext() {
    if (!options.replay || disposed || stopping) return
    const start = next.caller.time * 32, remaining = options.replay.caller.byteLength - start
    if (!remaining) {
      stopping = true
      ended = true
      options.onClearPartials?.(options.callId)
      pump()
      return
    }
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
                            echoCancellation: true,
                            noiseSuppression: true,
                            autoGainControl: true,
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
      // Explicit mono downmix also handles a stereo WebRTC track.
      const worklet = new AudioWorkletNode(context, 'live-pcm', {
        channelCount: 1,
        channelCountMode: 'explicit',
        channelInterpretation: 'speakers',
      })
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
      if (disposed) return
      let frame: CallServerFrame
      try { frame = JSON.parse(data) as CallServerFrame } catch { fail('Некорректный ответ сервера'); return }
      if (frame.type === 'call.ready') {
        if (speakers.some(speaker => frame.next_seq[speaker] !== 0)) { fail('Начните новый учебный вызов'); return }
        ready = true
      } else if (frame.type === 'transcript.partial') {
        if (!stopping && snapshot?.speech_status === 'open' && snapshot.call.status === 'active'
            && frame.call_id === options.callId && speakers.includes(frame.speaker)) {
          options.onPartial?.(frame)
        }
      } else if (frame.type === 'call.snapshot') {
        if (snapshot && frame.data.revision < snapshot.revision) return
        snapshot = frame.data
        options.onSnapshot(snapshot)
        if (snapshot.speech_status !== 'open' || snapshot.call.status !== 'active') {
          options.onClearPartials?.(options.callId)
        }
        if (frame.data.speech_status === 'complete' || frame.data.call.status !== 'active') {
          normal = true; dispose(); return
        }
        if (frame.data.speech_status === 'failed') { fail('Распознавание недоступно; возможен ручной режим'); return }
        if (ready && !ping && !stopping) {
          clearTimeout(readyTimer)
          ping = setInterval(() => { send({ type: 'ping' }); reportMetrics() }, 20000)
          if (options.replay) replayNext()
          else {
            channels.forEach(({ source, worklet }) => source.connect(worklet))
            void context!.resume().catch(() => fail('Не удалось запустить микрофоны'))
          }
        }
      } else if (frame.type === 'audio.ack' && pending.length) {
        const { chunk, capturedAt } = pending[0]
        if (frame.speaker !== chunk.speaker || frame.seq !== chunk.seq || frame.next_seq !== frame.seq + 1) { fail('Нарушена последовательность ACK'); return }
        const now = performance.now()
        const ackMs = now - sentAt
        ackCount++
        ackTotalMs += ackMs
        ackMaxMs = Math.max(ackMaxMs, ackMs)
        captureToAckMaxMs = Math.max(captureToAckMaxMs, now - capturedAt)
        clearTimeout(retry)
        clearTimeout(ackTimer)
        pending.shift()
        if (!pending.length) setDelayed(false)
        inFlight = false; pump()
      } else if (frame.type === 'error') {
        if (frame.error.code === 'AUDIO_BACKPRESSURE' && pending.length) {
          backpressure++
          setDelayed(true)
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
      options.onClearPartials?.(options.callId)
      if (options.replay) { clearTimeout(replayTimer); ended = true; pump() }
      else channels.forEach(({worklet}) => worklet.port.postMessage('stop'))
    } }, dispose }
  } catch (error) {
    dispose(); throw error
  }
}
