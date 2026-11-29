import { useEffect, useRef, useState } from 'react'

import {
    Phone,
    PhoneIncoming,
    PhoneOff,
    Mic,
    MicOff,
    Copy,
    Headphones,
    LogOut,
} from 'lucide-react'
import type { useVoiceCall } from './useVoiceCall'


import {
    generateRoomId,
    ROOM_PATTERN,
} from './types'

import type {
    CallRole,
    CallStatus,
} from './types'

import './calls.css'

interface CallPanelProps {
    role: CallRole
    voice: ReturnType<typeof useVoiceCall>
}
const statusLabels: Record<CallStatus, string> = {
    idle: 'Нет подключения',
    waiting: 'Ожидание собеседника',
    ready: 'Готов к звонку',
    ringing: 'Вызов',
    connecting: 'Установка соединения',
    connected: 'Разговор',
    ended: 'Звонок завершён',
    error: 'Ошибка соединения',
}

export function CallPanel({
    role,
    voice,
}: CallPanelProps) {

    const [roomId, setRoomId] = useState(
        () => new URLSearchParams(
            window.location.search,
        ).get('room') ?? '',
    )

    const [joined, setJoined] = useState(false)
    const [notice, setNotice] = useState('')

    const audioRef = useRef<HTMLAudioElement>(null)

    const isCaller = role === 'caller'

    const activeCall = [
        'ringing',
        'connecting',
        'connected',
    ].includes(voice.status)

    const canCall =
        isCaller
        && voice.peerOnline
        && ['ready', 'ended', 'error'].includes(
            voice.status,
        )

    const incoming =
        !isCaller && voice.status === 'ringing'

    function createRoom() {
        setRoomId(generateRoomId())
        setNotice('')
    }

    function joinRoom() {
        if (!ROOM_PATTERN.test(roomId)) {
            setNotice('Некорректный идентификатор комнаты')
            return
        }

        setNotice('')
        voice.connect(roomId, role)
        setJoined(true)
    }

    function leaveRoom() {
        voice.disconnect()
        setJoined(false)
        setNotice('')
    }

    async function copyRoom() {
        try {
            await navigator.clipboard.writeText(roomId)
            setNotice('Идентификатор скопирован')
        } catch {
            setNotice('Скопируйте идентификатор вручную')
        }
    }

    async function copyCallerLink() {
        const url = new URL('/caller', window.location.origin)

        url.searchParams.set('room', roomId)

        try {
            await navigator.clipboard.writeText(
                url.toString(),
            )

            setNotice('Ссылка для заявителя скопирована')
        } catch {
            setNotice('Не удалось скопировать ссылку')
        }
    }

    useEffect(() => {
        const audio = audioRef.current

        if (!audio) return

        audio.srcObject = voice.remoteStream

        if (voice.remoteStream) {
            void audio.play().catch(() => {
                setNotice(
                    'Нажмите воспроизведение для включения звука',
                )
            })
        }

        return () => {
            audio.srcObject = null
        }
    }, [voice.remoteStream])

    const minutes = Math.floor(voice.duration / 60)
        .toString()
        .padStart(2, '0')

    const seconds = (voice.duration % 60)
        .toString()
        .padStart(2, '0')

    return (
        <section className="voice-panel">

            <header className="voice-header">
                <div className="voice-icon">
                    {isCaller
                        ? <Phone size={24} />
                        : <Headphones size={24} />
                    }
                </div>

                <div>
                    <h2>
                        {isCaller
                            ? 'Связь с диспетчером'
                            : 'Голосовые вызовы'
                        }
                    </h2>

                    <p>Учебный голосовой канал</p>
                </div>
            </header>

            {!joined ? (
                <div className="voice-room-form">
                    <label htmlFor={`room-${role}`}>
                        Идентификатор комнаты
                    </label>

                    <input
                        id={`room-${role}`}
                        value={roomId}
                        onChange={event =>
                            setRoomId(
                                event.target.value.trim(),
                            )
                        }
                        placeholder="Введите идентификатор"
                    />

                    <div className="voice-actions">
                        <button
                            type="button"
                            className="voice-button voice-secondary"
                            onClick={createRoom}
                        >
                            Создать комнату
                        </button>

                        <button
                            type="button"
                            className="voice-button voice-primary"
                            onClick={joinRoom}
                            disabled={!ROOM_PATTERN.test(roomId)}
                        >
                            Подключиться
                        </button>
                    </div>
                </div>
            ) : (
                <>
                    <div className="voice-room-info">
                        <small>Комната</small>

                        <code>{roomId}</code>

                        <div className="voice-actions">
                            <button
                                className="voice-button voice-secondary"
                                onClick={() => void copyRoom()}
                            >
                                <Copy size={16} />
                                Копировать ID
                            </button>

                            {!isCaller && (
                                <button
                                    className="voice-button voice-secondary"
                                    onClick={() =>
                                        void copyCallerLink()
                                    }
                                >
                                    <Copy size={16} />
                                    Ссылка для заявителя
                                </button>
                            )}
                        </div>
                    </div>

                    <div className="voice-status">
                        <span
                            className={
                                voice.peerOnline
                                    ? 'voice-dot online'
                                    : 'voice-dot'
                            }
                        />

                        {voice.peerOnline
                            ? 'Собеседник в сети'
                            : 'Собеседник не подключён'
                        }
                    </div>

                    <div className="voice-current-state">
                        {incoming && (
                            <PhoneIncoming size={32} />
                        )}

                        <h3>
                            {incoming
                                ? 'Входящий звонок'
                                : isCaller
                                    && voice.status === 'ringing'
                                    ? 'Ожидание ответа'
                                    : statusLabels[voice.status]
                            }
                        </h3>

                        {voice.status === 'connected' && (
                            <div className="voice-timer">
                                {minutes}:{seconds}
                            </div>
                        )}
                    </div>

                    <div className="voice-actions">

                        {canCall && (
                            <button
                                className="voice-button voice-primary"
                                onClick={() => void voice.call()}
                            >
                                <Phone size={18} />
                                Позвонить
                            </button>
                        )}

                        {incoming && (
                            <>
                                <button
                                    className="voice-button voice-primary"
                                    onClick={() => void voice.accept()}
                                >
                                    <Phone size={18} />
                                    Принять
                                </button>

                                <button
                                    className="voice-button voice-danger"
                                    onClick={voice.reject}
                                >
                                    <PhoneOff size={18} />
                                    Отклонить
                                </button>
                            </>
                        )}

                        {voice.status === 'connected' && (
                            <button
                                className="voice-button voice-secondary"
                                onClick={voice.toggleMute}
                            >
                                {voice.muted
                                    ? <MicOff size={18} />
                                    : <Mic size={18} />
                                }

                                {voice.muted
                                    ? 'Включить микрофон'
                                    : 'Выключить микрофон'
                                }
                            </button>
                        )}

                        {activeCall && !incoming && (
                            <button
                                className="voice-button voice-danger"
                                onClick={voice.hangup}
                            >
                                <PhoneOff size={18} />
                                Завершить разговор
                            </button>
                        )}

                        <button
                            className="voice-button voice-secondary"
                            onClick={leaveRoom}
                        >
                            <LogOut size={16} />
                            Покинуть комнату
                        </button>
                    </div>

                    <audio
                        ref={audioRef}
                        autoPlay
                        playsInline
                        controls={Boolean(voice.remoteStream)}
                        hidden={!voice.remoteStream}
                    />
                </>
            )}

            {notice && (
                <p className="voice-notice" role="status">
                    {notice}
                </p>
            )}

            {voice.error && (
                <p className="voice-error" role="alert">
                    {voice.error}
                </p>
            )}

        </section>
    )
}