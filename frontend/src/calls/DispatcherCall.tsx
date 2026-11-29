import {
    useEffect,
    useLayoutEffect,
    useRef,
    useState,
} from 'react'

import type {
    Dispatch,
    SetStateAction,
} from 'react'

import { CallPanel } from './CallPanel'
import { useVoiceCall } from './useVoiceCall'

import {
    CallRequestError,
    createVoiceCall,
    ensureShift,
} from './callApi'

import { startLiveCapture } from '../audio/live'
import type { LiveCapture } from '../audio/live'

import type { CallDetail, WSTranscriptPartial } from '../types/contracts'

interface DispatcherCallProps {
    token: string
    onPartial(partial: WSTranscriptPartial): void
    onClearPartials(callId: string): void

    detail: CallDetail | null

    setDetail: Dispatch<
        SetStateAction<CallDetail | null>
    >
}

type AnalysisState =
    | 'idle'
    | 'starting'
    | 'active'
    | 'stopping'
    | 'complete'
    | 'error'

const analysisLabels: Record<AnalysisState, string> = {
    idle: 'Ожидание звонка',
    starting: 'Подключение AI',
    active: 'Обработка разговора',
    stopping: 'Завершение обработки',
    complete: 'Обработка завершена',
    error: 'AI недоступен',
}

export function DispatcherCall({
    token,
    detail,
    setDetail,
    onPartial,
    onClearPartials,
}: DispatcherCallProps) {
    const voice = useVoiceCall()

    const {
        status,
        remoteStream,
        getStreams,
    } = voice

    const [analysisState, setAnalysisState] =
        useState<AnalysisState>('idle')

    const [analysisError, setAnalysisError] =
        useState('')
    const [audioDelayed, setAudioDelayed] = useState(false)

    const detailRef = useRef(detail)

    const analysisSession = useRef<symbol | null>(null)
    const retryAfterClose = useRef<(() => void) | null>(null)
    const currentCapture = useRef<{ callId: string; capture: LiveCapture } | null>(null)

    useLayoutEffect(() => {
        detailRef.current = detail
    }, [detail])

    useEffect(() => {
        if (
            status !== 'connected'
            || !remoteStream
        ) {
            return
        }

        const session = Symbol()
        analysisSession.current = session
        let cancelled = false
        let starting = false
        let analysisCallId: string | undefined

        async function startAnalysis() {
            if (cancelled || starting || analysisCallId) {
                return
            }

            retryAfterClose.current = null
            setAnalysisError('')
            setAudioDelayed(false)
            // The server arbitrates creation. The Workspace snapshot only detects a later close.
            const previousCall = detailRef.current?.call

            const streams = getStreams()

            if (!streams) {
                setAnalysisState('error')
                setAnalysisError('Аудиодорожки недоступны')
                return
            }

            starting = true
            setAnalysisState('starting')

            try {
                await ensureShift(token)

                if (cancelled) return

                const call = await createVoiceCall(token)

                analysisCallId = call.call.id
                setDetail(previous => {
                    if (previous?.call.id === call.call.id && previous.revision > call.revision) return previous
                    if (analysisSession.current !== session && previous?.call.status === 'active') return previous
                    return call
                })
                if (cancelled) {
                    return
                }

                const priorCapture = currentCapture.current
                if (priorCapture && priorCapture.callId !== call.call.id) {
                    currentCapture.current = null
                    priorCapture.capture.dispose()
                }

                const capture = await startLiveCapture({
                    token,

                    callId: call.call.id,

                    streams: {
                        caller: streams.remote,
                        dispatcher: streams.local,
                    },

                    onPartial(partial) {
                        if (!cancelled) onPartial(partial)
                    },
                    onClearPartials,
                    onBacklog(delayed) {
                        if (analysisSession.current === session) setAudioDelayed(delayed)
                    },
                    onSnapshot(next) {
                        setDetail(previous => {
                            if (
                                previous?.call.id
                                !== next.call.id
                            ) {
                                return previous
                            }

                            if (
                                next.revision
                                < previous.revision
                            ) {
                                return previous
                            }

                            return next
                        })

                        const latest = detailRef.current
                        if (analysisSession.current !== session
                            || (latest?.call.id === next.call.id && latest.revision > next.revision)) return

                        if (next.call.status !== 'active' || next.speech_status === 'complete') {
                            if (currentCapture.current?.callId === next.call.id) currentCapture.current = null
                            setAnalysisState('complete')
                        } else if (
                            next.speech_status === 'failed'
                        ) {
                            setAnalysisState('error')
                        } else if (
                            next.speech_status === 'draining'
                        ) {
                            setAnalysisState('stopping')
                        } else if (!cancelled) {
                            setAnalysisState('active')
                        }
                    },

                    onError(message) {
                        if (currentCapture.current?.callId === call.call.id) currentCapture.current = null
                        if (analysisSession.current !== session) return
                        setAnalysisError(message)
                        setAnalysisState('error')
                    },
                })

                if (cancelled) {
                    capture.stop()
                } else if (detailRef.current?.call.id === call.call.id
                    && (detailRef.current.call.status !== 'active' || detailRef.current.speech_status === 'complete'
                        || detailRef.current.speech_status === 'failed')) {
                    capture.dispose()
                } else {
                    currentCapture.current = { callId: call.call.id, capture }
                }

            } catch (error) {
                if (!cancelled) {
                    if (error instanceof CallRequestError && error.code === 'CALL_ACTIVE') {
                        setAnalysisError('Сначала завершите предыдущий вызов. Голосовой разговор продолжится без AI.')
                        retryAfterClose.current = () => {
                            const latest = detailRef.current?.call
                            if (latest && latest.status !== 'active'
                                && (latest.id !== previousCall?.id || latest.status !== previousCall.status)) {
                                void startAnalysis()
                            }
                        }
                    } else {
                        setAnalysisError(String(error))
                    }
                    setAnalysisState('error')
                }
            } finally {
                starting = false
                if (!cancelled) retryAfterClose.current?.()
            }
        }

        void startAnalysis()

        return () => {
            cancelled = true
            retryAfterClose.current = null
            if (analysisCallId) onClearPartials(analysisCallId)

            const running = currentCapture.current
            if (running && running.callId === analysisCallId) {
                setAnalysisState('stopping')
                running.capture.stop()
            }
        }

    }, [
        status,
        remoteStream,
        getStreams,
        token,
        setDetail,
        onPartial,
        onClearPartials,
    ])

    useEffect(() => {
        const running = currentCapture.current
        if (running && (detail?.call.id !== running.callId || detail.call.status !== 'active'
            || detail.speech_status === 'complete' || detail.speech_status === 'failed')) {
            currentCapture.current = null
            running.capture.dispose()
            if (detail?.call.id === running.callId) {
                setAnalysisState(detail.call.status === 'active' && detail.speech_status === 'failed' ? 'error' : 'complete')
            }
        }
        retryAfterClose.current?.()
    }, [detail?.call.id, detail?.call.status, detail?.speech_status])

    return (
        <div>

            <CallPanel
                role="dispatcher"
                voice={voice}
            />

            <section className="voice-panel">

                <h3>AI-анализ разговора</h3>

                <p>
                    Статус: <strong>
                        {analysisLabels[analysisState]}
                    </strong>
                </p>

                {detail && (
                    <p>
                        Вызов: {detail.call.id.slice(-8)}
                    </p>
                )}

                {analysisState === 'active' && (
                    <p>
                        Аудиодорожки заявителя и диспетчера
                        передаются на сервер.
                    </p>
                )}

                {analysisError && (
                    <p
                        className="voice-error"
                        role="alert"
                    >
                        {analysisError}
                    </p>
                )}
                {audioDelayed && analysisState !== 'error' && (
                    <p role="status">Передача аудио идёт с задержкой. Запись продолжается, ожидайте завершения обработки.</p>
                )}

            </section>

        </div>
    )
}
