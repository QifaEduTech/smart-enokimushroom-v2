"""Verify the running MySQL-backed system; no fake model prediction or LLM calls.
Creates login sessions, updates the demo's factual reports, and records queries.
"""
from datetime import datetime,timedelta
import json
from pathlib import Path
import re
import sys
import time
from zoneinfo import ZoneInfo
import httpx

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from app.config import settings

def main():
    credentials=(ROOT/'runtime/login.local.txt').read_text('utf-8')
    password=re.search(r'^Password: (.+)$',credentials,re.M)[1].strip()
    cfg=settings();base=f'http://127.0.0.1:{cfg["web_port"]}'
    checks=[]
    def check(condition,label):
        checks.append({'check':label,'passed':bool(condition)})
        if not condition:raise AssertionError(label)
    with httpx.Client(base_url=base,timeout=60) as c:
        h=c.get('/api/health').json()
        check(h['app']=='mushroom-v2' and h['database']=='ready','Application and MySQL readiness')
        check(h['embedding']['ready'] and h['embedding']['provider']=='local_fastembed','Local Chinese embedding ready')
        check(c.get('/api/batches').status_code==401,'Anonymous business access denied')
        check(c.post('/api/auth/login',json={'username':'admin','password':'invalid'}).status_code==401,'Invalid login rejected')
        r=c.post('/api/auth/login',json={'username':'admin','password':password});check(r.status_code==200,'Login on actual MySQL')
        c.headers['Authorization']='Bearer '+r.json()['token']
        batches=c.get('/api/batches').json();b=next(x for x in batches if x['code']=='ENOKI-DEMO-001');id=b['id']
        overview=c.get(f'/api/batches/{id}/overview').json()
        check(overview['batch']['source']=='simulated','Demo source explicitly simulated')
        latest=overview['latest'];check(latest and 0<=time.time()-latest['at']<=20,'Fresh double-precision telemetry')
        check(all(x['batch_id']==id for x in overview['alarms']+overview['commands']),'Alarm and command batch binding')
        day=datetime.now(ZoneInfo('Asia/Shanghai')).date()
        day_report=c.post(f'/api/batches/{id}/reports',params={'date':day.isoformat()}).json()
        repeat=c.post(f'/api/batches/{id}/reports',params={'date':day.isoformat()}).json()
        check(day_report['id']==repeat['id'],'Daily report idempotency')
        week=c.post(f'/api/batches/{id}/reports',params={'date':(day-timedelta(days=6)).isoformat(),'period':'week'}).json()
        check(week['period']=='week' and week['batch_id']==id,'Seven-day factual report')
        for format in ('html','csv'):
            export=c.get(f'/api/reports/{day_report["id"]}/export',params={'format':format})
            check(export.status_code==200 and b['code'] in export.text,'Report '+format+' export')
        relevant=c.post('/api/knowledge/ask',json={'question':'CO₂超限后系统如何处理？','batch_id':id}).json()
        check(relevant['mode']=='vector_evidence' and len(relevant['citations'])>0,'Real local vector retrieval with source citations')
        unrelated=c.post('/api/knowledge/ask',json={'question':'火星客运航班的票价是多少？','batch_id':id}).json()
        check(unrelated['citations']==[] and '不足' in unrelated['answer'],'No evidence answer remains explicit')
        check(c.post(f'/api/batches/{id}/vision',files={'file':('fixture.png',b'contract-only')}).status_code==503,'No weights fail closed before inference')
        for name,expected in [('contract-valid',True),('contract-invalid',False)]:
            result=c.post('/api/datasets/validate',json={'path':'datasets/'+name,'classes':['demo_target']}).json()
            check(result['valid'] is expected,'Dataset contract '+name)
        mobile=c.get('/mobile/');check(mobile.status_code==200,'Production uni-app entry')
        for path in re.findall(r'(?:src|href)="(/mobile/assets/[^" ]+)"',mobile.text):
            check(c.get(path).status_code==200,'uni-app built asset '+path.rsplit('/',1)[-1])
        check(c.get(f'/api/batches/{id}/growth').status_code==200,'Growth observation API')
        archive=c.get(f'/api/batches/{id}/archive').json()
        check(any(x['id']==day_report['id'] for x in archive['report']),'Archive links actual report')
        result={'at':time.time(),'base_url':base,'checks':checks,'count':len(checks),
                'database':'Actual project MySQL, not SQLite','batch_id':id,
                'model':'not configured; no actual YOLO or LLM inference claimed'}
        (ROOT/'runtime/live-verification.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf-8')
        print(f'{len(checks)} live checks passed; evidence runtime/live-verification.json')

if __name__=='__main__':main()
