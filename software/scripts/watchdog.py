"""平台守护进程：每 30 秒检查 Web/数据库，掉线自动拉起。

只有两种情况进程结束：电脑关机，或运行 scripts/stop.cmd（写入 watchdog.paused，
守护此后不再自动拉起，直到下次 start.cmd / manage start 清除该标记并恢复守护）。
单实例由 runtime/watchdog.pid 保证。
"""
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'scripts'))

import manage

PAUSE_FILE = manage.RUNTIME / 'watchdog.paused'
PID_FILE = manage.RUNTIME / 'watchdog.pid'
LOG_FILE = manage.RUNTIME / 'logs' / 'watchdog.log'


def log(message):
    line = time.strftime('%Y-%m-%d %H:%M:%S ') + str(message)
    with open(LOG_FILE, 'a', encoding='utf-8') as stream:
        stream.write(line + '\n')


def another_instance():
    if not PID_FILE.exists():
        return False
    text = PID_FILE.read_text().strip()
    if not text.isdigit():
        return False
    import psutil
    try:
        process = psutil.Process(int(text))
    except psutil.Error:
        return False
    return 'python' in process.name().lower() and process.pid != os.getpid()


def main():
    if another_instance():
        return
    PID_FILE.write_text(str(os.getpid()))
    log('守护进程启动（每30秒巡检；stop.cmd 写入暂停标记后不再自动拉起，start.cmd 启动即恢复守护）')
    try:
        while True:
            time.sleep(30)
            try:
                if PAUSE_FILE.exists():
                    continue
                config = manage.settings()
                app_up = manage.port_open(config['web_port'])
                db_up = manage.port_open(config['mysql_port'])
                if app_up and db_up:
                    continue
                log(f'检测到服务缺失（app={app_up}, db={db_up}），自动拉起...')
                manage.start()
                log('自动拉起完成')
            except Exception as error:
                log('巡检异常: ' + type(error).__name__ + ' ' + str(error)[:200])
    finally:
        PID_FILE.unlink(missing_ok=True)


if __name__ == '__main__':
    main()
