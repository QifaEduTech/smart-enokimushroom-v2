"""Import external experiments and measurements; platform training lives in model_training."""
import hashlib
import json
from pathlib import Path
import math
import time
from fastapi import APIRouter,Depends,HTTPException
from pydantic import BaseModel,Field,ConfigDict
from .config import ROOT
from .security import authorized,admin,operator
from .db import transaction,records,public
from .domain import add,get_batch,event
from . import registry

router=APIRouter(prefix='/api')

class GrowthInput(BaseModel):
    model_config=ConfigDict(str_strip_whitespace=True,extra='forbid')
    note:str=Field(min_length=1,max_length=2000)
    stage:str=Field(min_length=1,max_length=40)
    height_mm:float|None=Field(default=None,ge=0,le=1000)
    count:int|None=Field(default=None,ge=0,le=100000)
    method:str=Field(default='人工观察',min_length=1,max_length=200)

@router.post('/batches/{batch_id}/growth')
def growth(batch_id:int,body:GrowthInput,user=Depends(operator)):
    with transaction() as db:
        b=get_batch(db,batch_id);registry.check_batch_scope(db,user,b)
        data=body.model_dump()|{'source':'manual','actor':user['username']}
        record=add(db,'growth',data,batch_id)
        if b.stage!=body.stage:
            b.stage=body.stage
            b.state=b.state|{'mode_version':b.state.get('mode_version',1)+1,'breaches':{}}
            for command in records(db,'command',batch_id):
                if command.data['status']=='dispatched':command.data=command.data|{'status':'cancelled','finished_at':time.time(),'note':'生长阶段变更，旧配方指令作废'}
        event(db,batch_id,'生长观察',{'growth_id':record.id,'note':body.note})
        return public(record)

@router.get('/batches/{batch_id}/growth')
def growth_list(batch_id:int,user=Depends(authorized)):
    with transaction() as db:
        b=get_batch(db,batch_id);registry.check_batch_scope(db,user,b)
        rows=[public(r) for r in records(db,'growth',batch_id)]
        measured=[r for r in rows if r.get('height_mm') is not None]
        rate=None
        if len(measured)>=2:
            elapsed=(measured[0]['at']-measured[-1]['at'])/86400
            if elapsed>=.01:rate=round((measured[0]['height_mm']-measured[-1]['height_mm'])/elapsed,3)
        return {'items':rows,'observed_height_change_mm_per_day':rate,'prediction':None,
                'note':'人工测量变化，仅在相同方法和尺度下比较；未训练成熟度/采收预测模型'}

@router.post('/experiments')
def import_experiment(body:dict,user=Depends(admin)):
    required=('name','dataset_version','model_version','split','metrics','source')
    if any(not body.get(k) for k in required):raise HTTPException(422,'需要name/dataset_version/model_version/split/metrics/source')
    if body['split'] not in ('test','val'):raise HTTPException(422,'只接受独立test或val结果')
    if not isinstance(body['metrics'],dict):raise HTTPException(422,'metrics格式错误')
    for key,value in body['metrics'].items():
        if isinstance(value,bool) or not isinstance(value,(float,int)) or not math.isfinite(value):raise HTTPException(422,'指标必须是有限数值')
        if key in ('precision','recall','map50','map50_95','accuracy') and not 0<=value<=1:raise HTTPException(422,'精度指标用0至1数值')
    encoded=json.dumps(body,ensure_ascii=False)
    if len(encoded)>50000:raise HTTPException(413,'实验摘要过大')
    with transaction() as db:return public(add(db,'experiment',body|{'source_type':'external_import','verified_by_app':False,'actor':user['username']}))

@router.get('/experiments')
def experiments(user=Depends(authorized)):
    with transaction() as db:return [public(r) for r in records(db,'experiment')]

@router.post('/datasets/validate')
def dataset_check(body:dict,user=Depends(admin)):
    relative=body.get('path','')
    root=(ROOT/relative).resolve()
    if not relative or not root.is_relative_to((ROOT/'datasets').resolve()) or not root.is_dir():raise HTTPException(422,'数据集必须在项目datasets目录')
    classes=body.get('classes',[])
    if not isinstance(classes,list) or not classes:raise HTTPException(422,'需要有序classes列表')
    counts={};errors=[];hashes={};duplicates=[]
    for split in ('train','val','test'):
        images=root/split/'images';labels=root/split/'labels';count=0
        if not images.is_dir():errors.append(f'{split}/images不存在');counts[split]=0;continue
        for img in images.iterdir():
            if img.suffix.lower() not in ('.jpg','.jpeg','.png','.webp'):continue
            count+=1
            if count>20000:raise HTTPException(413,'单分区最多检查20000张')
            digest=hashlib.sha256(img.read_bytes()).hexdigest()
            if digest in hashes and hashes[digest][0]!=split:duplicates.append([hashes[digest][1],str(img.relative_to(root))])
            hashes[digest]=(split,str(img.relative_to(root)))
            label=labels/(img.stem+'.txt')
            if not label.exists():errors.append(f'{split}/{img.name}缺少标签');continue
            for n,line in enumerate(label.read_text('utf-8-sig').splitlines(),1):
                if not line.strip():continue
                try:
                    values=line.split()
                    if len(values)!=5:raise ValueError()
                    class_id=int(values[0]);x,y,w,h=map(float,values[1:])
                    if not 0<=class_id<len(classes) or not all(math.isfinite(v) for v in (x,y,w,h)) or not (0<w<=1 and 0<h<=1 and w/2<=x<=1-w/2 and h/2<=y<=1-h/2):raise ValueError()
                except ValueError:errors.append(f'{split}/{label.name}:{n}标签无效')
        counts[split]=count
    report={'path':relative,'classes':classes,'counts':counts,'errors':errors[:200],
            'cross_split_duplicates':duplicates[:200],'valid':not errors and not duplicates and all(counts.values()),
            'note':'仅校验结构、框范围和完全重复图片；近重复/同菌袋划分与标注质量仍需人工复核，不进行训练。'}
    with transaction() as db:return public(add(db,'dataset',report))
