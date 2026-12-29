"""把平台端口改回原值 8088：先确认 8088 已空出，再停应用、改配置、重新启动。

前置：奥创（Armoury Crate）不再占用 8088，否则提示先关闭它的自启。
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'scripts'))

import manage
from app.config import settings, save_settings

TARGET = 8088


def main():
    c = settings()
    host = '0.0.0.0' if c['web_host'] == '0.0.0.0' else '127.0.0.1'
    if not manage.bindable(TARGET, host):
        print(f'端口 {TARGET} 仍被占用，暂不改回。请先双击 scripts\\关闭奥创自启.cmd 并按提示允许管理员权限。')
        return 1
    if c['web_port'] == TARGET:
        print(f'配置已经是 {TARGET}，无需改动。')
    else:
        manage.stop_app()               # 先停旧端口上的应用，再改配置，避免停错端口
        save_settings({'web_port': TARGET})
        print(f'端口已从 {c["web_port"]} 改回 {TARGET}。')
    manage.start()
    return 0


if __name__ == '__main__':
    sys.exit(main())