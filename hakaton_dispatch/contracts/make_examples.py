from pathlib import Path
import json,base64
from backend.app.schemas import models as m
R=Path(__file__).parent/'examples'
def uid(i): return f'00000000-0000-4000-8000-{i:012d}'
t='2026-11-28T08:00:00Z'; now='2026-11-28T08:10:00Z'
def save(name,cls,data):
    obj=cls.model_validate(data); (R/f'{name}.json').write_text(obj.model_dump_json(indent=2)+'\n'); return obj.model_dump(mode='json')
user=save('user',m.User,dict(id=uid(1),display_name='Диспетчер Демо',role='dispatcher',department_id=uid(2)))
save('login',m.LoginResponse,dict(access_token='demo-mock-token-not-a-jwt',expires_in=3600,user=user))
shift=save('shift',m.Shift,dict(id=uid(3),dispatcher_id=uid(1),started_at=t))
seg=save('segment',m.TranscriptSegment,dict(id=uid(5),speaker='caller',text='Моему отцу 65 лет, у него боль в груди.',start_ms=0,end_ms=3000,confidence=.93))
seg2=dict(id=uid(6),speaker='dispatcher',text='Уточните, пожалуйста, адрес.',start_ms=3200,end_ms=5100,confidence=.95)
facts=[dict(code='age',status='known',value=65,unit='years',source='ai',evidence_segment_ids=[uid(5)]),dict(code='chest_pain',status='known',value=True,source='ai',evidence_segment_ids=[uid(5)]),dict(code='shortness_of_breath',status='unknown',value=None,source='ai')]
questions=[dict(id='q_location',text='Уточните адрес вызова.',fact_code='location',status='unanswered')]
suggestion=dict(status='insufficient_data',priority=None,reasons=['Демонстрационный протокол не подтверждён специалистом.'],evidence_segment_ids=[uid(5)],protocol_version='demo-unvalidated-v1')
call=dict(id=uid(4),shift_id=uid(3),dispatcher_id=uid(1),status='active',source='demo_replay',started_at=now)
detail=save('call-detail',m.CallDetail,dict(call=call,revision=3,transcript_revision=2,analysis_revision=1,analyzed_transcript_revision=2,analysis_input_revision=2,analyzed_input_revision=2,speech_status='open',contact={},transcript=[seg,seg2],facts=facts,questions=questions,suggestion=suggestion))
save('call-page',m.CallPage,dict(items=[call],total=1,limit=20,offset=0))
save('triage-input',m.TriageInput,dict(call_id=uid(4),transcript_revision=2,input_revision=2,transcript=[seg,seg2],manual_facts=[],protocol_version='demo-unvalidated-v1'))
save('triage-output',m.TriageOutput,dict(call_id=uid(4),based_on_transcript_revision=2,based_on_input_revision=2,facts=facts,questions=questions,suggestion=suggestion))
features=dict(window_start_ms=0,window_end_ms=5100,voiced_seconds=1.5,speech_rate_wpm=110,pitch_median_hz=135,rms_dbfs=-22,pause_ratio=.45,quality='low')
save('speech-batch',m.SpeechBatch,dict(call_id=uid(4),final_segments=[seg,seg2],dispatcher_acoustics=dict(features=features)))
save('audio-chunk',m.AudioChunk,dict(call_id=uid(4),speaker='caller',seq=0,start_ms=0,pcm_s16le_b64=base64.b64encode(bytes(640)).decode()))
save('stress-input',m.StressInput,dict(dispatcher_id=uid(1),workload=dict(shift_id=uid(3),measured_at=now,shift_elapsed_seconds=600,calls_last_60m=4,calls_this_shift=4,active_call_seconds=5,high_priority_calls_last_60m=1),acoustics=features))
result=save('stress-result',m.StressResult,dict(status='insufficient_data',score=None,zone='unknown',method_version='demo-v1',quality='low'))
point=dict(measured_at=now,result=result)
personal=save('personal-stress',m.PersonalStress,dict(shift_id=uid(3),current=point,revision=1))
save('stress-history',m.StressHistory,dict(shift_id=uid(3),points=[point]))
alert=dict(id=uid(7),department_id=uid(2),created_at=now,status='new',kind='department_overload',message='Демонстрация: повышенная совокупная нагрузка подразделения.')
dashboard=save('dashboard',m.Dashboard,dict(revision=1,summary=dict(department_id=uid(2),measured_at=now,active_dispatchers=6,calls_this_shift_total=20,green_count=2,yellow_count=2,red_count=2,unknown_count=0,mean_score=64,suppressed=False),history=[dict(measured_at=now,mean_score=64,suppressed=False)],alerts=[alert]))
save('alerts',m.AlertPage,dict(items=[alert]))
save('error',m.ErrorResponse,dict(error=dict(code='REVISION_CONFLICT',message='Данные изменились. Обновите карточку.',retryable=True)))
# Human-confirmed illustrative card; not a triage ground-truth label.
decision=dict(priority='red',decided_at=now,decided_by=uid(1),reviewed_analysis_revision=1,reason='Демонстрационное ручное решение, не медицинская рекомендация.')
save('call-card',m.CallCard,dict(call_id=uid(4),created_at=now,contact=dict(callback_phone=None,location='Учебный адрес'),priority='red',facts=facts,missing_fact_codes=['shortness_of_breath'],decision=decision,manual_override_reason='Учебный сценарий с непроверенным протоколом.'))
save('ws-call-snapshot',m.WSCallSnapshot,dict(data=detail))
save('ws-stress',m.WSStress,dict(data=personal))
save('ws-dashboard',m.WSDashboard,dict(data=dashboard))
print('Examples generated')
