import {
    useEffect,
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
    createVoiceCall,
    ensureShift,
} from './callApi'

import { startLiveCapture } from '../audio/live'
import type { LiveCapture } from '../audio/live'

import type { CallDetail } from '../types/contracts'

interface DispatcherCallProps {
    token: string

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

    const detailRef = useRef(detail)

    const startingRef = useRef(false)

    useEffect(() => {
        detailRef.current = detail
    }, [detail])

    useEffect(() => {
        if (
            status !== 'connected'
            || !remoteStream
        ) {
            return
        }

        let cancelled = false
        let capture: LiveCapture | null = null

        let failed = false
        let completed = false

        async function startAnalysis() {
            if (startingRef.current) {
                return
            }

            setAnalysisError('')

            if (
                detailRef.current?.call.status === 'active'
            ) {
                setAnalysisState('error')

                setAnalysisError(
                    'Сначала завершите предыдущий вызов. '
                    + 'Голосовой разговор продолжится без AI.',
                )

                return
            }

            const streams = getStreams()

            if (!streams) {
                setAnalysisState('error')
                setAnalysisError('Аудиодорожки недоступны')
                return
            }

            startingRef.current = true
            setAnalysisState('starting')

            try {
                await ensureShift(token)

                if (cancelled) return

                const call = await createVoiceCall(token)

                detailRef.current = call
                setDetail(call)

                if (cancelled) {
                    setAnalysisState('idle')
                    return
                }

                capture = await startLiveCapture({
                    token,

                    callId: call.call.id,

                    streams: {
                        caller: streams.remote,
                        dispatcher: streams.local,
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

                        if (
                            next.speech_status === 'complete'
                        ) {
                            completed = true
                            setAnalysisState('complete')
                        } else if (
                            next.speech_status === 'failed'
                        ) {
                            failed = true
                            setAnalysisState('error')
                        } else if (
                            next.speech_status === 'draining'
                        ) {
                            setAnalysisState('stopping')
                        } else if (
                            !cancelled
                            && !failed
                            && !completed
                        ) {
                            setAnalysisState('active')
                        }
                    },

                    onError(message) {
                        failed = true

                        setAnalysisError(message)
                        setAnalysisState('error')
                    },
                })

                if (cancelled) {
                    capture.stop()
                }

            } catch (error) {
                failed = true

                if (!cancelled) {
                    setAnalysisError(String(error))
                    setAnalysisState('error')
                }
            } finally {
                startingRef.current = false
            }
        }

        void startAnalysis()

        return () => {
            cancelled = true

            if (capture && !failed && !completed) {
                setAnalysisState('stopping')
                capture.stop()
            }
        }

    }, [
        status,
        remoteStream,
        getStreams,
        token,
        setDetail,
    ])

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

            </section>

        </div>
    )
}