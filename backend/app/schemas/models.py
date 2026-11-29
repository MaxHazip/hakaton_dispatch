"""Version 1 wire DTOs. This module has no database or model dependencies."""
from __future__ import annotations
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID
import base64, binascii
from pydantic import BaseModel, ConfigDict, Field, AwareDatetime, model_validator, StrictBool, StrictInt, StrictFloat, StrictStr

class DTO(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)

Role = Literal['dispatcher','supervisor']
Speaker = Literal['caller','dispatcher']
Priority = Literal['green','yellow','red']
Zone = Literal['green','yellow','red','unknown']
CallStatus = Literal['active','completed','cancelled']
SpeechStatus = Literal['open','draining','complete','failed']
AnalysisStatus = Literal['pending','ready','insufficient_data','unavailable']
Source = Literal['dual_channel','demo_replay','manual']
NonNeg = Annotated[int, Field(ge=0)]
Score = Annotated[float, Field(ge=0, le=100)]
Probability = Annotated[float, Field(ge=0, le=1)]
Code = Annotated[str, Field(min_length=1,max_length=80,pattern=r'^[a-z][a-z0-9_]*$')]
Reason = Annotated[str, Field(min_length=1,max_length=500)]

class ErrorItem(DTO):
    path: str
    message: str
class ErrorBody(DTO):
    code: str
    message: str
    retryable: bool = False
    details: list[ErrorItem] = Field(default_factory=list)
class ErrorResponse(DTO):
    error: ErrorBody
class User(DTO):
    id: UUID
    display_name: str
    role: Role
    department_id: UUID
class LoginRequest(DTO):
    login: Annotated[str,Field(min_length=1,max_length=100)]
    password: Annotated[str,Field(min_length=1,max_length=256)]
class LoginResponse(DTO):
    access_token: str
    token_type: Literal['bearer']='bearer'
    expires_in: Annotated[int,Field(gt=0)]
    user: User
class Shift(DTO):
    id: UUID
    dispatcher_id: UUID
    started_at: AwareDatetime
    ended_at: AwareDatetime | None = None
class ShiftEnd(DTO):
    shift_id: UUID
class CallCreate(DTO):
    source: Source = 'demo_replay'
class Contact(DTO):
    callback_phone: Annotated[str,Field(max_length=32)] | None = None
    location: Annotated[str,Field(max_length=500)] | None = None
class TranscriptSegment(DTO):
    id: UUID
    speaker: Speaker
    text: Annotated[str,Field(min_length=1,max_length=4000)]
    start_ms: NonNeg
    end_ms: NonNeg
    confidence: Probability | None = None
    @model_validator(mode='after')
    def duration(self):
        if self.end_ms <= self.start_ms: raise ValueError('end_ms must exceed start_ms')
        return self
class Pressure(DTO):
    systolic: Annotated[int,Field(gt=0)]
    diastolic: Annotated[int,Field(gt=0)]
FactValue = StrictBool | StrictInt | StrictFloat | StrictStr | Pressure
class Fact(DTO):
    code: Code
    status: Literal['known','unknown','conflict']
    value: FactValue | None
    unit: str | None = None
    source: Literal['ai','dispatcher']
    evidence_segment_ids: list[UUID] = Field(default_factory=list)
    @model_validator(mode='after')
    def valid_value(self):
        if (self.status=='known') != (self.value is not None): raise ValueError('known iff value is not null')
        if self.source=='ai' and self.status=='known' and not self.evidence_segment_ids: raise ValueError('AI fact needs evidence')
        return self
class FactEdit(DTO):
    expected_revision: NonNeg
    status: Literal['known','unknown']
    value: FactValue | None
    unit: str | None = None
    reason: Reason
    @model_validator(mode='after')
    def valid_value(self):
        if (self.status=='known') != (self.value is not None): raise ValueError('known iff value is not null')
        return self
class ContactEdit(DTO):
    expected_revision: NonNeg
    contact: Contact # full replacement, not merge
class Question(DTO):
    id: Code
    text: str
    fact_code: Code
    status: Literal['unanswered','answered','needs_review']
class ScriptStep(DTO):
    id: Code
    order: NonNeg
    kind: Literal['question','action']
    text: Reason
    status: Literal['pending','completed','skipped']
class ScenarioScript(DTO):
    scenario_id: Code | None = None
    scenario_version: Annotated[str,Field(min_length=1,max_length=200)] | None = None
    script_steps: list[ScriptStep] = Field(default_factory=list)
    @model_validator(mode='after')
    def valid_script(self):
        if (self.scenario_id is None) != (self.scenario_version is None):
            raise ValueError('scenario ID and version must be provided together')
        if self.script_steps and self.scenario_id is None:
            raise ValueError('script steps require a versioned scenario')
        orders = [step.order for step in self.script_steps]
        if orders != sorted(set(orders)) or len({step.id for step in self.script_steps}) != len(self.script_steps):
            raise ValueError('script steps must be ordered and unique')
        return self
class TriageSuggestion(DTO):
    status: AnalysisStatus
    priority: Priority | None
    reasons: list[str] = Field(default_factory=list)
    evidence_segment_ids: list[UUID] = Field(default_factory=list)
    protocol_version: str | None = None
    @model_validator(mode='after')
    def valid_priority(self):
        if self.priority is not None and (self.status!='ready' or not self.protocol_version or not self.reasons or not self.evidence_segment_ids):
            raise ValueError('priority needs ready status, protocol, reasons and evidence')
        return self
class TriageDecision(DTO):
    priority: Priority
    decided_at: AwareDatetime
    decided_by: UUID
    reviewed_analysis_revision: NonNeg
    reason: Reason
class TriageEdit(DTO):
    expected_revision: NonNeg
    reviewed_analysis_revision: NonNeg
    priority: Priority
    reason: Reason
class AnalysisRetry(DTO):
    expected_revision: NonNeg
class CallSummary(DTO):
    id: UUID
    shift_id: UUID
    dispatcher_id: UUID
    status: CallStatus
    source: Source
    started_at: AwareDatetime
    ended_at: AwareDatetime | None = None
    confirmed_priority: Priority | None = None
class CallDetail(ScenarioScript):
    call: CallSummary
    revision: NonNeg
    transcript_revision: NonNeg
    analysis_revision: NonNeg
    analyzed_transcript_revision: NonNeg | None = None
    analysis_input_revision: NonNeg
    analyzed_input_revision: NonNeg | None = None
    speech_status: SpeechStatus
    contact: Contact
    transcript: list[TranscriptSegment]
    facts: list[Fact]
    questions: list[Question]
    suggestion: TriageSuggestion
    decision: TriageDecision | None = None
    @model_validator(mode='after')
    def revisions(self):
        if self.analyzed_transcript_revision is not None and self.analyzed_transcript_revision > self.transcript_revision:
            raise ValueError('analysis from future transcript')
        if self.analyzed_input_revision is not None and self.analyzed_input_revision > self.analysis_input_revision: raise ValueError('analysis from future input')
        if self.decision and self.decision.reviewed_analysis_revision > self.analysis_revision: raise ValueError('decision from future analysis')
        if self.call.confirmed_priority != (self.decision.priority if self.decision else None): raise ValueError('summary and decision priority mismatch')
        return self
class CallPage(DTO):
    items: list[CallSummary]
    total: NonNeg
    limit: Annotated[int,Field(ge=1,le=100)]
    offset: NonNeg
class CallFinish(DTO):
    expected_revision: NonNeg
    manual_override_reason: Reason | None = None
class CallCancel(DTO):
    expected_revision: NonNeg
    reason: Reason
class CallCard(DTO):
    call_id: UUID
    created_at: AwareDatetime
    contact: Contact
    priority: Priority
    facts: list[Fact]
    missing_fact_codes: list[Code]
    decision: TriageDecision
    manual_override_reason: Reason | None = None
    # No generated treatment recommendations. Only protocol-approved notes, if supplied.
    protocol_notes: list[str] = Field(default_factory=list)

class Workload(DTO):
    shift_id: UUID
    measured_at: AwareDatetime
    shift_elapsed_seconds: NonNeg
    calls_last_60m: NonNeg
    calls_this_shift: NonNeg
    active_call_seconds: NonNeg
    high_priority_calls_last_60m: NonNeg # human-confirmed red calls only
class AcousticFeatures(DTO):
    window_start_ms: NonNeg
    window_end_ms: NonNeg
    voiced_seconds: Annotated[float,Field(ge=0)]
    speech_rate_wpm: Annotated[float,Field(ge=0)] | None = None
    pitch_median_hz: Annotated[float,Field(gt=0)] | None = None
    rms_dbfs: Annotated[float,Field(le=0)] | None = None
    pause_ratio: Probability | None = None
    quality: Literal['good','low','unavailable']
    @model_validator(mode='after')
    def valid_window(self):
        if self.window_end_ms<=self.window_start_ms: raise ValueError('invalid acoustic window')
        if self.voiced_seconds > (self.window_end_ms-self.window_start_ms)/1000: raise ValueError('voiced duration exceeds window')
        return self
class Baseline(DTO):
    speech_rate_wpm: Annotated[float,Field(gt=0)] | None = None
    pitch_median_hz: Annotated[float,Field(gt=0)] | None = None
    rms_dbfs: Annotated[float,Field(le=0)] | None = None
    pause_ratio: Probability | None = None
    sample_seconds: NonNeg
class StressFactor(DTO):
    code: Code
    contribution: Score
    explanation: str
class StressResult(DTO):
    status: Literal['ready','insufficient_data','unavailable']
    score: Score | None
    zone: Zone
    factors: list[StressFactor] = Field(default_factory=list)
    method_version: str
    quality: Literal['good','low','unavailable']
    @model_validator(mode='after')
    def valid_result(self):
        if self.status=='ready':
            if self.score is None or self.zone=='unknown': raise ValueError('ready score and zone required')
        elif self.score is not None or self.zone!='unknown': raise ValueError('unavailable score must be null and unknown')
        return self
class StressPoint(DTO):
    measured_at: AwareDatetime
    result: StressResult
class PersonalStress(DTO):
    shift_id: UUID | None
    current: StressPoint | None
    revision: NonNeg
class StressHistory(DTO):
    shift_id: UUID
    points: list[StressPoint]
class DepartmentSummary(DTO):
    department_id: UUID
    measured_at: AwareDatetime
    active_dispatchers: NonNeg
    calls_this_shift_total: NonNeg
    green_count: NonNeg | None
    yellow_count: NonNeg | None
    red_count: NonNeg | None
    unknown_count: NonNeg | None
    mean_score: Score | None
    suppressed: bool
    @model_validator(mode='after')
    def privacy(self):
        values=[self.green_count,self.yellow_count,self.red_count,self.unknown_count]
        if self.suppressed:
            if any(x is not None for x in [*values,self.mean_score]): raise ValueError('suppressed values must be null')
        elif any(x is None for x in values) or sum(values)!=self.active_dispatchers: raise ValueError('zone counts must sum to active_dispatchers')
        return self
class DepartmentPoint(DTO):
    measured_at: AwareDatetime
    mean_score: Score | None
    suppressed: bool
    @model_validator(mode='after')
    def privacy(self):
        if self.suppressed and self.mean_score is not None: raise ValueError('suppressed mean must be null')
        return self
class Alert(DTO):
    id: UUID
    department_id: UUID
    created_at: AwareDatetime
    status: Literal['new','acknowledged']
    kind: Literal['department_overload']
    message: str
    acknowledged_at: AwareDatetime | None = None
class AlertPage(DTO):
    items: list[Alert]
class Dashboard(DTO):
    revision: NonNeg
    summary: DepartmentSummary
    history: list[DepartmentPoint]
    alerts: list[Alert]

# AI boundary: only final committed segments; no caller acoustic features or contacts in stress.
class AudioChunk(DTO):
    call_id: UUID
    speaker: Speaker
    seq: NonNeg
    start_ms: NonNeg
    pcm_s16le_b64: Annotated[str,Field(min_length=4,max_length=42668)]
    @model_validator(mode='after')
    def validate_pcm(self):
        try: raw=base64.b64decode(self.pcm_s16le_b64,validate=True)
        except (ValueError,binascii.Error): raise ValueError('invalid base64 PCM')
        if not 640<=len(raw)<=32000 or len(raw)%32: raise ValueError('PCM must be 20–1000 whole milliseconds at 16 kHz mono s16le')
        return self
class AcousticUpdate(DTO):
    speaker: Literal['dispatcher']='dispatcher'
    features: AcousticFeatures
class SpeechBatch(DTO):
    call_id: UUID
    final_segments: list[TranscriptSegment] = Field(default_factory=list)
    dispatcher_acoustics: AcousticUpdate | None = None
class TriageInput(DTO):
    call_id: UUID
    transcript_revision: NonNeg
    input_revision: NonNeg
    transcript: list[TranscriptSegment]
    manual_facts: list[Fact]
    protocol_version: str # exact immutable config loaded by AI module
class TriageOutput(ScenarioScript):
    call_id: UUID
    based_on_transcript_revision: NonNeg
    based_on_input_revision: NonNeg
    facts: list[Fact]
    questions: list[Question]
    suggestion: TriageSuggestion
class StressInput(DTO):
    dispatcher_id: UUID
    workload: Workload
    acoustics: AcousticFeatures | None = None
    baseline: Baseline | None = None

# WebSocket frames; client auth first; snapshot then deltas replaced by full state.
class WSAuth(DTO):
    type: Literal['auth']='auth'
    access_token: str
class WSAudio(DTO):
    type: Literal['audio.chunk']='audio.chunk'
    data: AudioChunk
class WSAudioEnd(DTO):
    type: Literal['audio.end']='audio.end'
class WSPing(DTO):
    type: Literal['ping']='ping'
class WSPong(DTO):
    type: Literal['pong']='pong'
class WSAuthed(DTO):
    type: Literal['auth.ok']='auth.ok'
class WSError(DTO):
    type: Literal['error']='error'
    error: ErrorBody
class NextSeq(DTO):
    caller: NonNeg
    dispatcher: NonNeg
class WSCallReady(DTO):
    type: Literal['call.ready']='call.ready'
    call_id: UUID
    next_seq: NextSeq
class WSAck(DTO):
    type: Literal['audio.ack']='audio.ack'
    speaker: Speaker
    seq: NonNeg
    next_seq: NonNeg
class WSCallSnapshot(DTO):
    type: Literal['call.snapshot']='call.snapshot'
    data: CallDetail
class WSTranscriptPartial(DTO):
    type: Literal['transcript.partial'] = 'transcript.partial'
    call_id: UUID
    speaker: Speaker
    start_ms: NonNeg | None = None
    text: Annotated[str, Field(max_length=4000)] = ""
class WSStress(DTO):
    type: Literal['stress.updated']='stress.updated'
    data: PersonalStress
class WSDashboard(DTO):
    type: Literal['dashboard.snapshot']='dashboard.snapshot'
    data: Dashboard
CallClientFrame = Annotated[WSAuth | WSAudio | WSAudioEnd | WSPing,Field(discriminator='type')]
ReadClientFrame = Annotated[WSAuth | WSPing,Field(discriminator='type')]
CallServerFrame = Annotated[
    WSAuthed
    | WSError
    | WSPong
    | WSCallReady
    | WSAck
    | WSCallSnapshot
    | WSTranscriptPartial,
    Field(discriminator='type'),
]
MeServerFrame = Annotated[WSAuthed | WSError | WSPong | WSStress,Field(discriminator='type')]
DashboardServerFrame = Annotated[WSAuthed | WSError | WSPong | WSDashboard,Field(discriminator='type')]
