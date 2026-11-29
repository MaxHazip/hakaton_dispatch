import type { CallRole, SignalMessage } from './types'

interface SignalingOptions {
    roomId: string
    role: CallRole
    onMessage(message: SignalMessage): void
    onError(message: string): void
    onClose(): void
}

export class SignalingClient {
    private socket: WebSocket

    private heartbeat?: ReturnType<typeof setInterval>

    constructor(options: SignalingOptions) {
        const url = new URL(
            `/ws/v1/signaling/${options.roomId}/${options.role}`,
            window.location.href,
        )

        url.protocol =
            url.protocol === 'https:' ? 'wss:' : 'ws:'

        this.socket = new WebSocket(url)

        this.socket.onopen = () => {
            this.heartbeat = setInterval(() => {
                if (this.isConnected()) {
                    this.send('ping')
                }
            }, 20000)
        }

        this.socket.onmessage = event => {
            let message: SignalMessage

            try {
                message = JSON.parse(event.data)
            } catch {
                options.onError(
                    'Некорректное сообщение сервера',
                )
                return
            }

            if (message.type === 'pong') {
                return
            }

            options.onMessage(message)
        }

        this.socket.onerror = () => {
            options.onError(
                'Ошибка WebSocket-соединения',
            )
        }

        this.socket.onclose = () => {
            clearInterval(this.heartbeat)

            options.onClose()
        }
    }

    isConnected(): boolean {
        return this.socket.readyState === WebSocket.OPEN
    }

    send(type: string, data?: unknown): void {
        if (!this.isConnected()) {
            throw new Error('WebSocket не подключён')
        }

        this.socket.send(
            JSON.stringify({
                type,
                data,
            }),
        )
    }

    close(): void {
        clearInterval(this.heartbeat)

        this.socket.onopen = null
        this.socket.onmessage = null
        this.socket.onerror = null
        this.socket.onclose = null

        if (this.socket.readyState < WebSocket.CLOSING) {
            this.socket.close()
        }
    }
}