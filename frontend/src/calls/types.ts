export type CallRole = 'caller' | 'dispatcher'

export type CallStatus =
    | 'idle'
    | 'waiting'
    | 'ready'
    | 'ringing'
    | 'connecting'
    | 'connected'
    | 'ended'
    | 'error'

export interface SignalMessage {
    type: string
    from?: CallRole
    role?: CallRole
    room_id?: string
    peer_online?: boolean
    message?: string
    data?: unknown
}

export interface CallStreams {
    local: MediaStream
    remote: MediaStream
}

export const ROOM_PATTERN = /^[A-Za-z0-9_-]{32,64}$/

export function generateRoomId(): string {
    return crypto.randomUUID().replaceAll('-', '')
}