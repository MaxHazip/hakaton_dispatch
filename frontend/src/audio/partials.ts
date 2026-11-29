import type { CallDetail, Speaker, WSTranscriptPartial } from '../types/contracts'

export type PartialTranscripts = Partial<Record<Speaker, WSTranscriptPartial>>

export function updatePartial(current: PartialTranscripts, partial: WSTranscriptPartial): PartialTranscripts {
  const previous = current[partial.speaker]
  if (previous?.call_id === partial.call_id && previous.start_ms != null && partial.start_ms != null) {
    if (partial.start_ms < previous.start_ms || (partial.start_ms === previous.start_ms && !previous.text)) {
      return current
    }
  }
  if (partial.start_ms != null) {
    return { ...current, [partial.speaker]: partial }
  }
  if (previous?.call_id !== partial.call_id) return current
  const next = { ...current }
  delete next[partial.speaker]
  return next
}

export function clearPartialsForCall(current: PartialTranscripts, callId: string): PartialTranscripts {
  return keepPartials(current, partial => partial.call_id !== callId)
}

export function retainCallPartials(current: PartialTranscripts, snapshot: CallDetail | null): PartialTranscripts {
  return keepPartials(current, partial =>
    snapshot?.call.status === 'active' && snapshot.speech_status === 'open' && partial.call_id === snapshot.call.id)
}

export function visiblePartials(current: PartialTranscripts, snapshot: CallDetail | null): PartialTranscripts {
  const live = retainCallPartials(current, snapshot)
  if (!snapshot || !Object.keys(live).length) return live
  const finalEnds = { caller: 0, dispatcher: 0 }
  for (const segment of snapshot.transcript) {
    finalEnds[segment.speaker] = Math.max(finalEnds[segment.speaker], segment.end_ms)
  }
  return keepPartials(live, partial =>
    !!partial.text.trim() && partial.start_ms != null
    && partial.start_ms >= finalEnds[partial.speaker])
}

function keepPartials(current: PartialTranscripts, keep: (partial: WSTranscriptPartial) => boolean): PartialTranscripts {
  const next = { ...current }
  for (const partial of Object.values(current)) {
    if (!keep(partial)) delete next[partial.speaker]
  }
  return Object.keys(next).length === Object.keys(current).length ? current : next
}
