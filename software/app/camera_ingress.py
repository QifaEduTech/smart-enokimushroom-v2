"""Platform-side LAN snapshot receiver for the ESP32-P4 camera.

The firmware posts bare JPEGs to ``http://<platform>:500/snapshot`` and cannot carry device
credentials, so this listener is the trusted edge of the camera LAN. It runs inside the app
lifecycle: once the platform is up, any camera that can reach it is ingested and usable again
without starting a separate process or syncing a token file.
"""
import logging
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit
from .config import settings

log = logging.getLogger(__name__)
MAX_BYTES = 4 * 1024 * 1024
_lock = threading.Lock()
_server = None
_latest = (b'', 0.0)
_state = {'enabled': True, 'host': '', 'port': 0, 'listening': False, 'error': '',
          'default_code': '', 'frames': 0, 'rejected': 0, 'last_at': None, 'last_ip': '',
          'last_code': '', 'last_bytes': 0, 'events': deque(maxlen=8)}


def _note(text):
    with _lock:
        _state['events'].append(f'{time.strftime("%H:%M:%S")} {text}')


def _reset():
    with _lock:
        _state.update(enabled=True, host='', port=0, listening=False, error='', default_code='',
                      frames=0, rejected=0, last_at=None, last_ip='', last_code='', last_bytes=0)
        _state['events'].clear()
    global _latest
    _latest = (b'', 0.0)


class Handler(BaseHTTPRequestHandler):
    server_version = 'EnokiCameraIngress/1'
    protocol_version = 'HTTP/1.1'

    def log_message(self, fmt, *args):
        pass  # one push per second would flood the app error log

    def reply(self, status, body=b'', content_type='text/plain; charset=utf-8'):
        payload = body if isinstance(body, bytes) else str(body).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(payload)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        if payload:
            self.wfile.write(payload)

    def reject(self, status, message):
        with _lock:
            _state['rejected'] += 1
        _note(f'拒收：{message}')
        self.reply(status, message)

    def _read_body(self):
        """Read the declared body before answering so HTTP/1.1 keep-alive stays in sync."""
        try:
            size = int(self.headers.get('Content-Length', ''))
        except ValueError:
            self.reject(411, '缺少 Content-Length')
            return None
        if not 0 < size <= MAX_BYTES:
            self.reject(413, f'图片需大于 0 且不超过 {MAX_BYTES // 1024 // 1024}MB')
            return None
        self.connection.settimeout(30)
        data = self.rfile.read(size)
        if len(data) != size:
            self.reject(400, '请求体不完整')
            return None
        return data

    def do_POST(self):
        if urlsplit(self.path).path != '/snapshot':
            self.close_connection = True  # 未读的请求体随连接关闭丢弃，避免串到下一个响应
            return self.reply(404, '摄像头请 POST JPEG 到 /snapshot')
        data = self._read_body()
        if data is None:
            return
        mime = (self.headers.get_content_type() or '').split(';', 1)[0].strip().lower()
        if mime not in ('image/jpeg', 'image/jpg', 'application/octet-stream'):
            return self.reject(415, f'仅接收 JPEG，收到 {mime or "未知类型"}')
        if not data.startswith(b'\xff\xd8'):
            return self.reject(422, '请求体不是 JPEG 图片')
        code = (self.headers.get('X-Device-Id') or '').strip() or _state['default_code']
        from . import ops_api  # deferred: ops_api owns this module at import time
        try:
            result = ops_api.ingest_camera_frame(code, data, register=True)
        except Exception as error:
            reason = getattr(error, 'detail', None) or error.__class__.__name__
            with _lock:
                _state['rejected'] += 1
            _note(f'{code or "未命名"} 入库失败：{reason}')
            log.warning('摄像头推送入库失败 (%s): %s', code, reason)
            return self.reply(502, f'入库失败：{reason}')
        with _lock:
            global _latest
            _latest = (data, time.time())
            _state.update(frames=_state['frames'] + 1, last_at=time.time(),
                          last_ip=self.client_address[0], last_code=result['camera'],
                          last_bytes=len(data), error='')
        if result.get('auto_registered'):
            _note(f'{result["camera"]} 未在台账，已自动建档并可预览')
        self.reply(200, 'OK')

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == '/latest.jpg':
            with _lock:
                data, _ = _latest
            if not data:
                return self.reply(404, '尚未收到摄像头图片')
            return self.reply(200, data, 'image/jpeg')
        if path != '/':
            return self.reply(404, '摄像头推送地址为 /snapshot')
        with _lock:
            rows = [f'监听端口：{_state["port"]}', f'已接收：{_state["frames"]} 帧 · 拒绝：{_state["rejected"]}',
                    f'最近推送：{time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(_state["last_at"])) if _state["last_at"] else "尚无"}'
                    f'（{_state["last_ip"]} / {_state["last_code"]}）']
            rows += [f'<span style="color:#b26a00">{item}</span>' for item in _state['events']]
        page = ('<!doctype html><html lang="zh-CN"><meta charset="utf-8">'
                '<meta name="viewport" content="width=device-width,initial-scale=1">'
                '<meta http-equiv="refresh" content="5"><title>摄像头接收端</title>'
                '<style>body{font:16px system-ui;max-width:960px;margin:2em auto;padding:0 1em;color:#253430}'
                'p{line-height:1.9}img{max-width:100%;height:auto;border-radius:8px}</style>'
                '<h1>摄像头接收端已内置于平台</h1><p>' + '<br>'.join(rows) + '</p>'
                + ('<img src="/latest.jpg" alt="摄像头最新快照">' if _latest[0] else '<p>等待板子推送图片…</p>')
                + '</html>')
        self.reply(200, page, 'text/html; charset=utf-8')


def start():
    """Bind the receiver. A taken port degrades to a visible error instead of killing the platform."""
    cfg = settings()
    _reset()
    with _lock:
        _state['enabled'] = bool(cfg.get('camera_receiver_enabled', True))
        _state['default_code'] = str(cfg.get('camera_ingress_code') or 'ESP32-P4')
    if not _state['enabled']:
        _note('接收端已由配置关闭（camera_receiver_enabled=false）')
        return status()
    host = str(cfg.get('camera_receiver_host') or '0.0.0.0')
    try:
        port = int(cfg.get('camera_receiver_port', 500))  # 0 = 让内核选端口，测试用
    except (TypeError, ValueError):
        port = 500
    try:
        server = ThreadingHTTPServer((host, port), Handler)
    except OSError as error:
        with _lock:
            _state.update(listening=False, host=host, port=port,
                          error=f'端口 {port} 无法监听（{error.strerror or error}）；'
                                '若仍在运行独立接收端 scripts/p4_receiver.py，请先关闭它，或在 runtime/config.json 改 camera_receiver_port')
        log.warning('摄像头接收端启动失败：%s', _state['error'])
        return status()
    global _server
    _server = server
    threading.Thread(target=server.serve_forever, name='camera-ingress', daemon=True).start()
    with _lock:
        _state.update(listening=True, host=host, port=server.server_address[1], error='')
    _note(f'接收端已监听 {host}:{_state["port"]}')
    log.info('摄像头局域网接收端已启动 %s:%s', host, _state['port'])
    return status()


def stop():
    global _server
    server, _server = _server, None
    if not server:
        return
    server.shutdown()
    server.server_close()
    with _lock:
        _state['listening'] = False
    _note('平台停止，接收端已关闭')


def status():
    """Machine-readable receiver state for the UI and doctor checks."""
    with _lock:
        data = {key: value for key, value in _state.items() if key != 'events'}
        data['recent'] = list(_state['events'])
        data['has_frame'] = bool(_latest[0])
    data['age_seconds'] = round(time.time()-_latest[1]) if _latest[1] else None
    return data
