import type {
    CallDetail,
    Shift,
} from '../types/contracts'

export class CallRequestError extends Error {
    readonly code: string | undefined

    constructor(message: string, code: string | undefined) {
        super(message)
        this.code = code
    }
}

async function request<T>(
    path: string,
    token: string,
    method = 'GET',
    body?: unknown,
): Promise<T> {
    const response = await fetch(`/api/v1${path}`, {
        method,

        cache: 'no-store',

        headers: {
            Authorization: `Bearer ${token}`,

            ...(body !== undefined
                ? { 'Content-Type': 'application/json' }
                : {}),
        },

        ...(body !== undefined
            ? { body: JSON.stringify(body) }
            : {}),
    })

    const data = await response.json()

    if (!response.ok) {
        throw new CallRequestError(
            data.error?.message
            ?? `Ошибка HTTP ${response.status}`,
            data.error?.code,
        )
    }

    return data as T
}

export async function ensureShift(
    token: string,
): Promise<Shift> {
    const current = await request<Shift | null>(
        '/shifts/current',
        token,
    )

    if (current) {
        return current
    }

    return request<Shift>(
        '/shifts/start',
        token,
        'POST',
    )
}

export async function createVoiceCall(
    token: string,
): Promise<CallDetail> {
    return request<CallDetail>(
        '/calls',
        token,
        'POST',
        {
            source: 'dual_channel',
        },
    )
}
