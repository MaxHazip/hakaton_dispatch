import type { CallStreams } from './types'

interface VoicePeerOptions {
    onCandidate(candidate: RTCIceCandidateInit): void
    onRemoteStream(stream: MediaStream): void
    onState(state: RTCPeerConnectionState): void
}

export class VoicePeer {
    private peer: RTCPeerConnection

    private localStream: MediaStream | null = null
    private remoteStream: MediaStream | null = null

    private pendingCandidates: RTCIceCandidateInit[] = []

    private closed = false

    constructor(options: VoicePeerOptions) {
        this.peer = new RTCPeerConnection({
            iceServers: [
                {
                    urls: 'stun:stun.l.google.com:19302',
                },
            ],
        })

        this.peer.onicecandidate = event => {
            if (event.candidate && !this.closed) {
                options.onCandidate(
                    event.candidate.toJSON(),
                )
            }
        }

        this.peer.ontrack = event => {
            if (this.closed) return

            this.remoteStream =
                event.streams[0]
                ?? new MediaStream([event.track])

            options.onRemoteStream(this.remoteStream)
        }

        this.peer.onconnectionstatechange = () => {
            if (!this.closed) {
                options.onState(
                    this.peer.connectionState,
                )
            }
        }
    }

    async initialize(): Promise<void> {
        if (!navigator.mediaDevices?.getUserMedia) {
            throw new Error(
                'Микрофон недоступен. Используйте HTTPS или localhost.',
            )
        }

        const stream =
            await navigator.mediaDevices.getUserMedia({
                audio: {
                    channelCount: 1,
                    echoCancellation: true,
                    noiseSuppression: true,
                    autoGainControl: true,
                },
                video: false,
            })

        if (this.closed) {
            stream.getTracks().forEach(track => {
                track.stop()
            })

            throw new Error('Вызов уже отменён')
        }

        this.localStream = stream

        for (const track of stream.getAudioTracks()) {
            this.peer.addTrack(track, stream)
        }
    }

    async createOffer(): Promise<RTCSessionDescriptionInit> {
        const offer = await this.peer.createOffer()

        await this.peer.setLocalDescription(offer)

        return offer
    }

    async acceptOffer(
        offer: RTCSessionDescriptionInit,
    ): Promise<RTCSessionDescriptionInit> {
        await this.peer.setRemoteDescription(offer)

        await this.flushCandidates()

        const answer = await this.peer.createAnswer()

        await this.peer.setLocalDescription(answer)

        return answer
    }

    async acceptAnswer(
        answer: RTCSessionDescriptionInit,
    ): Promise<void> {
        await this.peer.setRemoteDescription(answer)

        await this.flushCandidates()
    }

    async addCandidate(
        candidate: RTCIceCandidateInit,
    ): Promise<void> {
        if (this.closed) return

        if (!this.peer.remoteDescription) {
            this.pendingCandidates.push(candidate)
            return
        }

        await this.peer.addIceCandidate(candidate)
    }

    private async flushCandidates(): Promise<void> {
        for (const candidate of this.pendingCandidates) {
            await this.peer.addIceCandidate(candidate)
        }

        this.pendingCandidates = []
    }

    setMuted(muted: boolean): void {
        this.localStream?.getAudioTracks().forEach(track => {
            track.enabled = !muted
        })
    }

    getStreams(): CallStreams | null {
        if (!this.localStream || !this.remoteStream) {
            return null
        }

        return {
            local: this.localStream,
            remote: this.remoteStream,
        }
    }

    close(): void {
        if (this.closed) return

        this.closed = true

        this.peer.onicecandidate = null
        this.peer.ontrack = null
        this.peer.onconnectionstatechange = null

        this.localStream?.getTracks().forEach(track => {
            track.stop()
        })

        this.peer.close()

        this.localStream = null
        this.remoteStream = null
        this.pendingCandidates = []
    }
}