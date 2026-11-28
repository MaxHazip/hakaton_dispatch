import {
    useCallback,
    useEffect,
    useRef,
    useState,
} from 'react'

import { SignalingClient } from './signaling'
import { VoicePeer } from './webrtc'

import type {
    CallRole,
    CallStatus,
    SignalMessage,
} from './types'
export function useVoiceCall() {
    const [status, setStatus] =
        useState<CallStatus>('idle')

    const [peerOnline, setPeerOnline] = useState(false)
    const [muted, setMuted] = useState(false)
    const [error, setError] = useState('')
    const [duration, setDuration] = useState(0)

    const [remoteStream, setRemoteStream] =
        useState<MediaStream | null>(null)

    const signaling = useRef<SignalingClient | null>(null)
    const peer = useRef<VoicePeer | null>(null)

    const role = useRef<CallRole>('caller')
    const phase = useRef<CallStatus>('idle')
    const online = useRef(false)

    const sessionVersion = useRef(0)
    const callVersion = useRef(0)

    const queue = useRef<Promise<void>>(Promise.resolve())

    function changeStatus(next: CallStatus) {
        phase.current = next
        setStatus(next)
    }

    function changeOnline(value: boolean) {
        online.current = value
        setPeerOnline(value)
    }

    function closePeer() {
        callVersion.current++

        peer.current?.close()
        peer.current = null

        setRemoteStream(null)
        setMuted(false)
        setDuration(0)
    }

    function send(type: string, data?: unknown) {
        if (!signaling.current) {
            throw new Error('Нет соединения с сервером')
        }

        signaling.current.send(type, data)
    }

    function fail(message: string) {
        setError(message)

        try {
            if (signaling.current?.isConnected()) {
                send('call.hangup')
            }
        } catch {
            // Соединение уже закрыто.
        }

        closePeer()
        changeStatus('error')
    }

    async function createPeer(): Promise<VoicePeer | null> {
        const version = ++callVersion.current

        const connection = new VoicePeer({
            onCandidate(candidate) {
                if (peer.current !== connection) return

                try {
                    send('webrtc.ice', candidate)
                } catch {
                    fail('Не удалось передать ICE-кандидат')
                }
            },

            onRemoteStream(stream) {
                if (peer.current === connection) {
                    setRemoteStream(stream)
                }
            },

            onState(state) {
                if (peer.current !== connection) return

                if (state === 'connected') {
                    changeStatus('connected')
                }

                if (state === 'failed') {
                    fail('Не удалось установить голосовую связь')
                }
            },
        })

        peer.current = connection

        try {
            await connection.initialize()
        } catch (err) {
            if (version !== callVersion.current) {
                connection.close()
                return null
            }

            throw err
        }

        if (
            version !== callVersion.current
            || peer.current !== connection
        ) {
            connection.close()
            return null
        }

        return connection
    }

    async function handleMessage(message: SignalMessage) {
        switch (message.type) {
            case 'connected':
                changeOnline(Boolean(message.peer_online))

                changeStatus(
                    message.peer_online ? 'ready' : 'waiting',
                )
                break

            case 'peer.connected':
                changeOnline(true)

                if (
                    ['waiting', 'ended', 'error']
                        .includes(phase.current)
                ) {
                    changeStatus('ready')
                }
                break

            case 'peer.disconnected':
            case 'peer.unavailable':
                changeOnline(false)
                closePeer()
                changeStatus('waiting')
                break

            case 'call.request':
                if (
                    role.current === 'dispatcher'
                    && ['ready', 'ended', 'error']
                        .includes(phase.current)
                ) {
                    setError('')
                    changeStatus('ringing')
                }
                break

            case 'call.accept': {
                if (
                    role.current !== 'caller'
                    || phase.current !== 'ringing'
                    || !peer.current
                ) return

                changeStatus('connecting')

                const connection = peer.current

                const offer =
                    await connection.createOffer()

                if (peer.current === connection) {
                    send('webrtc.offer', offer)
                }

                break
            }

            case 'webrtc.offer': {
                if (
                    role.current !== 'dispatcher'
                    || phase.current !== 'connecting'
                    || !peer.current
                ) return

                const connection = peer.current

                const answer = await connection.acceptOffer(
                    message.data as RTCSessionDescriptionInit,
                )

                if (peer.current === connection) {
                    send('webrtc.answer', answer)
                }

                break
            }

            case 'webrtc.answer':
                if (role.current === 'caller' && peer.current) {
                    await peer.current.acceptAnswer(
                        message.data as RTCSessionDescriptionInit,
                    )
                }
                break

            case 'webrtc.ice':
                if (peer.current) {
                    await peer.current.addCandidate(
                        message.data as RTCIceCandidateInit,
                    )
                }
                break

            case 'call.reject':
            case 'call.hangup':
                closePeer()
                changeStatus('ended')
                break

            case 'error':
                fail(message.message ?? 'Ошибка сервера')
                break
        }
    }

    function connect(roomId: string, selectedRole: CallRole) {
        signaling.current?.close()
        closePeer()

        const version = ++sessionVersion.current

        role.current = selectedRole
        queue.current = Promise.resolve()

        setError('')
        changeOnline(false)
        changeStatus('waiting')

        signaling.current = new SignalingClient({
            roomId,
            role: selectedRole,

            onMessage(message) {
                queue.current = queue.current
                    .then(async () => {
                        if (version !== sessionVersion.current) {
                            return
                        }

                        const currentCall = callVersion.current

                        try {
                            await handleMessage(message)
                        } catch (err) {
                            if (
                                version === sessionVersion.current
                                && currentCall === callVersion.current
                            ) {
                                fail(String(err))
                            }
                        }
                    })
            },

            onError(message) {
                if (version === sessionVersion.current) {
                    fail(message)
                }
            },

            onClose() {
                if (version !== sessionVersion.current) return

                closePeer()
                changeOnline(false)
                changeStatus('idle')
            },
        })
    }

    async function call() {
        if (
            role.current !== 'caller'
            || !online.current
            || !['ready', 'ended', 'error']
                .includes(phase.current)
        ) return

        setError('')
        changeStatus('connecting')

        try {
            const connection = await createPeer()

            if (!connection) return

            changeStatus('ringing')
            send('call.request')
        } catch (err) {
            fail(String(err))
        }
    }

    async function accept() {
        if (
            role.current !== 'dispatcher'
            || phase.current !== 'ringing'
        ) return

        changeStatus('connecting')

        try {
            const connection = await createPeer()

            if (!connection) return

            send('call.accept')
        } catch (err) {
            fail(String(err))
        }
    }

    function reject() {
        if (
            role.current !== 'dispatcher'
            || phase.current !== 'ringing'
        ) return

        try {
            send('call.reject')

            closePeer()
            changeStatus('ready')
        } catch (err) {
            fail(String(err))
        }
    }

    function hangup() {
        try {
            if (signaling.current?.isConnected()) {
                send('call.hangup')
            }
        } catch {
            // Собеседник или сервер уже отключился.
        }

        closePeer()
        changeStatus('ended')
    }

    function toggleMute() {
        setMuted(previous => {
            const next = !previous

            peer.current?.setMuted(next)

            return next
        })
    }

    function disconnect() {
        sessionVersion.current++

        signaling.current?.close()
        signaling.current = null

        closePeer()
        changeOnline(false)
        changeStatus('idle')
    }

    const getStreams = useCallback(() => {
    return peer.current?.getStreams() ?? null
    }, [])

    useEffect(() => {
        if (status !== 'connected') return

        const startedAt = Date.now()

        const timer = setInterval(() => {
            setDuration(
                Math.floor((Date.now() - startedAt) / 1000),
            )
        }, 1000)

        return () => clearInterval(timer)
    }, [status])

    useEffect(() => {
        return () => {
            sessionVersion.current++
            callVersion.current++

            signaling.current?.close()
            peer.current?.close()
        }
    }, [])

    return {
        status,
        error,
        duration,
        muted,
        peerOnline,
        remoteStream,

        connect,
        disconnect,
        call,
        accept,
        reject,
        hangup,
        toggleMute,
        getStreams,
    }
}