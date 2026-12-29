import io
import threading
import time
import zipfile

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from app import annotation, hardware_workbench, model_training
from app.config import ROOT
from app.api import router as api_router
from app.db import Record, initialize, transaction
from app.security import create_admin, password_hash
from app.db import User


@pytest.fixture
def client(tmp_path):
    initialize('sqlite:///' + str(tmp_path / 'annotation.sqlite'))
    create_admin('tester', 'test-password-123')
    app = FastAPI()
    app.include_router(api_router)
    app.include_router(annotation.router)
    app.include_router(model_training.router)
    app.include_router(hardware_workbench.router)
    with TestClient(app) as test:
        token = test.post('/api/auth/login', json={'username': 'tester', 'password': 'test-password-123'}).json()['token']
        test.headers['Authorization'] = 'Bearer ' + token
        yield test


def make_batch(client, code='ANN'):
    response = client.post('/api/batches', json={'code': code, 'name': '标注测试批次', 'room': '测试菌房', 'source': 'simulated'})
    assert response.status_code == 200, response.text
    return response.json()['id']


def ready_dataset(client):
    batch_id = make_batch(client)
    dataset = client.post('/api/annotation/datasets', json={'batch_id': batch_id, 'name': '三类别演示集'}).json()
    images = client.post(f'/api/annotation/datasets/{dataset["id"]}/demo-images', json={'count': 3}).json()['items']
    for image in images:
        response = client.put(f'/api/annotation/annotation-images/{image["id"]}', json={
            'boxes': image['boxes'], 'split': image['split'], 'review_status': 'reviewed',
            'note': '演示框已复核', 'expected_revision': image['revision']
        })
        assert response.status_code == 200, response.text
    return dataset, images


def test_annotation_validate_export_and_download(client):
    dataset, images = ready_dataset(client)
    detail = client.get(f'/api/annotation/datasets/{dataset["id"]}').json()
    assert detail['stats']['total_images'] == 3
    assert detail['stats']['reviewed_images'] == 3
    assert set(detail['stats']['splits']) == {'train', 'val', 'test'}
    validation = client.post(f'/api/annotation/datasets/{dataset["id"]}/validate').json()
    assert validation['valid'], validation
    exported = client.post(f'/api/annotation/datasets/{dataset["id"]}/export').json()
    assert exported['version'] == 1
    assert exported['stats']['splits']['train']['classes']['green_mold'] == 1
    yaml = (ROOT / exported['data_yaml']).read_text('utf-8')
    assert 'path:' not in yaml and str(ROOT) not in yaml
    download = client.get(f'/api/annotation/datasets/{dataset["id"]}/exports/1/download')
    assert download.status_code == 200
    with zipfile.ZipFile(io.BytesIO(download.content)) as bundle:
        names = set(bundle.namelist())
        assert 'classes.txt' in names and 'data.yaml' in names and 'manifest.json' in names
        assert 'train/labels/000001.txt' in names or any(name.startswith('train/labels/') for name in names)


def test_five_classes_and_multi_type_boxes(client):
    classes = client.get('/api/annotation/classes').json()['classes']
    assert [item['id'] for item in classes] == [0, 1, 2, 3, 4]
    assert [item['code'] for item in classes] == ['green_mold', 'cap_rot', 'enoki', 'black_spot', 'pest']
    dataset = client.post('/api/annotation/datasets', json={'batch_id': make_batch(client), 'name': '多类别标注'}).json()
    image = client.post(f'/api/annotation/datasets/{dataset["id"]}/demo-images', json={'count': 3}).json()['items'][0]
    boxes = image['boxes'] + [
        {'class_id': 3, 'x': 0.2, 'y': 0.2, 'width': 0.1, 'height': 0.1},
        {'class_id': 4, 'x': 0.8, 'y': 0.2, 'width': 0.1, 'height': 0.1},
    ]
    saved = client.put(f'/api/annotation/annotation-images/{image["id"]}', json={
        'boxes': boxes, 'split': 'train', 'review_status': 'reviewed', 'expected_revision': image['revision']
    })
    assert saved.status_code == 200, saved.text
    assert [box['class_id'] for box in saved.json()['boxes']] == [2, 0, 3, 4]


def test_empty_reviewed_label_and_out_of_bounds_rejected(client):
    dataset = client.post('/api/annotation/datasets', json={'batch_id': make_batch(client), 'name': '校验'}).json()
    image = client.post(f'/api/annotation/datasets/{dataset["id"]}/demo-images', json={'count': 3}).json()['items'][0]
    assert client.put(f'/api/annotation/annotation-images/{image["id"]}', json={'boxes': [], 'review_status': 'reviewed', 'expected_revision': 1}).status_code == 422
    invalid = {'class_id': 0, 'x': 0.95, 'y': 0.5, 'width': 0.2, 'height': 0.2}
    assert client.put(f'/api/annotation/annotation-images/{image["id"]}', json={'boxes': [invalid], 'review_status': 'draft', 'expected_revision': 1}).status_code == 422


def test_stale_annotation_revision_is_rejected(client):
    dataset = client.post('/api/annotation/datasets', json={'batch_id': make_batch(client), 'name': '版本冲突'}).json()
    image = client.post(f'/api/annotation/datasets/{dataset["id"]}/demo-images', json={'count': 3}).json()['items'][0]
    payload = {'boxes': image['boxes'], 'review_status': 'reviewed', 'expected_revision': 1}
    assert client.put(f'/api/annotation/annotation-images/{image["id"]}', json=payload).status_code == 200
    assert client.put(f'/api/annotation/annotation-images/{image["id"]}', json=payload).status_code == 409
    assert client.put(f'/api/annotation/annotation-images/{image["id"]}', json=payload | {'expected_revision': 2}).status_code == 200


def test_upload_image_and_viewer_read_only(client, tmp_path):
    batch_id = make_batch(client)
    dataset = client.post('/api/annotation/datasets', json={'batch_id': batch_id, 'name': '上传'}).json()
    image = Image.new('RGB', (100, 80), 'white')
    buffer = io.BytesIO()
    image.save(buffer, format='PNG')
    uploaded = client.post(f'/api/annotation/datasets/{dataset["id"]}/images',
                           files=[('files', ('sample.png', buffer.getvalue(), 'image/png'))])
    assert uploaded.status_code == 200, uploaded.text
    image_id = uploaded.json()['items'][0]['id']
    assert client.get(f'/api/annotation/annotation-images/{image_id}/file').status_code == 200
    with transaction() as db:
        db.add(User(username='viewer', password=password_hash('viewer-password'), role='viewer'))
    token = client.post('/api/auth/login', json={'username': 'viewer', 'password': 'viewer-password'}).json()['token']
    assert client.put(f'/api/annotation/annotation-images/{image_id}', json={'boxes': [], 'expected_revision': 1},
                      headers={'Authorization': 'Bearer ' + token}).status_code == 403


def test_dry_run_training_does_not_create_model(client):
    dataset, _ = ready_dataset(client)
    assert client.post(f'/api/annotation/datasets/{dataset["id"]}/export').status_code == 200
    response = client.post('/api/training/jobs', json={'dataset_id': dataset['id'], 'mode': 'dry_run', 'epochs': 1})
    assert response.status_code == 200, response.text
    job_id = response.json()['id']
    deadline = time.time() + 10
    while time.time() < deadline:
        job = client.get(f'/api/training/jobs/{job_id}').json()
        if job['status'] not in ('pending', 'running'):
            break
        time.sleep(0.05)
    assert job['status'] == 'succeeded', job
    assert job['simulated'] is True and 'model_id' not in job
    with transaction() as db:
        assert not list(db.query(Record).filter(Record.kind == 'model').all())


def test_real_training_fails_when_runtime_missing(client, monkeypatch):
    dataset, _ = ready_dataset(client)
    assert client.post(f'/api/annotation/datasets/{dataset["id"]}/export').status_code == 200
    monkeypatch.setattr(model_training, 'environment', lambda: {'ultralytics_installed': False, 'base_model_exists': False})
    response = client.post('/api/training/jobs', json={'dataset_id': dataset['id'], 'mode': 'real'})
    assert response.status_code == 503


def test_shutdown_terminates_training_process_and_marks_interrupted(monkeypatch):
    class Process:
        def __init__(self):
            self.stopped = False
        def poll(self):
            return 0 if self.stopped else None
        def terminate(self):
            self.stopped = True
        def wait(self, timeout):
            return 0

    process = Process()
    monkeypatch.setattr(model_training, 'SHUTTING_DOWN', threading.Event())
    monkeypatch.setattr(model_training, 'PROCESSES', {})
    with transaction() as db:
        job = Record(kind='training_job', key='training_job:shutdown-test', at=time.time(),
                     data={'status': 'running', 'pid': 4321, 'dataset_id': 1})
        db.add(job)
        db.flush()
        job_id = job.id
    model_training.PROCESSES[job_id] = process
    assert model_training.terminate_active() == [job_id]
    assert process.stopped
    with transaction() as db:
        assert db.get(Record, job_id).data['status'] == 'interrupted'


def test_real_training_rejects_synthetic_dataset(client, monkeypatch):
    dataset, _ = ready_dataset(client)
    assert client.post(f'/api/annotation/datasets/{dataset["id"]}/export').status_code == 200
    validation = client.post(f'/api/annotation/datasets/{dataset["id"]}/validate').json()
    assert validation['stats']['synthetic_images'] == 3
    assert validation['stats']['real_images'] == 0
    monkeypatch.setattr(model_training, 'environment', lambda: {'ultralytics_installed': True, 'base_model_exists': True})
    response = client.post('/api/training/jobs', json={'dataset_id': dataset['id'], 'mode': 'real'})
    assert response.status_code == 422
    assert '合成演示图' in response.json()['detail']


def test_rs485_frame_validation_and_hardware_simulation(client):
    request = client.get('/api/hardware/rs485/request').json()
    raw = bytes.fromhex(request['frame_hex'])
    assert len(raw) == 8
    payload = bytes((0x03, 0x03, 10, 0x03, 0x52, 0x00, 0x96, 0x04, 0xD2, 0x00, 0x00, 0x01, 0x40))
    crc = hardware_workbench.crc16(payload)
    frame = payload + bytes((crc & 0xFF, crc >> 8))
    parsed = client.post('/api/hardware/rs485/parse', json={'frame': frame.hex(' ')}).json()
    assert parsed['valid'] and parsed['metrics'] == {'temperature': 15.0, 'humidity': 85.0, 'co2': 1234, 'lux': 320}
    broken = bytearray(frame)
    broken[-1] ^= 1
    assert client.post('/api/hardware/rs485/parse', json={'frame': bytes(broken).hex()}).json()['valid'] is False
    batch_id = make_batch(client, 'HW')
    simulation = client.post('/api/hardware/simulations', json={'batch_id': batch_id, 'scenario': 'high_co2'}).json()
    assert simulation['source'] == 'simulated' and simulation['physical_device'] is False
    workbench = client.get(f'/api/hardware/workbench?batch_id={batch_id}').json()
    assert workbench['mode'] == 'simulated'
    assert workbench['latest']['co2'] == 2500
    fault = client.post('/api/hardware/simulations', json={'batch_id': batch_id, 'scenario': 'ack_fault'}).json()
    assert fault['status'] == 'simulated_fault'
