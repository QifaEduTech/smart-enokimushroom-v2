import hashlib
import importlib.util
import json
from pathlib import Path
import time
import uuid
from PIL import Image
from fastapi import HTTPException
from .config import ROOT, RUNTIME
from .db import transaction, records, public, Record
from .domain import add, get_batch, alarm, event

def selected_model(db):
    return next((r for r in records(db,'model') if r.data.get('active')), None)

def _runtime_installed(model):
    """pt 权重依赖 Ultralytics；onnx 权重只需 onnxruntime（无需 torch）。"""
    if model and model.get('path','').lower().endswith('.onnx'):
        return importlib.util.find_spec('onnxruntime') is not None
    return importlib.util.find_spec('ultralytics') is not None

_ONNX_SESSIONS={}

def _onnx_session(model):
    key=(model['path'],model['sha256'])
    session=_ONNX_SESSIONS.get(key)
    if session is None:
        import onnxruntime as ort
        session=ort.InferenceSession(str(ROOT/model['path']),providers=['CPUExecutionProvider'])
        _ONNX_SESSIONS[key]=session
    return session

def _letterbox(image,size=640):
    import cv2
    import numpy as np
    height,width=image.shape[:2]
    scale=min(size/height,size/width)
    nh,nw=round(height*scale),round(width*scale)
    resized=cv2.resize(image,(nw,nh),interpolation=cv2.INTER_LINEAR)
    canvas=np.full((size,size,3),114,dtype=np.uint8)
    top,left=(size-nh)//2,(size-nw)//2
    canvas[top:top+nh,left:left+nw]=resized
    return canvas,scale,left,top

def _onnx_detections(model,image):
    """ONNX CPU 推理：letterbox 预处理 + NMS 后处理，返回与 Ultralytics 路径一致的结构。"""
    import cv2
    import numpy as np
    session=_onnx_session(model)
    canvas,scale,left,top=_letterbox(image)
    blob=canvas[:,:,::-1].astype(np.float32).transpose(2,0,1)[None]/255.0
    output=session.run(None,{session.get_inputs()[0].name:blob})[0][0]
    if output.ndim!=2 or output.shape[0]!=4+len(model['classes']):
        raise HTTPException(409, f'ONNX 输出形状 {output.shape} 与类别数不匹配')
    boxes_xywh=output[:4].T
    scores=output[4:].T
    class_ids=scores.argmax(axis=1)
    confidences=scores.max(axis=1)
    keep=confidences>=model.get('conf_threshold',.25)
    boxes_xywh,class_ids,confidences=boxes_xywh[keep],class_ids[keep],confidences[keep]
    detections=[]
    if len(confidences):
        nms=cv2.dnn.NMSBoxes([[max(0.,b[0]-b[2]/2),max(0.,b[1]-b[3]/2),b[2],b[3]] for b in boxes_xywh],
                             [float(s) for s in confidences],model.get('conf_threshold',.25),model.get('iou_threshold',.45))
        if len(nms):
            height,width=image.shape[:2]
            names=model['classes']
            for index in np.array(nms).flatten():
                cx,cy,bw,bh=(float(v) for v in boxes_xywh[index])
                x1=max(0.0,(cx-bw/2-left)/scale);y1=max(0.0,(cy-bh/2-top)/scale)
                x2=min(float(width),(cx+bw/2-left)/scale);y2=min(float(height),(cy+bh/2-top)/scale)
                if x2<=x1 or y2<=y1:continue
                class_id=int(class_ids[index]);confidence=float(confidences[index])
                label=names[class_id]
                detections.append({'label':label,'class_id':class_id,'confidence':confidence,
                    'bbox':[float(x1/width),float(y1/height),float((x2-x1)/width),float((y2-y1)/height)],
                    'x':float(x1/width),'y':float(y1/height),'width':float((x2-x1)/width),'height':float((y2-y1)/height),
                    '_pixels':(int(x1),int(y1),int(x2),int(y2))})
    detections.sort(key=lambda box:-box['confidence'])
    return detections

def _annotate_onnx(image,detections,path):
    import cv2
    colors=[(66,133,244),(219,68,55),(244,180,0),(15,157,88),(171,71,188)]
    for box in detections:
        x1,y1,x2,y2=box.pop('_pixels')
        cv2.rectangle(image,(x1,y1),(x2,y2),colors[box['class_id']%len(colors)],2)
        cv2.putText(image,f"{box['label']} {box['confidence']:.2f}",(x1,max(12,y1-5)),
                    cv2.FONT_HERSHEY_SIMPLEX,.5,colors[box['class_id']%len(colors)],1)
    cv2.imwrite(str(path),image)

def model_state(db):
    m=selected_model(db)
    exists=bool(m and (ROOT/m.data['path']).is_file())
    installed=bool(m and _runtime_installed(m.data))
    ready=exists and installed and bool(m and m.data.get('ready_verified'))
    return {'model_ready':ready,'model_configured':exists,'model':public(m) if m else None,
            'weight_exists':exists,'runtime_installed':installed,
            'reason': '模型已通过加载、类别与试推理检查' if ready else '未配置有效权重、推理运行依赖或未完成激活验证'}

def validate_runtime(model):
    if model['path'].lower().endswith('.onnx'):
        if importlib.util.find_spec('onnxruntime') is None:
            raise HTTPException(503,'请先安装 onnxruntime（ONNX 权重的推理依赖）')
        import numpy as np
        try:
            session=_onnx_session(model)
            meta=session.get_modelmeta().custom_metadata_map.get('names')
            if meta:
                import ast
                names=[v for _,v in sorted(ast.literal_eval(meta).items(),key=lambda item:int(item[0]))]
                if names!=model['classes']:raise ValueError('权重内置类别与manifest不一致')
            output=session.run(None,{session.get_inputs()[0].name:np.zeros((1,3,640,640),dtype=np.float32)})[0]
            if output.shape[1]!=4+len(model['classes']):raise ValueError(f'输出类别数 {output.shape[1]-4} 与 manifest 不一致')
        except HTTPException:raise
        except Exception as e:raise HTTPException(422,f'模型激活验证失败：{e}') from e
        return
    if importlib.util.find_spec('ultralytics') is None:raise HTTPException(503,'请先安装可选vision依赖：uv sync --extra vision')
    from ultralytics import YOLO
    import numpy as np
    try:
        engine=YOLO(str(ROOT/model['path']))
        if engine.task!='detect':raise ValueError('当前接口接收目标检测权重；分类/分割模型需使用对应适配器')
        if [engine.names[i] for i in range(len(engine.names))]!=model['classes']:
            raise ValueError('权重内置类别与manifest不一致')
        engine.predict(np.zeros((64,64,3),dtype=np.uint8),imgsz=64,verbose=False)
    except Exception as e:raise HTTPException(422,f'模型激活验证失败：{e}') from e

def register_model(db, data):
    path=(ROOT/data['path']).resolve()
    if not path.is_relative_to((ROOT/'models').resolve()) or not path.is_file() or path.suffix.lower() not in ('.pt','.onnx'):
        raise HTTPException(422,'模型须位于项目models目录，类型为pt或onnx')
    if not data.get('classes') or not isinstance(data['classes'],list) or not all(isinstance(c,str) and c.strip() for c in data['classes']):
        raise HTTPException(422,'必须提供有序类别名称列表')
    if len(set(data['classes']))!=len(data['classes']):raise HTTPException(422,'类别名称重复')
    digest=hashlib.sha256(path.read_bytes()).hexdigest()
    return add(db,'model',{'name':data['name'],'version':data['version'],'path':str(path.relative_to(ROOT)),
              'classes':data['classes'],'sha256':digest,'license':data.get('license','待确认'),'metrics':data.get('metrics',{}),
              'conf_threshold':data.get('conf_threshold',.25),'iou_threshold':data.get('iou_threshold',.45),'active':False})

def should_alarm(detections):
    return any(box.get('label') not in ('enoki','金针菇') for box in detections)

def save_image(content, filename):
    if len(content)>10*1024*1024:raise HTTPException(413,'图片最大10MB')
    import io
    try:
        image=Image.open(io.BytesIO(content))
        if image.format not in ('JPEG','PNG','WEBP') or image.width*image.height>16000000:
            raise ValueError('仅PNG/JPEG/WEBP且不超过1600万像素')
        image.load()
    except Exception as e:
        raise HTTPException(422,f'图片无效：{e}') from e
    folder=RUNTIME/'uploads';folder.mkdir(parents=True,exist_ok=True)
    path=folder/f'{uuid.uuid4().hex}.png';image.convert('RGB').save(path)
    return path

def infer(batch_id,path):
    with transaction() as db:
        get_batch(db,batch_id)
        status=model_state(db)
        if not status['model_ready']:
            raise HTTPException(503,{'message':status['reason'],'status':'model_not_ready'})
        model=status['model']
        if hashlib.sha256((ROOT/model['path']).read_bytes()).hexdigest()!=model['sha256']:
            raise HTTPException(409,'激活后的权重已被修改，须重新登记和验证')
    start=time.perf_counter()
    is_onnx=model['path'].lower().endswith('.onnx')
    if is_onnx:
        import cv2
        image=cv2.imread(str(path))
        if image is None:raise HTTPException(422,'图片无法解码')
        boxes=_onnx_detections(model,image)
        annotated=path.with_name(path.stem+'-detected.png')
        _annotate_onnx(image,boxes,annotated)
    else:
        from ultralytics import YOLO
        engine=YOLO(str(ROOT/model['path']))
        if engine.task!='detect':raise HTTPException(409,'权重任务类型不是目标检测')
        names=[engine.names[i] for i in range(len(engine.names))]
        if names!=model['classes']:
            raise HTTPException(409,'模型内置类别与登记manifest不同，拒绝使用')
        result=engine.predict(str(path),conf=model.get('conf_threshold',.25),iou=model.get('iou_threshold',.45),verbose=False)[0]
        boxes=[]
        if result.boxes is not None:
            for box in result.boxes:
                index=int(box.cls[0]);coords=box.xyxyn[0].tolist()
                boxes.append({'label':names[index],'class_id':index,'confidence':float(box.conf[0]),
                              'bbox':coords,'x':coords[0],'y':coords[1],'width':coords[2]-coords[0],'height':coords[3]-coords[1]})
        annotated=path.with_name(path.stem+'-detected.png')
        result.save(filename=str(annotated))
    data={'status':'succeeded','source':'model','model_version':model['version'],'model_id':model['id'],
          'model_sha256':model['sha256'],'detections':boxes,'elapsed_ms':round((time.perf_counter()-start)*1000,1),
          'path':str(path.relative_to(ROOT)),'annotated_path':str(annotated.relative_to(ROOT)),
          'risk_level':'PENDING','review_status':'pending','note':'检测候选待复核；置信度不代表严重程度'}
    data['parameters']={'conf_threshold':model.get('conf_threshold',.25),'iou_threshold':model.get('iou_threshold',.45)}
    with transaction() as db:
        row=add(db,'inference',data,batch_id)
        if should_alarm(boxes):alarm(db,batch_id,f'VISION:{row.id}','图像检出病害候选，请人工复核','model')
        event(db,batch_id,'图像检测完成',{'inference_id':row.id,'count':len(boxes)},'model')
        output=public(row)
        output['media_url']=f'/api/inferences/{row.id}/image'
        return output

def video_job(job_id):
    with transaction() as db:
        job=db.get(Record,job_id)
        if job.data['status']=='cancelled':return
        job.data=job.data|{'status':'running'}
        path=ROOT/job.data['path'];batch_id=job.batch_id
    capture=None;done=[]
    try:
        import cv2
        capture=cv2.VideoCapture(str(path))
        fps=capture.get(cv2.CAP_PROP_FPS) or 25
        every=max(1,int(fps*5));idx=0
        while len(done)<24:
            ok,frame=capture.read()
            if not ok:break
            if idx%every==0:
                with transaction() as db:
                    job=db.get(Record,job_id)
                    if job.data['status']=='cancelled':return
                file=RUNTIME/'uploads'/f'{uuid.uuid4().hex}.png';cv2.imwrite(str(file),frame)
                result=infer(batch_id,file);done.append(result['id'])
                with transaction() as db:
                    job=db.get(Record,job_id);job.data=job.data|{'frames':len(done),'inference_ids':done}
            idx+=1
        if not done:raise ValueError('没有可解码视频帧')
        with transaction() as db:
            job=db.get(Record,job_id)
            if job.data['status']!='cancelled':job.data=job.data|{'status':'succeeded','finished_at':time.time(),'frames':len(done),'inference_ids':done}
    except Exception as e:
        with transaction() as db:
            job=db.get(Record,job_id)
            if job.data['status']!='cancelled':job.data=job.data|{'status':'failed','error':str(getattr(e,'detail',e)),'finished_at':time.time()}
    finally:
        if capture is not None:capture.release()
