import io
from pathlib import Path
import pytest
from fastapi import HTTPException
from PIL import Image
from app import vision
from app.db import initialize,transaction,Batch,Record,records
from app.domain import add

def test_reject_bad_image_and_keep_original(tmp_path,monkeypatch):
    monkeypatch.setattr(vision,'RUNTIME',tmp_path)
    with pytest.raises(HTTPException):vision.save_image(b'not a jpeg','x.jpg')
    content=io.BytesIO();Image.new('RGB',(30,20),'green').save(content,format='PNG')
    path=vision.save_image(content.getvalue(),'../../untrusted.png')
    assert path.parent==tmp_path/'uploads'
    assert path.is_file() and Image.open(path).size==(30,20)

def test_cancelled_queued_video_does_not_restart(tmp_path):
    initialize('sqlite:///'+str(tmp_path/'video.sqlite'))
    with transaction() as db:
        row=add(db,'job',{'type':'video','status':'cancelled','path':'does-not-exist','frames':0},None);id=row.id
    vision.video_job(id)
    with transaction() as db:assert db.get(Record,id).data['status']=='cancelled'

def test_manifest_path_and_classes(tmp_path,monkeypatch):
    initialize('sqlite:///'+str(tmp_path/'manifest.sqlite'))
    monkeypatch.setattr(vision,'ROOT',tmp_path)
    (tmp_path/'outside.pt').write_bytes(b'not actual weights')
    with transaction() as db:
        with pytest.raises(HTTPException):vision.register_model(db,{'path':'outside.pt','classes':['a'],'name':'test','version':'v1'})
    (tmp_path/'models').mkdir();(tmp_path/'models/fake.pt').write_bytes(b'contract fixture only')
    with transaction() as db:
        with pytest.raises(HTTPException):vision.register_model(db,{'path':'models/fake.pt','classes':['a','a'],'name':'test','version':'v1'})
        row=vision.register_model(db,{'path':'models/fake.pt','classes':['a'],'name':'test','version':'v1'})
        assert not row.data['active']
        assert not vision.model_state(db)['model_ready']

def test_normal_enoki_detection_does_not_raise_disease_alarm():
    assert not vision.should_alarm([{'label':'enoki','class_id':2}])
    assert not vision.should_alarm([{'label':'金针菇','class_id':2}])
    assert vision.should_alarm([{'label':'green_mold','class_id':0}])
    assert vision.should_alarm([{'label':'cap_rot','class_id':1}])
    assert vision.should_alarm([{'label':'other_detection','class_id':0}])
    assert not vision.should_alarm([])

def test_no_document_is_not_generated_answer(tmp_path,monkeypatch):
    from app import knowledge
    initialize('sqlite:///'+str(tmp_path/'knowledge.sqlite'))
    monkeypatch.setattr(knowledge,'RUNTIME',tmp_path)
    monkeypatch.setattr(knowledge,'settings',lambda:{'embedding_base_url':'','embedding_model':'','embedding_api_key':'','llm_base_url':'','llm_model':'','llm_api_key':''})
    result=knowledge.ask('不存在的农药施用记录是什么？')
    assert result['citations']==[]
    assert '不足' in result['answer']
    assert not result['mode'].endswith('generated')
