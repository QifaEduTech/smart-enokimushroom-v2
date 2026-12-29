"""The platform-side LAN camera receiver: auto-file pushed cameras, survive a bad port, never
let an unauthenticated self-filing path leak into the credentialed HTTP frame route.
"""
import io
import urllib.error
import urllib.request
import pytest
from PIL import Image
from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.db import initialize
from app.security import create_admin
from app.api import router
from app.ops_api import router as ops
from app import camera_ingress
from app import config as app_config

CONFIG = {'camera_receiver_enabled': True, 'camera_receiver_host': '127.0.0.1',
          'camera_receiver_port': 0, 'camera_ingress_code': 'ESP32-P4'}


def jpeg(width=64, height=48, color=(120, 180, 90)):
    buffer = io.BytesIO()
    Image.new('RGB', (width, height), color).save(buffer, format='JPEG')
    return buffer.getvalue()


class Lane:
    """Drives the receiver over a real socket; port 0 lets the kernel pick a free one."""

    def __init__(self, client, config):
        self.client = client
        self.config = config
        self.base = ''

    def start(self):
        info = camera_ingress.start()
        assert info['listening'], info['error']
        self.base = f"http://127.0.0.1:{info['port']}"
        return info

    def post(self, body, content_type='image/jpeg', code=None):
        headers = {'Content-Type': content_type}
        if code is not None:
            headers['X-Device-Id'] = code
        return self._call(urllib.request.Request(self.base + '/snapshot', data=body, headers=headers))

    def get(self, path):
        return self._call(urllib.request.Request(self.base + path))

    def _call(self, request):
        try:
            with urllib.request.urlopen(request, timeout=15) as response:
                return response.status, response.read()
        except urllib.error.HTTPError as error:
            return error.code, error.read()


@pytest.fixture
def lane(tmp_path):
    initialize('sqlite:///' + str(tmp_path / 'ingress.sqlite'))
    create_admin('tester', 'test-password-123')
    app = FastAPI()
    app.include_router(router)
    app.include_router(ops)
    config = dict(CONFIG)
    camera_ingress.settings = lambda: config
    try:
        with TestClient(app) as client:
            token = client.post('/api/auth/login', json={'username': 'tester', 'password': 'test-password-123'}).json()['token']
            client.headers['Authorization'] = 'Bearer ' + token
            yield Lane(client, config)
    finally:
        camera_ingress.stop()
        camera_ingress.settings = app_config.settings


def test_receiver_autofiles_pushed_camera_and_platform_serves_it(lane):
    info = lane.start()
    image = jpeg()
    assert lane.post(image) == (200, b'OK')

    rows = lane.client.get('/api/cameras').json()
    assert [row['device_id'] for row in rows] == ['ESP32-P4']
    camera = rows[0]
    assert camera['online'] is True and camera['registered_by'] == 'lan-ingress'
    assert camera['camera']['latest'] is not None and camera['camera']['interval_s'] == 1
    preview = lane.client.get('/api/cameras/ESP32-P4/preview')
    assert preview.status_code == 200 and Image.open(io.BytesIO(preview.content)).size == (64, 48)

    assert lane.get('/latest.jpg') == (200, image)
    state = lane.client.get('/api/cameras/receiver').json()
    assert state['frames'] == 1 and state['has_frame'] and state['age_seconds'] is not None
    assert state['push_url'].endswith(f":{info['port']}/snapshot")
    assert lane.client.get('/api/health').json()['camera_receiver']['listening'] is True


def test_receiver_registers_named_codes_and_rejects_bad_frames(lane):
    lane.start()
    assert lane.post(jpeg(80, 60, (10, 20, 30)), code='CAM-B') == (200, b'OK')
    assert lane.post(b'definitely not an image', code='CAM-C')[0] == 422
    assert lane.post(jpeg(), content_type='text/plain', code='CAM-D')[0] == 415
    assert lane.post(jpeg(), code='../../etc/passwd')[0] == 502
    assert lane.post(jpeg(), code='CAM-E')[0] == 200

    assert [row['device_id'] for row in lane.client.get('/api/cameras').json()] == ['CAM-E', 'CAM-B']
    state = lane.client.get('/api/cameras/receiver').json()
    assert state['frames'] == 2 and state['rejected'] == 3
    assert any('自动建档' in item for item in state['recent'])


def test_http_frame_route_still_needs_a_registered_camera(lane):
    lane.start()
    response = lane.client.post('/api/cameras/UNKNOWN-9/frame',
                                files={'file': ('f.jpg', jpeg(), 'image/jpeg')},
                                headers={'X-Device-Id': 'UNKNOWN-9', 'X-Device-Token': 'whatever'})
    assert response.status_code == 404
    assert [row['device_id'] for row in lane.client.get('/api/cameras').json()] == []


def test_archived_camera_pushes_are_recorded_not_stored(lane):
    lane.start()
    camera = lane.client.post('/api/cameras', json={'code': 'CAM-ARCH', 'name': '待归档'}).json()
    assert lane.post(jpeg(), code=camera['device_id'])[0] == 200
    assert lane.client.patch('/api/cameras/CAM-ARCH', json={'archived': True}).status_code == 200

    assert lane.post(jpeg(), code='CAM-ARCH')[0] == 502
    state = lane.client.get('/api/cameras/receiver').json()
    assert state['frames'] == 1 and state['rejected'] == 1
    assert '已归档' in state['recent'][-1]


def test_receiver_reports_port_conflict_without_breaking_the_app(lane):
    lane.config['camera_receiver_port'] = 500

    def occupied(*args, **kwargs):
        raise OSError(10048, 'only one usage of each socket address')

    original = camera_ingress.ThreadingHTTPServer
    camera_ingress.ThreadingHTTPServer = occupied
    try:
        info = camera_ingress.start()
    finally:
        camera_ingress.ThreadingHTTPServer = original
    assert info['listening'] is False and info['frames'] == 0
    assert '端口 500 无法监听' in info['error']
    assert lane.client.get('/api/health').status_code == 200
    assert lane.client.get('/api/cameras/receiver').json()['push_url'] == ''


def test_receiver_can_be_switched_off(lane):
    lane.config['camera_receiver_enabled'] = False
    info = camera_ingress.start()
    assert info['listening'] is False and 'camera_receiver_enabled=false' in info['recent'][-1]
