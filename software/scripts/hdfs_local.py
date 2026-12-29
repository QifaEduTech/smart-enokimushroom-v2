"""Manage the project's native Windows HDFS for local batch analysis."""
import argparse
from contextlib import contextmanager
import json
import msvcrt
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
from xml.etree import ElementTree as ET

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.config import save_settings, settings

HADOOP = ROOT / 'env' / 'hadoop'
STATE = ROOT / 'runtime' / 'hdfs'
CONF = STATE / 'conf'
ORIGIN = 'http://127.0.0.1:9870'
USER = 'enoki'
DAEMONS = {
    'namenode': 'org.apache.hadoop.hdfs.server.namenode.NameNode',
    'datanode': 'org.apache.hadoop.hdfs.server.datanode.DataNode',
}


@contextmanager
def operation_lock():
    STATE.mkdir(parents=True, exist_ok=True)
    with (STATE / 'management.lock').open('a+b') as lock:
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        try:
            yield
        finally:
            msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)


def write_config(filename, properties):
    root = ET.Element('configuration')
    for name, value in properties.items():
        prop = ET.SubElement(root, 'property')
        ET.SubElement(prop, 'name').text = name
        ET.SubElement(prop, 'value').text = value
    ET.ElementTree(root).write(CONF / filename, encoding='utf-8', xml_declaration=True)


def java_command():
    java_home = os.environ.get('HDFS_JAVA_HOME') or os.environ.get('JAVA_HOME')
    if not java_home or not (Path(java_home) / 'bin/java.exe').is_file():
        raise RuntimeError('请设置 JAVA_HOME 或 HDFS_JAVA_HOME，并指向已安装的 64 位 Java')
    if not all((HADOOP / 'bin' / name).is_file() for name in ('hadoop.dll', 'winutils.exe')):
        raise RuntimeError('env/hadoop 缺少 Hadoop 发行包或匹配版本的 Windows 原生组件')
    share = HADOOP / 'share' / 'hadoop'
    classpath = [CONF, HADOOP / 'etc' / 'hadoop', share / 'hdfs']
    for component in ('common', 'hdfs'):
        classpath.extend([share / component / '*', share / component / 'lib' / '*'])
    env = os.environ | {'HADOOP_HOME': str(HADOOP), 'HADOOP_USER_NAME': USER,
                        'PATH': str(HADOOP / 'bin') + os.pathsep + os.environ.get('PATH', '')}
    base = [str(Path(java_home) / 'bin/java.exe'), '-Xmx512m',
            '-Dcom.sun.xml.bind.v2.bytecode.ClassTailor.noOptimize=true',
            f'-Dhadoop.home.dir={HADOOP}', f'-Djava.library.path={HADOOP / "bin"}',
            f'-Denoki.hdfs.root={ROOT}', '-cp', os.pathsep.join(map(str, classpath))]
    return base, env


def running_daemons():
    # Match both the daemon class and this project's JVM marker before stopping any process.
    command = ("Get-CimInstance Win32_Process -Filter \"Name='java.exe'\" | "
               'Select-Object ProcessId,CommandLine | ConvertTo-Json -Compress')
    encoded = subprocess.check_output(['powershell.exe', '-NoProfile', '-Command', command], timeout=20)
    data = json.loads(encoded or b'null') or []
    if isinstance(data, dict):
        data = [data]
    marker = f'-Denoki.hdfs.root={ROOT}'
    return {name: proc['ProcessId'] for name, main in DAEMONS.items() for proc in data
            if marker in (proc['CommandLine'] or '') and main in (proc['CommandLine'] or '')}


def wait_ready():
    deadline = time.monotonic() + 60
    with httpx.Client(timeout=2, trust_env=False) as client:
        while time.monotonic() < deadline:
            try:
                with socket.create_connection(('127.0.0.1', 9864), timeout=1):
                    pass
                response = client.get(f'{ORIGIN}/jmx', params={'qry': 'Hadoop:service=NameNode,name=NameNodeInfo'})
                response.raise_for_status()
                beans = response.json()['beans']
                if beans and json.loads(beans[0]['LiveNodes']) and not beans[0]['Safemode']:
                    response = client.put(f'{ORIGIN}/webhdfs/v1/enoki/analysis',
                                          params={'op': 'MKDIRS', 'user.name': USER, 'permission': '755'})
                    response.raise_for_status()
                    if response.json()['boolean']:
                        return
            except (OSError, httpx.HTTPError, KeyError, ValueError):
                pass
            time.sleep(1)
    raise RuntimeError('NameNode 或 DataNode 未就绪，请查看 runtime/hdfs 下的日志')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', nargs='?', default='start', choices=('start', 'status', 'stop'))
    action = parser.parse_args().action
    with operation_lock():
        daemons = running_daemons()
        if action == 'stop':
            for name in reversed(DAEMONS):
                if name in daemons:
                    subprocess.run(['taskkill.exe', '/PID', str(daemons[name]), '/F'], check=True, timeout=20)
            print('本机 HDFS 已停止。')
            return
        if action == 'start':
            configured = settings()['analysis_hdfs_url'].strip().rstrip('/')
            if configured not in ('', ORIGIN):
                raise RuntimeError('平台已配置其他 HDFS 地址，当前启动脚本只管理本机 HDFS')
            base, env = java_command()
            CONF.mkdir(exist_ok=True)
            name_dir, data_dir = STATE / 'name', STATE / 'data'
            write_config('core-site.xml', {'fs.defaultFS': 'hdfs://127.0.0.1:19000'})
            write_config('hdfs-site.xml', {
                'dfs.replication': '1',
                'dfs.webhdfs.enabled': 'true',
                'dfs.namenode.name.dir': name_dir.as_uri(),
                'dfs.datanode.data.dir': data_dir.as_uri(),
                'dfs.namenode.http-address': '127.0.0.1:9870',
                'dfs.datanode.http.address': '127.0.0.1:9864',
                'dfs.datanode.address': '127.0.0.1:9866',
                'dfs.datanode.ipc.address': '127.0.0.1:9867',
                'dfs.datanode.hostname': '127.0.0.1',
            })
            if not (name_dir / 'current' / 'VERSION').exists():
                if daemons or any(p.is_dir() and any(p.iterdir()) for p in (name_dir, data_dir)):
                    raise RuntimeError('已存在 HDFS 数据，找不到有效的 NameNode VERSION 文件')
                with (STATE / 'format.log').open('wb') as log:
                    subprocess.run([*base, DAEMONS['namenode'], '-format', '-nonInteractive'],
                                   env=env, stdout=log, stderr=subprocess.STDOUT, timeout=60, check=True)
            for name, main_class in DAEMONS.items():
                if name not in daemons:
                    with (STATE / f'{name}.log').open('ab') as log:
                        subprocess.Popen([*base, main_class], cwd=ROOT, env=env, stdin=subprocess.DEVNULL,
                                         stdout=log, stderr=subprocess.STDOUT,
                                         creationflags=subprocess.CREATE_NO_WINDOW)
        elif set(daemons) != set(DAEMONS):
            raise RuntimeError('本机 NameNode / DataNode 未全部启动')
        wait_ready()
        if action == 'start':
            save_settings({'analysis_hdfs_url': ORIGIN, 'analysis_hdfs_user': USER})
        print(f'本机 HDFS 已就绪 {ORIGIN}，平台可准备 HDFS 快照。')


if __name__ == '__main__':
    try:
        main()
    except (OSError, subprocess.SubprocessError, RuntimeError) as error:
        print(f'HDFS 操作失败：{error}', file=sys.stderr)
        raise SystemExit(1) from None
