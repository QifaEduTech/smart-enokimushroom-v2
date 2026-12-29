"""Real MySQL/session verification with the production model DISABLED.

prepare creates one archived verification conversation; check verifies it after
standard restart. No model runtime or weights are installed or invoked.
"""
import argparse
import json
from pathlib import Path
import sys
import time

import httpx

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from app.config import settings


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('phase',choices=['prepare','check'])
    phase=parser.parse_args().phase
    credentials=dict(line.split(': ',1) for line in (ROOT/'runtime/login.local.txt').read_text('utf-8').splitlines() if ': ' in line)
    file=ROOT/'runtime/agent-live-session.json';report=ROOT/'docs/generated/agent-live-verification.json'
    checks=[]
    def check(condition,name):
        if not condition:raise AssertionError(name)
        checks.append({'check':name,'passed':True})
    with httpx.Client(base_url=f'http://127.0.0.1:{settings()["web_port"]}',timeout=20,trust_env=False) as c:
        check(c.get('/api/health').json()['database']=='ready','actual MySQL ready')
        check(c.get('/api/agent/sessions').status_code==401,'anonymous denied')
        login=c.post('/api/auth/login',json={'username':credentials['Username'],'password':credentials['Password']})
        login.raise_for_status();c.headers['Authorization']='Bearer '+login.json()['token']
        status=c.get('/api/agent/status').json()
        check(status['agent_enabled'] is False and status['ready'] is False,'local model remains disabled')
        if phase=='prepare':
            batches=c.get('/api/batches').json();bid=next((b['id'] for b in batches if not b['archived']),None)
            created=c.post('/api/agent/sessions',json={'batch_id':bid,'title':'AGENT-CONTRACT-NO-MODEL'})
            created.raise_for_status();sid=created.json()['id'];file.write_text(json.dumps({'session_id':sid,'batch_id':bid}),encoding='utf-8')
            check(c.get('/api/agent/sessions',params={'batch_id':bid} if bid else {}).status_code==200,'session list readable')
            message=c.post(f'/api/agent/sessions/{sid}/messages',json={'message':'未配置模型的接口校验','request_id':'live-verify-0001'})
            check(message.status_code==503,'unconfigured generation rejected')
            check(c.get(f'/api/agent/sessions/{sid}').json()['turns']==[],'no pretend answer written')
            check(c.post(f'/api/agent/sessions/{sid}/archive').status_code==200,'verification session archived')
            report.write_text(json.dumps({'prepare':checks,'note':'No model inference; one archived MySQL session retained'},indent=2),encoding='utf-8')
        else:
            saved=json.loads(file.read_text('utf-8'));sid=saved['session_id']
            conversation=c.get(f'/api/agent/sessions/{sid}').json()
            check(conversation['session']['archived'] and conversation['turns']==[],'archived session survives restart')
            check(c.get('/desktop/').status_code==200 and c.get('/mobile/').status_code==200,'both frontends served')
            check(not (ROOT/'env/ollama/ollama.exe').exists() and not (ROOT/'models/ollama').exists(),'no local Ollama runtime or weights installed')
            result=json.loads(report.read_text('utf-8'));result['after_restart']=checks;result['at']=time.time()
            report.write_text(json.dumps(result,indent=2),encoding='utf-8')
    print(f'{phase}: {len(checks)} live checks passed')


if __name__=='__main__':main()
