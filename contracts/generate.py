"""Regenerate OpenAPI, JSON Schema and TS from Pydantic DTOs. Not a running backend."""
from pathlib import Path
import inspect,json,sys
from typing import Annotated
from uuid import UUID
from fastapi import FastAPI, Depends, Query, Path as ApiPath
from fastapi.security import HTTPBearer
from pydantic import TypeAdapter
from backend.app.schemas import models as m
ROOT=Path(__file__).parent
CHECK = '--check' in sys.argv
stale = []

def write_generated(path, content):
    if CHECK:
        if not path.exists() or path.read_text(encoding='utf-8') != content:
            stale.append(path.relative_to(ROOT.parent))
    else:
        path.write_text(content, encoding='utf-8')

app=FastAPI(title='SMP API Contract',version='1.0.0',description='Contract only. Implement endpoints in backend; no server behavior is supplied.')
bearer=HTTPBearer()
errors={k:{'model':m.ErrorResponse,'description':desc} for k,desc in {400:'Bad request',401:'Unauthenticated',403:'Forbidden role',404:'Not found / inaccessible',409:'State or revision conflict',422:'Validation error',429:'Rate limited',503:'Service unavailable'}.items()}

def route(method,path,out,body=None,params=(),auth=True,status=200):
    async def contract_stub(**kwargs): raise NotImplementedError('contract only')
    sig=[]
    for name,typ,default in params: sig.append(inspect.Parameter(name,inspect.Parameter.KEYWORD_ONLY,annotation=typ,default=default))
    if body: sig.append(inspect.Parameter('body',inspect.Parameter.KEYWORD_ONLY,annotation=body))
    if auth: sig.append(inspect.Parameter('credentials',inspect.Parameter.KEYWORD_ONLY,default=Depends(bearer)))
    contract_stub.__signature__=inspect.Signature(sig)
    contract_stub.__name__=method.lower()+'_'+path.strip('/').replace('/','_').replace('{','').replace('}','')
    app.add_api_route('/api/v1'+path,contract_stub,methods=[method],response_model=out,status_code=status,responses=errors)

P=inspect.Parameter.empty
call=(('call_id',UUID,P),)
route('POST','/auth/login',m.LoginResponse,m.LoginRequest,auth=False)
route('GET','/users/me',m.User)
route('GET','/shifts/current',m.Shift|None)
route('POST','/shifts/start',m.Shift,status=201)
route('POST','/shifts/end',m.Shift,m.ShiftEnd)
route('POST','/calls',m.CallDetail,m.CallCreate,status=201)
route('GET','/calls',m.CallPage,params=(('limit',int,Query(20,ge=1,le=100)),('offset',int,Query(0,ge=0)),('status',m.CallStatus|None,Query(None))))
route('GET','/calls/{call_id}',m.CallDetail,params=call)
route('PATCH','/calls/{call_id}/facts/{code}',m.CallDetail,m.FactEdit,params=call+(('code',m.Code,P),))
route('PATCH','/calls/{call_id}/contact',m.CallDetail,m.ContactEdit,params=call)
route('PATCH','/calls/{call_id}/triage',m.CallDetail,m.TriageEdit,params=call)
route('POST','/calls/{call_id}/analysis/retry',m.CallDetail,m.AnalysisRetry,params=call)
route('POST','/calls/{call_id}/finish',m.CallCard,m.CallFinish,params=call)
route('POST','/calls/{call_id}/cancel',m.CallDetail,m.CallCancel,params=call)
route('GET','/calls/{call_id}/card',m.CallCard,params=call)
route('GET','/stress/me',m.PersonalStress)
route('GET','/stress/me/history',m.StressHistory,params=(('shift_id',UUID,Query(...)),))
route('GET','/dashboard/summary',m.Dashboard)
route('GET','/alerts',m.AlertPage)
route('POST','/alerts/{alert_id}/ack',m.Alert,params=(('alert_id',UUID,P),))
# Export only, never start app.
write_generated(ROOT/'schemas/openapi.json', json.dumps(app.openapi(),indent=2,ensure_ascii=False)+'\n')
models={n:c for n,c in vars(m).items() if isinstance(c,type) and issubclass(c,m.DTO) and c is not m.DTO}
union_names=['CallClientFrame','ReadClientFrame','CallServerFrame','MeServerFrame','DashboardServerFrame']
for n in union_names+['SpeechBatch','AudioChunk','TriageInput','TriageOutput','StressInput','StressResult']:
    s=TypeAdapter(getattr(m,n)).json_schema(); s['$schema']='https://json-schema.org/draft/2020-12/schema'
    write_generated(ROOT/'schemas'/f'{n}.json', json.dumps(s,indent=2,ensure_ascii=False)+'\n')
def ts(s):
    if '$ref' in s: return s['$ref'].split('/')[-1]
    if 'const' in s: return json.dumps(s['const'])
    if 'enum' in s: return ' | '.join(json.dumps(x) for x in s['enum'])
    if 'anyOf' in s or 'oneOf' in s: return ' | '.join(ts(x) for x in s.get('anyOf',s.get('oneOf',[])))
    t=s.get('type')
    if t=='array': return f'Array<{ts(s["items"])}>'
    if t in ('number','integer'): return 'number'
    if t in ('string','boolean','null'): return t
    raise ValueError(s)
lines=['// GENERATED from Python DTOs. Do not edit by hand.','// UUID and RFC3339 timestamps are strings. Runtime checks live in Python/JSON Schema.','']
for n in ['Role','Speaker','Priority','Zone','CallStatus','SpeechStatus','AnalysisStatus','Source','FactValue']:
    lines.append(f'export type {n} = {ts(TypeAdapter(getattr(m,n)).json_schema())};')
requests={'LoginRequest','ShiftEnd','CallCreate','FactEdit','ContactEdit','TriageEdit','AnalysisRetry','CallFinish','CallCancel'}
for n,c in models.items():
    s=c.model_json_schema(); required=set(s.get('required',[])); lines.append(f'\nexport interface {n} {{')
    for key,v in s['properties'].items():
        optional='?' if n in requests and key not in required else ''
        lines.append(f'  {key}{optional}: {ts(v)};')
    lines.append('}')
for n in union_names: lines.append(f'\nexport type {n} = {ts(TypeAdapter(getattr(m,n)).json_schema())};')
write_generated(ROOT.parent/'frontend/src/types/contracts.ts', '\n'.join(lines)+'\n')
if stale:
    sys.exit('Stale generated files; run python -m contracts.generate:\n' + '\n'.join(map(str, stale)))
print('Generated files are current' if CHECK else 'Generated schemas and TypeScript')
