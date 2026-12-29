# 移动端（uni-app H5）一键启动：平台未运行时先拉起平台，再校验移动端入口并打开浏览器。
# H5 由平台进程同端口托管（app/__main__.py 挂载 mobile/dist/build/h5），没有独立服务，先有平台才有移动端。
import json, re, socket, subprocess, sys, time, webbrowser
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import build_opener, ProxyHandler

ROOT = Path(__file__).resolve().parent
config = {}
cfg = ROOT / 'runtime' / 'config.json'
if cfg.is_file():
    config = json.loads(cfg.read_text('utf-8'))
port = config.get('web_port', 8088)
base = f'http://127.0.0.1:{port}'
page = base + '/mobile/'
# 本机自检不走系统代理，与 manage.py 的 trust_env=False 同口径。
open_url = build_opener(ProxyHandler({})).open


def health():
    with open_url(base + '/api/health', timeout=3) as r:
        return json.load(r)


try:
    state = health()
except HTTPError as e:
    raise SystemExit(f'平台在运行但接口异常（HTTP {e.code}）：查看 runtime\\logs\\app.err.log，或先执行 scripts\\stop.cmd 再重新启动')
except OSError:
    print('平台未运行，正在启动（MySQL + 应用，首启约需几十秒）...')
    py = ROOT / '.venv' / 'Scripts' / 'python.exe'
    if not py.is_file():
        raise SystemExit('未找到 .venv，请先双击 scripts\\setup.cmd 完成部署')
    result = subprocess.run([str(py), str(ROOT / 'scripts' / 'manage.py'), 'start'])
    if result.returncode != 0:
        raise SystemExit('平台启动失败，请查看上方提示与 runtime\\logs 日志')
    state = None
    for _ in range(3):
        try:
            state = health()
            break
        except OSError:
            time.sleep(1)
    if state is None:
        raise SystemExit('平台已启动但健康检查未通过，请查看 runtime\\logs\\app.err.log')

if (state.get('app'), state.get('database')) != ('mushroom-v2', 'ready'):
    raise SystemExit('工作台或数据库未就绪')

try:
    with open_url(page, timeout=3) as r:
        html = r.read().decode('utf-8')
except HTTPError:
    raise SystemExit('移动端页面未部署：请先运行 scripts\\build-frontend.cmd 构建 H5，再重启平台（scripts\\stop.cmd → 启动移动端）')
asset = re.search(r'src="(/mobile/assets/[^"]+\.js)"', html)
if not asset:
    raise SystemExit('未找到移动端入口脚本：请先运行 scripts\\build-frontend.cmd 构建 H5，再重启平台（scripts\\stop.cmd → 启动移动端）')
with open_url(base + asset[1], timeout=3) as r:
    print('移动端入口脚本 HTTP', r.status)

print('移动端就绪：', page)
if config.get('web_host') == '0.0.0.0':
    # 平台对外监听时，提示手机同网访问地址；虚拟网卡地址列出来只会造成困惑，过滤掉。
    try:
        import psutil
        virtual = ('vmware', 'vethernet', 'wsl', 'virtualbox', 'hyper-v', 'loopback', 'tap')
        for name, addrs in psutil.net_if_addrs().items():
            for a in addrs:
                if (a.family == socket.AF_INET and not a.address.startswith(('127.', '169.254.'))
                        and not any(tag in name.lower() for tag in virtual)):
                    print('手机同网访问：', f'http://{a.address}:{port}/mobile/')
    except Exception:
        pass
if '--no-browser' in sys.argv:
    print('按 --no-browser 跳过打开浏览器，由调用方打开')
else:
    webbrowser.open_new_tab(page)
