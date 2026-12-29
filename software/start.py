import json, re, webbrowser
from urllib.request import urlopen


import subprocess, sys
from pathlib import Path
try:
    urlopen("http://127.0.0.1:8088/api/health", timeout=3)
except Exception:
    result = subprocess.run([sys.executable, str(Path(__file__).resolve().parent / "start-mobile.py"), "--no-browser"])
    if result.returncode != 0:
        raise SystemExit("平台未能就绪：请看上方 start-mobile.py 的提示")

base = "http://127.0.0.1:8088"
page = base + "/mobile/"
with urlopen(base + "/api/health", timeout=3) as r:
    state = json.load(r)
if (state.get("app"), state.get("database")) != ("mushroom-v2", "ready"):
    raise SystemExit("工作台或数据库未就绪")
with urlopen(page, timeout=3) as r:
    html = r.read().decode("utf-8")
asset = re.search(r'src="(/mobile/assets/[^"]+\.js)"', html)
if not asset: raise SystemExit("未找到移动端入口脚本")
with urlopen(base + asset[1], timeout=3) as r:
    print("移动端入口脚本 HTTP", r.status)
webbrowser.open_new_tab(page)