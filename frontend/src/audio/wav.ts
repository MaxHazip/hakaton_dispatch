/** Strict local reader for synthetic mono PCM16 16 kHz WAV; no decoding of other formats. */
export function readPcmWav(buffer: ArrayBuffer): ArrayBuffer {
  const view = new DataView(buffer)
  const tag = (offset: number) => String.fromCharCode(...new Uint8Array(buffer, offset, 4))
  if (buffer.byteLength < 44 || tag(0) !== 'RIFF' || tag(8) !== 'WAVE' || view.getUint32(4, true) + 8 !== buffer.byteLength) {
    throw new Error('Некорректный WAV')
  }
  let valid = false, pcm: ArrayBuffer | undefined
  for (let offset = 12; offset + 8 <= buffer.byteLength;) {
    const name = tag(offset), length = view.getUint32(offset + 4, true), start = offset + 8
    const end = start + length
    if (end > buffer.byteLength) throw new Error('WAV повреждён')
    if (name === 'fmt ') {
      if (length < 16 || valid || view.getUint16(start, true) !== 1 || view.getUint16(start + 2, true) !== 1 ||
        view.getUint32(start + 4, true) !== 16000 || view.getUint32(start + 8, true) !== 32000 ||
        view.getUint16(start + 12, true) !== 2 || view.getUint16(start + 14, true) !== 16) throw new Error('Нужен WAV PCM16 mono 16 кГц')
      valid = true
    } else if (name === 'data') {
      if (pcm) throw new Error('Повторный WAV data')
      if (length < 640 || length > 720000 * 32 || length % 32 !== 0) throw new Error('WAV должен содержать от 20 мс до 12 минут целых миллисекунд PCM')
      pcm = buffer.slice(start, end)
    }
    offset = end + length % 2
  }
  if (!valid || !pcm) throw new Error('Нет PCM данных WAV')
  return pcm
}
