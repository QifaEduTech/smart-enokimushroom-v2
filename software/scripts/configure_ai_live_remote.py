"""赛前一次性配置 AI 岗服务器连接。"""
import getpass
import json
from pathlib import Path
from urllib.parse import urlparse

root = Path(__file__).resolve().parents[1]
url = input('服务器地址（例如 http://192.168.1.100:8088）：').strip().rstrip('/')
parsed = urlparse(url)
if parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment or parsed.path:
    raise SystemExit('地址格式错误，请输入服务器根地址。')
username = input('服务器比赛账号：').strip()
password = getpass.getpass('服务器比赛账号密码：')
if not username or not password:
    raise SystemExit('账号和密码不能为空。')
path = root / 'runtime' / 'ai-live-remote.json'
path.parent.mkdir(parents=True, exist_ok=True)
path.write_text(json.dumps({'server_url': url, 'username': username, 'password': password}, ensure_ascii=False, indent=2), encoding='utf-8')
print('配置已保存；展示时不再输入账号密码。请保护好此电脑的配置文件。')
