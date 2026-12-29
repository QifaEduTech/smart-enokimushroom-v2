"""Opt-in isolated UI test server. No model, downloads, or production DB writes.

Run: python tests/agent_ui_server.py --test-double --port 18089
All responses explicitly identify the model protocol test double.
"""
import argparse
import json
from pathlib import Path
import sys
import tempfile
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--test-double',action='store_true',required=True)
    parser.add_argument('--port',type=int,default=18089)
    args=parser.parse_args()
    import httpx
    import uvicorn
    from fastapi import FastAPI, Depends
    from fastapi.staticfiles import StaticFiles
    from llama_index.llms.ollama import Ollama
    from ollama import AsyncClient
    from app import db, api, agent_api, planting_agent as service
    from app.config import DEFAULTS
    from app.desktop import mount_desktop
    from app.domain import add
    from app.experiments import router as experiments
    from app.security import password_hash, admin

    cache=ROOT/'runtime/cache';cache.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='agent-ui-',dir=cache) as folder:
        db.initialize('sqlite:///'+str(Path(folder)/'test.sqlite'))
        config=DEFAULTS|{'agent_enabled':True,'agent_model':'protocol-double-NOT-A-MODEL',
                        'agent_base_url':'http://model.invalid'}
        service.settings=lambda:config
        agent_api.settings=lambda:config
        agent_api.save_settings=config.update

        async def readiness():
            return service.configuration()|{'ready':config['agent_enabled'],
              'tool_calling_verified':False,'reason':'界面测试替身，不是本地模型或真实分析'}
        service.probe=readiness
        def make_llm():
            def respond(request):
                body=json.loads(request.content)
                if body['messages'][-1]['role']=='tool':
                    tool=body['messages'][-1].get('name','')
                    message={'role':'assistant','content':
                        '【协议测试替身，非真实AI分析】已通过只读工具查询当前测试批次，请展开依据核对。[E1]'}
                else:
                    message={'role':'assistant','content':'','tool_calls':[
                        {'function':{'name':'read_current_batch','arguments':{}}}]}
                return httpx.Response(200,json={'model':config['agent_model'],'message':message,'done':True,
                                     'done_reason':'stop','prompt_eval_count':200,'eval_count':40})
            return Ollama(model=config['agent_model'],context_window=4096,thinking=False,
                async_client=AsyncClient(host='http://model.invalid',transport=httpx.MockTransport(respond),trust_env=False))
        service.build_llm=make_llm
        with db.transaction() as session:
            session.add(db.User(username='qa',password=password_hash('qa-password-only'),role='admin'))
            session.add(db.User(username='other',password=password_hash('qa-password-only'),role='operator'))
            b=db.Batch(code='AGENT-UI-ONLY',name='界面测试—非生产',room='测试菌房',state={})
            session.add(b);session.flush()
            add(session,'telemetry',{'temperature':15,'humidity':80,'co2':900,'lux':0,
                'quality':'VALID','source':'simulated'},b.id)
        app=FastAPI();app.include_router(api.router);app.include_router(experiments);app.include_router(agent_api.router)
        mount_desktop(app,ROOT)
        app.mount('/mobile',StaticFiles(directory=ROOT/'mobile/dist/build/h5',html=True),name='mobile')
        server=uvicorn.Server(uvicorn.Config(app,host='127.0.0.1',port=args.port,log_level='warning'))
        @app.post('/__qa_shutdown')
        def shutdown(user=Depends(admin)):
            server.should_exit=True
            return {'stopping':True}
        print(f'UI TEST DOUBLE ONLY: http://127.0.0.1:{args.port}',flush=True)
        try:server.run()
        finally:db._engine.dispose()


if __name__=='__main__':main()
