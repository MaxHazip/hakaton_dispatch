import json
import subprocess
import sys
from pathlib import Path
import pytest
from pydantic import TypeAdapter,ValidationError
from backend.app.schemas import models as m
from backend.app.ai.ports import SpeechPort, TriagePort, StressPort
R=Path(__file__).parents[1]/'examples'
def read(n): return json.loads((R/f'{n}.json').read_text())
@pytest.mark.parametrize('name,cls',[('user',m.User),('shift',m.Shift),('segment',m.TranscriptSegment),('call-detail',m.CallDetail),('call-page',m.CallPage),('triage-input',m.TriageInput),('triage-output',m.TriageOutput),('speech-batch',m.SpeechBatch),('audio-chunk',m.AudioChunk),('stress-input',m.StressInput),('stress-result',m.StressResult),('personal-stress',m.PersonalStress),('stress-history',m.StressHistory),('dashboard',m.Dashboard),('alerts',m.AlertPage),('error',m.ErrorResponse),('call-card',m.CallCard),('ws-call-snapshot',m.CallServerFrame),('ws-stress',m.MeServerFrame),('ws-dashboard',m.DashboardServerFrame)])
def test_examples(name,cls): TypeAdapter(cls).validate_python(read(name))
def test_unknown_not_false():
    d=read('call-detail')['facts'][2]; d['value']=False
    with pytest.raises(ValidationError): m.Fact.model_validate(d)
def test_ai_evidence_required():
    d=read('call-detail')['facts'][0]; d['evidence_segment_ids']=[]
    with pytest.raises(ValidationError): m.Fact.model_validate(d)
def test_invalid_audio():
    d=read('audio-chunk'); d['pcm_s16le_b64']='abcd'
    with pytest.raises(ValidationError): m.AudioChunk.model_validate(d)
def test_no_priority_from_insufficient_data():
    d=read('triage-output')['suggestion']; d['priority']='green'
    with pytest.raises(ValidationError): m.TriageSuggestion.model_validate(d)

def test_versioned_script_contract():
    old = read('triage-output')
    for key in ('script_steps', 'scenario_id', 'scenario_version'):
        old.pop(key, None)
    assert m.TriageOutput.model_validate(old).script_steps == []
    step = dict(id='review_transcript', order=0, kind='action', text='Проверить расшифровку', status='pending')
    new = old | dict(scenario_id='synthetic_review', scenario_version='1', script_steps=[step])
    assert m.TriageOutput.model_validate(new).script_steps[0].id == step['id']
    with pytest.raises(ValidationError): m.TriageOutput.model_validate(new | {'scenario_version': None})
    with pytest.raises(ValidationError): m.TriageOutput.model_validate(new | {'script_steps': [step, step]})
    with pytest.raises(ValidationError): m.TriageOutput.model_validate(new | {'script_steps': [step | {'order': 2}, step | {'id': 'other'}]})

def test_shared_fact_catalogue():
    from backend.app.schemas.facts import BASE_FACT_CODES, FACT_FIELDS, valid_fact_value
    assert BASE_FACT_CODES == {
        'age', 'chest_pain', 'shortness_of_breath', 'blood_pressure',
        'dizziness', 'onset_minutes', 'loss_of_consciousness',
    }
    optional = {'can_speak_full_sentences', 'regained_consciousness', 'head_impact'}
    assert set(FACT_FIELDS) == BASE_FACT_CODES | optional
    for code in optional:
        assert FACT_FIELDS[code] == (bool, None)
        assert valid_fact_value(code, True)
        assert valid_fact_value(code, False)
        assert not valid_fact_value(code, 'false')
        assert not valid_fact_value(code, 1)
        assert not valid_fact_value(code, None)
    assert valid_fact_value('dizziness', True)
    assert valid_fact_value('onset_minutes', 10)
    assert valid_fact_value('loss_of_consciousness', False)
    assert not valid_fact_value('loss_of_consciousness', 'false')
    assert not valid_fact_value('onset_minutes', '10')
def test_unknown_stress_not_green():
    d=read('stress-result'); d['zone']='green'
    with pytest.raises(ValidationError): m.StressResult.model_validate(d)
def test_suppressed_privacy():
    d=read('dashboard')['summary']; d['suppressed']=True
    with pytest.raises(ValidationError): m.DepartmentSummary.model_validate(d)
def test_stress_input_rejects_transcript():
    d=read('stress-input'); d['transcript']=[]
    with pytest.raises(ValidationError): m.StressInput.model_validate(d)
def test_no_call_frame_on_dashboard():
    with pytest.raises(ValidationError): TypeAdapter(m.DashboardServerFrame).validate_python(read('ws-call-snapshot'))

def test_login_fixture():
    m.LoginResponse.model_validate(read('login'))

def test_ai_ports_import():
    assert all(callable(method) for method in (
        SpeechPort.open, SpeechPort.push, SpeechPort.flush, SpeechPort.close,
        TriagePort.analyze, StressPort.analyze,
    ))

def test_generated_artifacts_are_current():
    subprocess.run(
        [sys.executable, '-m', 'contracts.generate', '--check'],
        cwd=R.parents[1], check=True,
    )
