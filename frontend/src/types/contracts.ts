// GENERATED from Python DTOs. Do not edit by hand.
// UUID and RFC3339 timestamps are strings. Runtime checks live in Python/JSON Schema.

export type Role = "dispatcher" | "supervisor";
export type Speaker = "caller" | "dispatcher";
export type Priority = "green" | "yellow" | "red";
export type Zone = "green" | "yellow" | "red" | "unknown";
export type CallStatus = "active" | "completed" | "cancelled";
export type SpeechStatus = "open" | "draining" | "complete" | "failed";
export type AnalysisStatus = "pending" | "ready" | "insufficient_data" | "unavailable";
export type Source = "dual_channel" | "demo_replay" | "manual";
export type FactValue = boolean | number | number | string | Pressure;

export interface ErrorItem {
  path: string;
  message: string;
}

export interface ErrorBody {
  code: string;
  message: string;
  retryable: boolean;
  details: Array<ErrorItem>;
}

export interface ErrorResponse {
  error: ErrorBody;
}

export interface User {
  id: string;
  display_name: string;
  role: "dispatcher" | "supervisor";
  department_id: string;
}

export interface LoginRequest {
  login: string;
  password: string;
}

export interface LoginResponse {
  access_token: string;
  token_type: "bearer";
  expires_in: number;
  user: User;
}

export interface Shift {
  id: string;
  dispatcher_id: string;
  started_at: string;
  ended_at: string | null;
}

export interface ShiftEnd {
  shift_id: string;
}

export interface CallCreate {
  source?: "dual_channel" | "demo_replay" | "manual";
}

export interface Contact {
  callback_phone: string | null;
  location: string | null;
}

export interface TranscriptSegment {
  id: string;
  speaker: "caller" | "dispatcher";
  text: string;
  start_ms: number;
  end_ms: number;
  confidence: number | null;
}

export interface Pressure {
  systolic: number;
  diastolic: number;
}

export interface Fact {
  code: string;
  status: "known" | "unknown" | "conflict";
  value: boolean | number | number | string | Pressure | null;
  unit: string | null;
  source: "ai" | "dispatcher";
  evidence_segment_ids: Array<string>;
}

export interface FactEdit {
  expected_revision: number;
  status: "known" | "unknown";
  value: boolean | number | number | string | Pressure | null;
  unit?: string | null;
  reason: string;
}

export interface ContactEdit {
  expected_revision: number;
  contact: Contact;
}

export interface Question {
  id: string;
  text: string;
  fact_code: string;
  status: "unanswered" | "answered" | "needs_review";
}

export interface ScriptStep {
  id: string;
  order: number;
  kind: "question" | "action";
  text: string;
  status: "pending" | "completed" | "skipped";
}

export interface ScenarioScript {
  scenario_id: string | null;
  scenario_version: string | null;
  script_steps: Array<ScriptStep>;
}

export interface TriageSuggestion {
  status: "pending" | "ready" | "insufficient_data" | "unavailable";
  priority: "green" | "yellow" | "red" | null;
  reasons: Array<string>;
  evidence_segment_ids: Array<string>;
  protocol_version: string | null;
}

export interface TriageDecision {
  priority: "green" | "yellow" | "red";
  decided_at: string;
  decided_by: string;
  reviewed_analysis_revision: number;
  reason: string;
}

export interface TriageEdit {
  expected_revision: number;
  reviewed_analysis_revision: number;
  priority: "green" | "yellow" | "red";
  reason: string;
}

export interface AnalysisRetry {
  expected_revision: number;
}

export interface CallSummary {
  id: string;
  shift_id: string;
  dispatcher_id: string;
  status: "active" | "completed" | "cancelled";
  source: "dual_channel" | "demo_replay" | "manual";
  started_at: string;
  ended_at: string | null;
  confirmed_priority: "green" | "yellow" | "red" | null;
}

export interface CallDetail {
  scenario_id: string | null;
  scenario_version: string | null;
  script_steps: Array<ScriptStep>;
  call: CallSummary;
  revision: number;
  transcript_revision: number;
  analysis_revision: number;
  analyzed_transcript_revision: number | null;
  analysis_input_revision: number;
  analyzed_input_revision: number | null;
  speech_status: "open" | "draining" | "complete" | "failed";
  contact: Contact;
  transcript: Array<TranscriptSegment>;
  facts: Array<Fact>;
  questions: Array<Question>;
  suggestion: TriageSuggestion;
  decision: TriageDecision | null;
}

export interface CallPage {
  items: Array<CallSummary>;
  total: number;
  limit: number;
  offset: number;
}

export interface CallFinish {
  expected_revision: number;
  manual_override_reason?: string | null;
}

export interface CallCancel {
  expected_revision: number;
  reason: string;
}

export interface CallCard {
  call_id: string;
  created_at: string;
  contact: Contact;
  priority: "green" | "yellow" | "red";
  facts: Array<Fact>;
  missing_fact_codes: Array<string>;
  decision: TriageDecision;
  manual_override_reason: string | null;
  protocol_notes: Array<string>;
}

export interface Workload {
  shift_id: string;
  measured_at: string;
  shift_elapsed_seconds: number;
  calls_last_60m: number;
  calls_this_shift: number;
  active_call_seconds: number;
  high_priority_calls_last_60m: number;
}

export interface AcousticFeatures {
  window_start_ms: number;
  window_end_ms: number;
  voiced_seconds: number;
  speech_rate_wpm: number | null;
  pitch_median_hz: number | null;
  rms_dbfs: number | null;
  pause_ratio: number | null;
  quality: "good" | "low" | "unavailable";
}

export interface Baseline {
  speech_rate_wpm: number | null;
  pitch_median_hz: number | null;
  rms_dbfs: number | null;
  pause_ratio: number | null;
  sample_seconds: number;
}

export interface StressFactor {
  code: string;
  contribution: number;
  explanation: string;
}

export interface StressResult {
  status: "ready" | "insufficient_data" | "unavailable";
  score: number | null;
  zone: "green" | "yellow" | "red" | "unknown";
  factors: Array<StressFactor>;
  method_version: string;
  quality: "good" | "low" | "unavailable";
}

export interface StressPoint {
  measured_at: string;
  result: StressResult;
}

export interface PersonalStress {
  shift_id: string | null;
  current: StressPoint | null;
  revision: number;
}

export interface StressHistory {
  shift_id: string;
  points: Array<StressPoint>;
}

export interface DepartmentSummary {
  department_id: string;
  measured_at: string;
  active_dispatchers: number;
  calls_this_shift_total: number;
  green_count: number | null;
  yellow_count: number | null;
  red_count: number | null;
  unknown_count: number | null;
  mean_score: number | null;
  suppressed: boolean;
}

export interface DepartmentPoint {
  measured_at: string;
  mean_score: number | null;
  suppressed: boolean;
}

export interface Alert {
  id: string;
  department_id: string;
  created_at: string;
  status: "new" | "acknowledged";
  kind: "department_overload";
  message: string;
  acknowledged_at: string | null;
}

export interface AlertPage {
  items: Array<Alert>;
}

export interface Dashboard {
  revision: number;
  summary: DepartmentSummary;
  history: Array<DepartmentPoint>;
  alerts: Array<Alert>;
}

export interface AudioChunk {
  call_id: string;
  speaker: "caller" | "dispatcher";
  seq: number;
  start_ms: number;
  pcm_s16le_b64: string;
}

export interface AcousticUpdate {
  speaker: "dispatcher";
  features: AcousticFeatures;
}

export interface SpeechBatch {
  call_id: string;
  final_segments: Array<TranscriptSegment>;
  dispatcher_acoustics: AcousticUpdate | null;
}

export interface TriageInput {
  call_id: string;
  transcript_revision: number;
  input_revision: number;
  transcript: Array<TranscriptSegment>;
  manual_facts: Array<Fact>;
  protocol_version: string;
}

export interface TriageOutput {
  scenario_id: string | null;
  scenario_version: string | null;
  script_steps: Array<ScriptStep>;
  call_id: string;
  based_on_transcript_revision: number;
  based_on_input_revision: number;
  facts: Array<Fact>;
  questions: Array<Question>;
  suggestion: TriageSuggestion;
}

export interface StressInput {
  dispatcher_id: string;
  workload: Workload;
  acoustics: AcousticFeatures | null;
  baseline: Baseline | null;
}

export interface WSAuth {
  type: "auth";
  access_token: string;
}

export interface WSAudio {
  type: "audio.chunk";
  data: AudioChunk;
}

export interface WSAudioEnd {
  type: "audio.end";
}

export interface WSPing {
  type: "ping";
}

export interface WSPong {
  type: "pong";
}

export interface WSAuthed {
  type: "auth.ok";
}

export interface WSError {
  type: "error";
  error: ErrorBody;
}

export interface NextSeq {
  caller: number;
  dispatcher: number;
}

export interface WSCallReady {
  type: "call.ready";
  call_id: string;
  next_seq: NextSeq;
}

export interface WSAck {
  type: "audio.ack";
  speaker: "caller" | "dispatcher";
  seq: number;
  next_seq: number;
}

export interface WSCallSnapshot {
  type: "call.snapshot";
  data: CallDetail;
}

export interface WSTranscriptPartial {
  type: "transcript.partial";
  call_id: string;
  speaker: "caller" | "dispatcher";
  start_ms: number | null;
  text: string;
}

export interface WSStress {
  type: "stress.updated";
  data: PersonalStress;
}

export interface WSDashboard {
  type: "dashboard.snapshot";
  data: Dashboard;
}

export type CallClientFrame = WSAuth | WSAudio | WSAudioEnd | WSPing;

export type ReadClientFrame = WSAuth | WSPing;

export type CallServerFrame = WSAuthed | WSError | WSPong | WSCallReady | WSAck | WSCallSnapshot | WSTranscriptPartial;

export type MeServerFrame = WSAuthed | WSError | WSPong | WSStress;

export type DashboardServerFrame = WSAuthed | WSError | WSPong | WSDashboard;
