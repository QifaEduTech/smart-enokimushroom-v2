import asyncio
import logging
from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
from nicegui import app,ui
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select
from .config import settings,directories,ROOT,RUNTIME
from .db import initialize,transaction,records,Batch
from .api import router,POOL
from .experiments import router as experiment_router
from .domain import tick,make_report
from .ui import configure_ui
from .desktop import mount_desktop
from .agent_api import router as agent_router
from .admin_api import router as admin_router
from .ops_api import router as ops_router
from .planting_agent import recover_interrupted
from .batch_analysis_api import router as batch_analysis_router
from . import camera_ingress, mqtt_gateway, model_training, annotation, hardware_workbench, analysis_handoff, report_chain, product_trace

from . import report_proof_api, product_trace_api

directories()
logging.basicConfig(filename=RUNTIME/'logs/business.log',level=logging.INFO,format='%(asctime)s %(levelname)s %(message)s',encoding='utf-8')
initialize()
with transaction() as db:
    for job in records(db,'job'):
        if job.data.get('status') in ('running','pending'):
            job.data=job.data|{'status':'interrupted','error':'服务重启，任务未完成；请重新提交'}
app.include_router(router)
app.include_router(experiment_router)
app.include_router(agent_router)
app.include_router(admin_router)
app.include_router(ops_router)
app.include_router(batch_analysis_router)
app.include_router(analysis_handoff.router)
app.include_router(report_chain.router)
app.include_router(report_proof_api.router)
app.include_router(product_trace_api.router)
app.include_router(product_trace.router)
app.include_router(model_training.router)
app.include_router(annotation.router)
app.include_router(hardware_workbench.router)
recover_interrupted()
model_training.recover_interrupted()
mobile=ROOT/'mobile/dist/build/h5'
if mobile.exists():app.mount('/mobile',StaticFiles(directory=mobile,html=True),name='mobile')
desktop_ready=mount_desktop(app,ROOT)
if not desktop_ready:
    configure_ui('')

async def periodic():
    last_report_day=None
    while True:
        try:
            await asyncio.to_thread(tick)
            today=datetime.now(ZoneInfo('Asia/Shanghai')).date()
            if last_report_day!=today:
                with transaction() as db:
                    for batch in db.scalars(select(Batch)):
                        make_report(db,batch.id,(today-timedelta(days=1)).isoformat(),'day')
                        if today.weekday()==0:make_report(db,batch.id,(today-timedelta(days=7)).isoformat(),'week')
                last_report_day=today
        except asyncio.CancelledError:raise
        except Exception:logging.exception('周期任务失败')
        await asyncio.sleep(2)

task=None
async def startup():
    global task
    task=asyncio.create_task(periodic())
    await mqtt_gateway.start()
    await asyncio.to_thread(camera_ingress.start)
async def shutdown():
    # 死亡探针：走到这里=优雅关闭（收到停止指令/Ctrl+C）；被外部强杀时不会出现这条日志。
    (RUNTIME/'logs'/'shutdown.log').open('a',encoding='utf-8').write(
        time.strftime('%Y-%m-%d %H:%M:%S ')+'应用优雅关闭（收到停止指令或进程收到退出信号）\n')
    await asyncio.to_thread(camera_ingress.stop)
    if task:
        task.cancel()
        try:await task
        except asyncio.CancelledError:pass
    await mqtt_gateway.stop()
    await asyncio.to_thread(model_training.terminate_active)
    await asyncio.to_thread(model_training.POOL.shutdown,wait=True,cancel_futures=True)
    await asyncio.to_thread(POOL.shutdown,wait=True,cancel_futures=True)
app.on_startup(startup);app.on_shutdown(shutdown)
cfg=settings()
ui.run(host=cfg['web_host'],port=cfg['web_port'],title='菇智未来 · 竞赛工作台',language='zh-CN',
       storage_secret=cfg['storage_secret'],reload=False,show=False,fastapi_docs=True)
