/** Discover inputs only after a user gesture and release the permission probe. */
export function microphoneError(error: unknown): string {
  const name = error instanceof Error || error instanceof DOMException ? error.name : ''
  const messages: Record<string, string> = {
    NotAllowedError: 'Нет разрешения на микрофон. Разрешите его в настройках сайта и браузера.',
    NotFoundError: 'Система не видит доступного микрофона. Проверьте устройство в настройках звука.',
    NotReadableError: 'Микрофон занят или недоступен. Проверьте настройки звука и закройте другие приложения записи.',
    OverconstrainedError: 'Выбранное устройство недоступно. Обновите список микрофонов.',
    SecurityError: 'Браузер запретил аудиозахват. Используйте localhost или HTTPS.',
  }
  return messages[name] ?? (error instanceof Error ? error.message : String(error))
}

export async function discoverAudioInputs(media: MediaDevices | undefined, secure: boolean): Promise<MediaDeviceInfo[]> {
  if (!secure || !media?.getUserMedia || !media?.enumerateDevices) {
    throw Error('Для микрофона откройте http://localhost:5173 или HTTPS (не HTTP по IP локальной сети).')
  }
  const probe = await media.getUserMedia({ audio: true })
  try {
    const inputs = (await media.enumerateDevices()).filter(device => device.kind === 'audioinput' && device.deviceId)
    const physical = inputs.filter(device => !['default', 'communications'].includes(device.deviceId))
    // Default/communications are aliases, not additional physical microphones.
    // If the browser exposes only aliases, keep one for a single-channel check.
    return physical.length ? physical : inputs.slice(0, 1)
  } finally {
    probe.getTracks().forEach(track => track.stop())
  }
}
