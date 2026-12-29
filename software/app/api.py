import asyncio
import csv
import hashlib
import hmac
import io
import json
from pathlib import Path
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from zoneinfo import ZoneInfo
from fastapi import APIRouter,Depends,File,Form,Header,HTTPException,UploadFile
from fastapi.responses import FileResponse,HTMLResponse,StreamingResponse
from pydantic import BaseModel,Field,ConfigDict,field_validator
from sqlalchemy import select,text
from .config import ROOT,RUNTIME,settings,save_settings
from .db import transaction,Record,Batch,records,public
from .security import authorized,admin,operator,login
from . import domain as d,vision,knowledge,registry
from .report_render import render_report

router=APIRouter(prefix='/api')
POOL=ThreadPoolExecutor(max_workers=1,thread_name_prefix='mushroom-tasks')

@router.get('/mqtt/guest', include_in_schema=False)
def mqtt_guest(username: str = ''):
    """Let EMQX verify registered identities and admit other clients as guests."""
    if username:
        if username == settings()['emqx_username']:
            return {'result': 'ignore'}
        with transaction() as db:
            device = db.scalar(select(Record.id).where(Record.key == f'device:{username}'))
        if device is not None:
            return {'result': 'ignore'}
    return {'result': 'allow', 'is_superuser': False, 'acl': [
        {'permission': 'allow', 'action': 'all', 'topic': 'test/#'},
        {'permission': 'deny', 'action': 'all', 'topic': '#'},
        {'permission': 'deny', 'action': 'all', 'topic': '$SYS/#'},
    ]}

class Input(BaseModel):
    model_config=ConfigDict(extra='forbid')

class Login(Input):
    username:str=Field(min_length=1,max_length=80)
    password:str=Field(min_length=1,max_length=200)

class BatchCreate(Input):
    code:str=Field(pattern=r'^[A-Za-z0-9_-]{1,80}$')
    name:str=Field(min_length=1,max_length=120)
    room:str=Field(min_length=1,max_length=120)
    source:str='simulated'
    stage:str=Field(default='培育期',min_length=1,max_length=40)
    org_id:int|None=Field(default=None,gt=0,strict=True)
    room_id:int|None=Field(default=None,gt=0,strict=True)

class BatchEdit(Input):
    scenario:str|None=None
    mode:str|None=None
    stage:str|None=Field(default=None,min_length=1,max_length=40)
    archived:bool|None=None

class CommandInput(Input):
    device:str
    value:int=Field(ge=0,le=100,strict=True)

class Review(Input):
    action:str
    note:str=Field(min_length=1,max_length=1000)
    risk_level:str|None=None

    @field_validator('note')
    @classmethod
    def meaningful_note(cls,value):
        value=value.strip()
        if not value:raise ValueError('处理依据不能为空白')
        return value

class BindDevice(Input):
    device_id:str=Field(pattern=r'^[A-Za-z0-9_-]{1,80}$')
    batch_id:int=Field(gt=0,strict=True)

class Recipe(Input):
    temperature_max:float=Field(ge=5,le=40)
    humidity_min:float=Field(ge=0,le=99)
    humidity_recover:float=Field(ge=1,le=100)
    co2_max:float=Field(ge=400,le=8000)
    co2_recover:float=Field(ge=0,le=8000)
    # 光照下限为 0 表示关闭自动补光；启用时恢复阈值须大于下限，形成回差。
    lux_min:float=Field(default=0.0,ge=0,le=20000)
    lux_recover:float=Field(default=0.0,ge=0,le=20000)
    # AUTO 模式补光亮度：光照低于 lux_min 时上下排灯的开启亮度。
    light_brightness:int=Field(default=80,ge=0,le=100)
    hold_seconds:int=Field(ge=0,le=300)
    cooldown_seconds:int=Field(ge=5,le=600)
    note:str=Field(min_length=1,max_length=500)

class Question(Input):
    question:str=Field(min_length=2,max_length=2000)
    batch_id:int|None=None

class ModelInput(Input):
    name:str=Field(min_length=1,max_length=100)
    version:str=Field(min_length=1,max_length=80)
    path:str
    classes:list[str]
    license:str='待确认'
    metrics:dict=Field(default_factory=dict)
    conf_threshold:float=Field(default=0.25,gt=0,lt=1)
    iou_threshold:float=Field(default=0.45,gt=0,lt=1)

class Telemetry(Input):
    batch_id:int
    device_id:str=Field(min_length=1,max_length=80)
    message_id:str=Field(min_length=1,max_length=80)
    captured_at:float
    metrics:dict

class Ack(Input):
    command_id:str
    status:str
    note:str=Field(min_length=1,max_length=500)

def hardware(x_device_token:str|None=Header(default=None)):
    expected=settings().get('device_token','')
    if not expected or not x_device_token or not hmac.compare_digest(expected,x_device_token):
        raise HTTPException(401,'设备凭据无效')

@router.get('/health')
def health():
    try:
        with transaction() as db:
            db.execute(text('SELECT 1'));m=vision.model_state(db)
        from . import mqtt_gateway, camera_ingress
        return {'app':'mushroom-v2','instance':str(ROOT),'database':'ready','model_ready':m['model_ready'],
                'vision':m,'llm_configured':bool(settings()['llm_base_url'] and settings()['llm_model']),
                'embedding_configured':bool(settings()['embedding_base_url'] and settings()['embedding_model']),
                'embedding':knowledge.embedding_state(),
                'mqtt':mqtt_gateway.state(),
                'camera_receiver':camera_ingress.status(),
                'hardware':'interfaces_only','time':time.time()}
    except Exception as e:
        raise HTTPException(503,{'app':'mushroom-v2','database':'unavailable','error':type(e).__name__}) from e

@router.post('/auth/login')
def sign_in(body:Login):return login(body.username,body.password)

@router.get('/batches')
def batches(user=Depends(authorized)):
    with transaction() as db:return [public(b) for b in registry.scoped_batches(db,user)]

@router.post('/batches')
def create_batch(body:BatchCreate,user=Depends(operator)):
    if body.source not in ('simulated','replay','device'):raise HTTPException(422,'来源须为simulated/replay/device')
    with transaction() as db:
        if db.scalar(select(Batch).where(Batch.code==body.code)):raise HTTPException(409,'批次编号已存在')
        org_id=body.org_id or user['org_id']
        if org_id is None:
            default=db.scalar(select(Record).where(Record.key=='org:default'))
            org_id=default.id if default else None
        elif org_id!=user['org_id'] and not registry.is_global(user):raise HTTPException(403,'组织范围无效')
        if org_id is not None:registry.check_org_scope(db,user,org_id)
        room_id=body.room_id
        if room_id is None and org_id is not None:
            room=next((r for r in registry.list_rooms(db,{'role':'admin','org_id':org_id} if registry.is_global(user) else user,org_id)
                       if r.data.get('name')==body.room),None)
            room_id=room.id if room else None
        if room_id is not None:registry.get_room(db,room_id)
        row=Batch(code=body.code,name=body.name,room=body.room,source=body.source,stage=body.stage,org_id=org_id,room_id=room_id,
                  state={'outputs':{},'mode_version':1})
        db.add(row);db.flush();d.event(db,row.id,'批次创建',{'actor':user['username'],'source':body.source})
        return public(row)

@router.patch('/batches/{batch_id}')
def edit_batch(batch_id:int,body:BatchEdit,user=Depends(operator)):
    if body.scenario is not None and body.scenario not in d.SCENARIOS:raise HTTPException(422,'场景不存在')
    if body.mode is not None and body.mode not in d.MODES:raise HTTPException(422,'模式不存在')
    with transaction() as db:
        b=d.get_batch(db,batch_id)
        registry.check_batch_scope(db,user,b)
        if body.scenario and b.source!='simulated':raise HTTPException(409,'只有模拟批次可以切换场景')
        if b.archived and body.mode and body.mode!='PAUSED':raise HTTPException(409,'归档批次不可控制')
        changes=body.model_dump(exclude_none=True)
        if body.mode or body.scenario or body.archived or body.stage:
            b.state=b.state|{'mode_version':b.state.get('mode_version',1)+1,'outputs':{},'breaches':{},'last_tick':0}
            if body.scenario:
                b.state={k:v for k,v in b.state.items() if k not in ('simulation','simulation_scenario')}
            for cmd in records(db,'command',batch_id):
                if cmd.data['status']=='dispatched':cmd.data=cmd.data|{'status':'cancelled','finished_at':time.time(),'note':'模式/场景变更'}
        for key,val in changes.items():setattr(b,key,val)
        if body.archived:b.mode='PAUSED'
        d.event(db,batch_id,'批次设置变更',changes|{'actor':user['username']})
        return public(b)

@router.get('/batches/{batch_id}/overview')
def batch_overview(batch_id:int,user=Depends(authorized)):
    with transaction() as db:
        b=d.get_batch(db,batch_id);registry.check_batch_scope(db,user,b)
        return d.overview(db,batch_id)

@router.get('/batches/{batch_id}/telemetry')
def batch_telemetry(batch_id:int,device_code:str|None=None,start:float|None=None,end:float|None=None,
                    limit:int=500,user=Depends(authorized)):
    with transaction() as db:
        b=d.get_batch(db,batch_id);registry.check_batch_scope(db,user,b)
        rows=[r for r in records(db,'telemetry',batch_id,20000)]
        if start is not None:rows=[r for r in rows if r.at>=start]
        if end is not None:rows=[r for r in rows if r.at<end]
        if device_code:rows=[r for r in rows if r.data.get('device_code')==device_code]
        rows.reverse()
        return [public(r) for r in rows[:max(1,min(limit,2000))]]

@router.post('/batches/{batch_id}/commands')
def send_command(batch_id:int,body:CommandInput,user=Depends(operator)):
    with transaction() as db:
        b=d.get_batch(db,batch_id);registry.check_batch_scope(db,user,b)
        if b.mode!='MANUAL':raise HTTPException(409,'请先切换手动模式')
        return public(d.new_command(db,b,body.device,body.value,'manual',f'人工操作：{user["username"]}'))

@router.get('/batches/{batch_id}/recipe')
def read_recipe(batch_id:int,user=Depends(authorized)):
    with transaction() as db:
        b=d.get_batch(db,batch_id);registry.check_batch_scope(db,user,b);return d.recipe(db,batch_id)

@router.post('/batches/{batch_id}/recipe')
def set_recipe(batch_id:int,body:Recipe,user=Depends(operator)):
    if body.humidity_recover<=body.humidity_min or body.co2_recover>=body.co2_max:raise HTTPException(422,'恢复阈值需形成有效回差')
    if body.lux_min>0 and body.lux_recover<=body.lux_min:raise HTTPException(422,'光照恢复阈值须大于光照下限，形成有效回差')
    if body.lux_min==0 and body.lux_recover!=0:raise HTTPException(422,'光照下限为0表示关闭自动补光，恢复阈值也须为0')
    with transaction() as db:
        b=d.get_batch(db,batch_id);registry.check_batch_scope(db,user,b)
        version=max([r.data.get('version',1) for r in records(db,'recipe',batch_id,500)]+[1])+1
        row=d.add(db,'recipe',body.model_dump()|{'version':version,'stage':b.stage,'actor':user['username']},batch_id)
        b.state=b.state|{'breaches':{},'mode_version':b.state.get('mode_version',1)+1}
        for command in records(db,'command',batch_id):
            if command.data['status']=='dispatched':
                command.data=command.data|{'status':'cancelled','finished_at':time.time(),'note':'配方已更新，旧指令作废'}
        d.event(db,batch_id,'配方更新',{'version':version,'stage':b.stage})
        return public(row)

@router.get('/alarms')
def list_alarms(batch_id:int|None=None,limit:int=200,user=Depends(authorized)):
    with transaction() as db:
        if batch_id is not None:
            registry.check_batch_scope(db,user,d.get_batch(db,batch_id))
            return [public(r) for r in records(db,'alarm',batch_id,max(1,min(limit,1000)))]
        window=registry.scoped_record_window(db,user,'alarm',None,None,None,None,max(1,min(limit,1000)),0)
        return [public(r) for r in window['items']]

@router.post('/alarms/{id}/review')
def review_alarm(id:int,body:Review,user=Depends(operator)):
    with transaction() as db:
        row=db.get(Record,id)
        if not row or row.kind!='alarm':raise HTTPException(404,'告警不存在')
        registry.check_batch_scope(db,user,d.get_batch(db,row.batch_id))
        return public(d.review(db,row,body.action,body.note,body.risk_level,user['username']))

@router.post('/batches/{batch_id}/replay')
async def replay(batch_id:int,file:UploadFile=File(...),user=Depends(operator)):
    content=await file.read(2*1024*1024+1)
    if len(content)>2*1024*1024:raise HTTPException(413,'CSV最大2MB')
    try:
        rows=list(csv.DictReader(io.StringIO(content.decode('utf-8-sig'))))
        if not 1<=len(rows)<=5000:raise ValueError('应有1至5000行')
        parsed=[(float(row['captured_at']),d.validate_metrics({k:float(row[k]) for k in ('temperature','humidity','co2','lux')})) for row in rows]
    except (ValueError,KeyError,UnicodeError) as e:raise HTTPException(422,f'CSV格式错误：{e}')
    digest=hashlib.sha256(content).hexdigest()
    with transaction() as db:
        batch=d.get_batch(db,batch_id);registry.check_batch_scope(db,user,batch)
        if batch.source!='replay':raise HTTPException(409,'请创建回放来源的批次')
        for i,(at,metrics) in enumerate(parsed):d.sample(db,batch,metrics,'replay',f'{digest[:20]}-{i}',at,device_code='REPLAY')
        d.event(db,batch_id,'CSV回放导入',{'rows':len(rows),'sha256':digest},'replay')
    return {'rows':len(rows),'source':'replay'}

@router.post('/batches/{batch_id}/vision')
async def detect(batch_id:int,file:UploadFile=File(...),user=Depends(operator)):
    with transaction() as db:
        b=d.get_batch(db,batch_id);registry.check_batch_scope(db,user,b)
        if not vision.model_state(db)['model_ready']:raise HTTPException(503,{'status':'model_not_ready','message':'未配置权重或推理运行依赖，请在模型管理中接入。'})
    path=vision.save_image(await file.read(10*1024*1024+1),file.filename)
    try:return await asyncio.get_running_loop().run_in_executor(POOL,vision.infer,batch_id,path)
    except HTTPException:raise
    except Exception as e:raise HTTPException(422,f'模型推理失败：{type(e).__name__}；检查模型与类别') from e

@router.post('/batches/{batch_id}/video')
async def video(batch_id:int,file:UploadFile=File(...),user=Depends(operator)):
    with transaction() as db:
        b=d.get_batch(db,batch_id);registry.check_batch_scope(db,user,b)
        if not vision.model_state(db)['model_ready']:raise HTTPException(503,'模型未就绪')
    ext=Path(file.filename or '').suffix.lower()
    if ext not in ('.mp4','.avi','.mov'):raise HTTPException(422,'仅MP4/AVI/MOV')
    content=await file.read(100*1024*1024+1)
    if len(content)>100*1024*1024:raise HTTPException(413,'视频最大100MB')
    path=RUNTIME/'uploads'/f'{uuid.uuid4().hex}{ext}';path.write_bytes(content)
    with transaction() as db:
        row=d.add(db,'job',{'type':'video','status':'pending','path':str(path.relative_to(ROOT)),'frames':0},batch_id);id=row.id
    POOL.submit(vision.video_job,id)
    return {'id':id,'status':'pending','note':'每5秒抽1帧，最多24帧；不做跨帧去重统计'}

@router.get('/batches/{batch_id}/inferences')
def inferences(batch_id:int,user=Depends(authorized)):
    with transaction() as db:
        b=d.get_batch(db,batch_id);registry.check_batch_scope(db,user,b)
        return [public(r)|{'media_url':f'/api/inferences/{r.id}/image'} for r in records(db,'inference',batch_id)]

@router.get('/inferences/latest')
def inference_latest(user=Depends(authorized)):
    with transaction() as db:
        for row in records(db,'inference'):
            if row.batch_id is None:continue
            try:
                b=d.get_batch(db,row.batch_id);registry.check_batch_scope(db,user,b)
            except HTTPException:
                continue
            if not row.data.get('path'):continue
            output=public(row)|{'media_url':f'/api/inferences/{row.id}/image',
                                'annotated_url':f'/api/inferences/{row.id}/image?annotated=true'}
            return output
        raise HTTPException(404,'暂无检测记录')

@router.get('/inferences/{id}/image')
def image(id:int,annotated:bool=False,user=Depends(authorized)):
    with transaction() as db:
        row=db.get(Record,id)
        if not row or row.kind!='inference':raise HTTPException(404,'检测不存在')
        from .config import safe_file
        path=safe_file(row.data['annotated_path' if annotated else 'path'])
    if not path.is_file():raise HTTPException(404,'文件缺失')
    return FileResponse(path)

@router.get('/models')
def models(user=Depends(authorized)):
    with transaction() as db:return {'items':[public(r) for r in records(db,'model') if r.data.get('status')!='deleted'],**vision.model_state(db)}

@router.post('/models')
def model_add(body:ModelInput,user=Depends(admin)):
    with transaction() as db:return public(vision.register_model(db,body.model_dump()))

@router.post('/models/{id}/activate')
def activate_model(id:int,user=Depends(admin)):
    with transaction() as db:
        selected=db.get(Record,id)
        if not selected or selected.kind!='model':raise HTTPException(404,'模型不存在')
        file=(ROOT/selected.data['path']).resolve()
        if not file.is_file() or hashlib.sha256(file.read_bytes()).hexdigest()!=selected.data['sha256']:raise HTTPException(409,'模型文件缺失或已变更，请重新登记')
        vision.validate_runtime(selected.data)
        for row in records(db,'model'):
            row.data=row.data|{'active':row.id==id}
        selected.data=selected.data|{'ready_verified':True,'verified_at':time.time()}
        return public(selected)

@router.delete('/models/{id}')
def delete_model(id:int,user=Depends(admin)):
    with transaction() as db:
        row=db.get(Record,id)
        if not row or row.kind!='model' or row.data.get('status')=='deleted':raise HTTPException(404,'模型不存在')
        if row.data.get('active'):raise HTTPException(409,'模型已激活，请先激活其他模型再删除')
        if any(job.data.get('model_id')==id and job.data.get('status') in ('pending','running')
               for job in records(db,'training_job')):raise HTTPException(409,'模型由进行中的训练任务产生，任务结束后可删除')
        row.data=row.data|{'active':False,'status':'deleted'}
        return {'id':id,'status':'deleted','note':'登记记录已删除并从模型列表隐藏；权重文件未删除，检测历史保留原模型版本信息'}

@router.get('/jobs')
def jobs(user=Depends(authorized)):
    with transaction() as db:return [public(r) for r in records(db,'job')]

@router.post('/jobs/{id}/cancel')
def cancel_job(id:int,user=Depends(operator)):
    with transaction() as db:
        row=db.get(Record,id)
        if not row or row.kind!='job':raise HTTPException(404,'任务不存在')
        if row.data['status'] not in ('pending','running'):raise HTTPException(409,'任务不在运行中')
        row.data=row.data|{'status':'cancelled'};return public(row)

@router.get('/knowledge/documents')
def docs(user=Depends(authorized)):
    return [{k:v for k,v in row.items() if k!='chunks'} for row in knowledge.all_documents()]

@router.post('/knowledge/documents/{id}/restore')
def restore_doc(id:int,user=Depends(admin)):
    return knowledge.restore_document(id)

@router.post('/knowledge/documents')
async def upload_doc(file:UploadFile=File(...),source:str=Form(default='用户上传，需核验来源'),user=Depends(operator)):
    content=await file.read(20*1024*1024+1)
    return await asyncio.to_thread(knowledge.ingest,content,file.filename or 'document.txt',source[:500])

@router.delete('/knowledge/documents/{id}')
def delete_doc(id:int,user=Depends(admin)):
    with transaction() as db:
        row=db.get(Record,id)
        if not row or row.kind!='document':raise HTTPException(404,'文档不存在')
        row.data=row.data|{'active':False,'status':'archived'}
        return {'id':id,'status':'archived','note':'保留原件与历史引用，检索已移除；旧向量索引将失效'}

@router.post('/knowledge/index')
async def index_docs(user=Depends(admin)):
    return await asyncio.get_running_loop().run_in_executor(POOL,knowledge.build_index)

@router.post('/knowledge/ask')
async def ask_question(body:Question,user=Depends(operator)):
    return await asyncio.to_thread(knowledge.ask,body.question,body.batch_id)

@router.get('/batches/{batch_id}/archive')
def archive(batch_id:int,user=Depends(authorized)):
    with transaction() as db:
        b=d.get_batch(db,batch_id);registry.check_batch_scope(db,user,b)
        return d.overview(db,batch_id)|{kind:[public(r) for r in records(db,kind,batch_id,1000)] for kind in ('event','inference','report','answer','growth')}

@router.post('/batches/{batch_id}/reports')
def report(batch_id:int,date:str,period:str='day',user=Depends(operator)):
    with transaction() as db:
        try:
            b=d.get_batch(db,batch_id);registry.check_batch_scope(db,user,b)
            return public(d.make_report(db,batch_id,date,period))
        except ValueError:raise HTTPException(422,'日期格式为YYYY-MM-DD')

@router.get('/reports/{id}/export')
def export_report(id:int,format:str='html',user=Depends(authorized)):
    with transaction() as db:
        row=db.get(Record,id)
        if not row or row.kind!='report':raise HTTPException(404,'报告不存在')
        batch=d.get_batch(db,row.batch_id);data=public(row);code=batch.code
        registry.check_batch_scope(db,user,batch)
    if format == 'csv':
        return StreamingResponse(iter([render_report(code, data, 'csv')]),media_type='text/csv',headers={'Content-Disposition':f'attachment; filename=report-{id}.csv'})
    html = render_report(code, data, 'html')
    (RUNTIME/'reports'/f'report-{id}.html').write_bytes(html)
    return HTMLResponse(html)

@router.post('/reports/{id}/explain')
async def explain_report(id:int,user=Depends(operator)):
    with transaction() as db:
        row=db.get(Record,id)
        if not row or row.kind!='report':raise HTTPException(404,'报告不存在')
        registry.check_batch_scope(db,user,d.get_batch(db,row.batch_id))
        facts={k:v for k,v in row.data.items() if k!='analysis'};batch_id=row.batch_id
    question='请引用已有软件或种植资料，解释这份事实报告。只解释提供的周期数据，不将当前采样混入历史统计，不推断产量提升。报告：'+json.dumps(facts,ensure_ascii=False)
    result=await asyncio.to_thread(knowledge.ask,question,batch_id)
    with transaction() as db:
        row=db.get(Record,id);row.data=row.data|{'analysis':{'answer':result['answer'],'mode':result['mode'],'citations':result['citations'],'at':time.time()}}
    return result

@router.get('/settings')
def read_settings(user=Depends(admin)):
    c=settings();keys=('llm_base_url','llm_model','embedding_base_url','embedding_model')
    return {k:c[k] for k in keys}|{'llm_key_configured':bool(c['llm_api_key']),'embedding_key_configured':bool(c['embedding_api_key'])}

@router.put('/settings')
def update_settings(body:dict,user=Depends(admin)):
    allowed={'llm_base_url','llm_model','llm_api_key','embedding_base_url','embedding_model','embedding_api_key'}
    if set(body)-allowed:raise HTTPException(422,'包含不允许通过Web修改的配置')
    if any(not isinstance(v,str) or len(v)>2000 for v in body.values()):raise HTTPException(422,'配置值无效')
    for key in ('llm_base_url','embedding_base_url'):
        if body.get(key) and not body[key].startswith(('http://127.0.0.1:','http://localhost:','https://')):raise HTTPException(422,'远程模型使用HTTPS，本地可用HTTP')
    save_settings(body);return {'status':'saved'}

@router.post('/devices/telemetry',dependencies=[Depends(hardware)])
def ingest_device(body:Telemetry):
    with transaction() as db:
        b=d.get_batch(db,body.batch_id)
        if b.source!='device' or b.archived:raise HTTPException(409,'目标不是有效硬件批次')
        binding=db.scalar(select(Record).where(Record.key==f'device:{body.device_id}'))
        if not binding or binding.batch_id!=b.id:raise HTTPException(403,'设备未绑定该批次')
        registry.touch_device(db,body.device_id)
        return public(d.sample(db,b,body.metrics,'device',body.message_id,body.captured_at,device_code=body.device_id))

@router.post('/devices/bind')
def bind_device(body:BindDevice,user=Depends(admin)):
    device_id=body.device_id;batch_id=body.batch_id
    with transaction() as db:
        b=d.get_batch(db,batch_id);registry.check_batch_scope(db,user,b)
        if b.source!='device':raise HTTPException(409,'只能绑定device来源批次')
        row=registry._by_key(db,f'device:{device_id}')
        if row is None:
            row=registry.register_device(db,device_id,device_id,'controller',b.org_id,None,user['username'])
        return public(registry.bind_device_batch(db,row,batch_id,user['username']))

@router.get('/devices/{device_id}/commands',dependencies=[Depends(hardware)])
def device_commands(device_id:str):
    with transaction() as db:
        binding=db.scalar(select(Record).where(Record.key==f'device:{device_id}'))
        if not binding:raise HTTPException(404,'设备未绑定')
        return [public(r) for r in records(db,'command',binding.batch_id) if r.data['status']=='dispatched' and r.data['expires_at']>time.time()]

@router.post('/devices/{device_id}/ack',dependencies=[Depends(hardware)])
def device_ack(device_id:str,body:Ack):
    with transaction() as db:
        binding=db.scalar(select(Record).where(Record.key==f'device:{device_id}'))
        if not binding:raise HTTPException(404,'设备未绑定')
        row=next((r for r in records(db,'command',binding.batch_id) if r.data['command_id']==body.command_id),None)
        if not row:raise HTTPException(404,'指令不存在或不属于该设备批次')
        return public(d.acknowledge(db,row,body.status,body.note))

@router.post('/internal/stop')
async def stop_local(x_internal_token:str|None=Header(default=None)):
    expected=settings().get('storage_secret','')
    if not expected or not x_internal_token or not hmac.compare_digest(expected,x_internal_token):raise HTTPException(401,'仅允许项目管理脚本关闭服务')
    from nicegui import app
    app.shutdown()
    return {'status':'stopping'}
