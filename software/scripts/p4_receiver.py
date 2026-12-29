"""Run on the camera's LAN receiver: python p4_receiver.py"""
from datetime import datetime
import os
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Lock
from urllib.parse import urlsplit


class Receiver(BaseHTTPRequestHandler):
    lock = Lock()
    latest = (b'', '')
    frame_url = os.environ.get('P4_FRAME_URL')
    token = Path(os.environ.get('P4_TOKEN_FILE','/run/secrets/p4-token')).read_text().strip() if frame_url else None

    def reply(self, status, content_type, body=b''):
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if urlsplit(self.path).path != '/snapshot':
            return self.send_error(404)
        print(f'{datetime.now().strftime("%H:%M:%S")} 收到推送 来自 {self.client_address[0]} ({self.headers.get("Content-Length")} 字节)', flush=True)
        if self.headers.get_content_type() not in ('image/jpeg', 'application/octet-stream'):
            return self.send_error(415)
        try:
            size = int(self.headers.get('Content-Length', ''))
        except ValueError:
            return self.send_error(411)
        if not 0 < size <= 4 * 1024 * 1024:
            return self.send_error(413)
        self.connection.settimeout(15)
        data = self.rfile.read(size)
        if len(data) != size or not data.startswith(b'\xff\xd8\xff'):
            return self.send_error(400)
        if self.frame_url:
            upload = Request(self.frame_url, data=data, headers={
                'Content-Type': 'image/jpeg', 'X-Device-Id': 'ESP32-P4', 'X-Device-Token': self.token,
            })
            try:
                with urlopen(upload, timeout=15) as response:
                    response.read()
            except HTTPError as error:
                return self.send_error(error.code)
            except (URLError, TimeoutError, OSError):
                return self.send_error(502)
            return self.reply(200, 'text/plain', b'OK')
        with self.lock:
            Receiver.latest = (data, datetime.now().strftime('%Y-%m-%d %H:%M:%S'))
        self.reply(200, 'text/plain', b'OK')

    def do_GET(self):
        if self.frame_url:
            if urlsplit(self.path).path == '/snapshot':
                return self.send_error(405, 'POST JPEG to /snapshot')
            return self.send_error(404)
        path = urlsplit(self.path).path
        with self.lock:
            data, received = self.latest
        if path == '/latest.jpg':
            if not data:
                return self.send_error(404, 'Waiting for the first JPEG')
            return self.reply(200, 'image/jpeg', data)
        if path != '/':
            return self.send_error(404)
        content = (f'<p>最近接收时间 {received}</p><img src="/latest.jpg" alt="摄像头最新快照">'
                   if data else '<p>等待板子推送第一张图片…</p>')
        page = ('<!doctype html><html lang="zh-CN"><meta charset="utf-8">'
                '<meta name="viewport" content="width=device-width,initial-scale=1">'
                '<meta http-equiv="refresh" content="10"><title>摄像头画面</title>'
                '<style>body{font:16px system-ui;max-width:960px;margin:2em auto;padding:0 1em}'
                'img{max-width:100%;height:auto}</style><h1>摄像头画面</h1>' + content + '</html>')
        self.reply(200, 'text/html; charset=utf-8', page.encode())


if __name__ == '__main__':
    try:
        server = ThreadingHTTPServer(('0.0.0.0', 500), Receiver)
    except OSError as error:
        print(f'端口 500 无法监听（{error.strerror or error}）。', flush=True)
        print('平台自 2026-12-08 起已内置摄像头接收端：启动平台即自动接收，无需本脚本。', flush=True)
        print('如确需独立运行，请先停平台或在 runtime/config.json 调整 camera_receiver_port。', flush=True)
        raise SystemExit(1)
    with server:
        print('接收服务已启动。在本机打开 http://127.0.0.1:500/ 查看。按 Ctrl+C 停止。', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
