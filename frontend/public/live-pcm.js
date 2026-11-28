// AudioContext is configured to 16 kHz; emit 250 ms PCM16 little-endian frames.
class LivePcm extends AudioWorkletProcessor {
  constructor() {
    super()
    this.samples = new Float32Array(4000)
    this.used = 0
    this.stopped = false
    this.port.onmessage = ({ data }) => {
      if (data !== 'stop' || this.stopped) return
      this.stopped = true
      if (this.used) {
        // The wire format requires whole milliseconds and at least 20 ms.
        const padded = Math.max(320, Math.ceil(this.used / 16) * 16)
        this.samples.fill(0, this.used, padded)
        this.emit(padded)
      }
      this.port.postMessage({ stopped: true })
    }
  }
  emit(count) {
    const bytes = new ArrayBuffer(count * 2)
    const view = new DataView(bytes)
    for (let i = 0; i < count; i++) {
      const value = Math.max(-1, Math.min(1, this.samples[i]))
      view.setInt16(i * 2, value < 0 ? value * 32768 : value * 32767, true)
    }
    this.port.postMessage({ pcm: bytes }, [bytes])
    this.used = 0
  }
  process(inputs) {
    if (this.stopped) return false
    const channel = inputs[0]?.[0]
    if (channel) for (const sample of channel) {
      this.samples[this.used++] = sample
      if (this.used === 4000) this.emit(4000)
    }
    return true
  }
}
registerProcessor('live-pcm', LivePcm)
