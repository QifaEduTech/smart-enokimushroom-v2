"""Project-local lifecycle, schema migration and non-destructive restore.
No foreign MySQL instance is accepted and no existing database is overwritten.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import subprocess
import sys
import time
from urllib.request import getproxies

if hasattr(sys.stdout,'reconfigure'):sys.stdout.reconfigure(encoding='utf-8')
if hasattr(sys.stderr,'reconfigure'):sys.stderr.reconfigure(encoding='utf-8')
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from app.config import RUNTIME,settings,save_settings,directories


def exe(name):return ROOT/'env/mysql/bin'/f'{name}.exe'
def name_checked(value):
    if not isinstance(value,str) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,63}',value):
        raise RuntimeError('数据库/账号名称只能使用字母开头的字母、数字或下划线，最长64位')
    return value

def port_open(port):
    try:
        with socket.create_connection(('127.0.0.1',port),1):return True
    except OSError:return False


def connection(database=None,root=True,password=None):
    import pymysql
    c=settings()
    return pymysql.connect(host='127.0.0.1',port=c['mysql_port'],user='root' if root else c['db_user'],
        password=password if password is not None else c['mysql_root_password' if root else 'db_password'],
        database=database,charset='utf8mb4',autocommit=True,connect_timeout=5)


def sql(statement,root=False,password=None):
    with connection(root=root,password=password) as con, con.cursor() as cursor:
        cursor.execute(statement)
        return '\n'.join('\t'.join(str(v) for v in row) for row in cursor.fetchall()) if cursor.description else ''


def assert_mysql(password=None):
    actual=Path(sql('SELECT @@datadir',root=True,password=password)).resolve()
    if actual!=(RUNTIME/'mysql-data').resolve():
        raise RuntimeError('MySQL端口属于其他数据目录，拒绝操作')


def app_state():
    import httpx
    c=settings()
    response=httpx.get(f'http://127.0.0.1:{c["web_port"]}/api/health',timeout=3,trust_env=False)
    response.raise_for_status()
    h=response.json()
    if h.get('app')!='mushroom-v2' or h.get('instance')!=str(ROOT):
        raise RuntimeError('Web端口属于其他应用，拒绝操作')
    return h


def process_identity(pid):
    """Read Windows executable and creation time; never stop an unverified PID."""
    if os.name != 'nt':
        raise RuntimeError('本地进程归属检查目前只验收Windows')
    import ctypes
    from ctypes import wintypes
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.OpenProcess.argtypes=[wintypes.DWORD,wintypes.BOOL,wintypes.DWORD];kernel.OpenProcess.restype=wintypes.HANDLE
    kernel.CloseHandle.argtypes=[wintypes.HANDLE]
    kernel.QueryFullProcessImageNameW.argtypes=[wintypes.HANDLE,wintypes.DWORD,wintypes.LPWSTR,ctypes.POINTER(wintypes.DWORD)]
    kernel.GetExitCodeProcess.argtypes=[wintypes.HANDLE,ctypes.POINTER(wintypes.DWORD)]
    kernel.GetProcessTimes.argtypes=[wintypes.HANDLE,*([ctypes.POINTER(wintypes.FILETIME)]*4)]
    handle=kernel.OpenProcess(0x1000,False,int(pid))
    if not handle:
        if ctypes.get_last_error() in (87,1168):return None
        raise RuntimeError('无法核验应用进程归属，请人工检查后再备份')
    try:
        code=wintypes.DWORD()
        if not kernel.GetExitCodeProcess(handle,ctypes.byref(code)):raise RuntimeError('进程状态读取失败')
        if code.value!=259:return None
        path=ctypes.create_unicode_buffer(32768);size=wintypes.DWORD(len(path))
        if not kernel.QueryFullProcessImageNameW(handle,0,path,ctypes.byref(size)):raise RuntimeError('进程路径读取失败')
        values=[wintypes.FILETIME() for _ in range(4)]
        if not kernel.GetProcessTimes(handle,*[ctypes.byref(v) for v in values]):raise RuntimeError('进程创建时间读取失败')
        created=(values[0].dwHighDateTime<<32)|values[0].dwLowDateTime
        return {'pid':int(pid),'executable':str(Path(path.value).resolve()),'created_filetime':created}
    finally:kernel.CloseHandle(handle)


def own_app_running():
    metadata=RUNTIME/'app-process.json'
    if metadata.exists():
        saved=json.loads(metadata.read_text('utf-8'));actual=process_identity(saved['pid'])
        return bool(actual and actual==saved)
    old=RUNTIME/'app.pid'
    if old.exists() and process_identity(int(old.read_text().strip())):
        raise RuntimeError('旧PID文件缺少创建时间凭据，不能证明进程已停止；请先检查旧进程')
    return False


def require_app_stopped():
    if port_open(settings()['web_port']) or own_app_running():
        raise RuntimeError('请先执行 stop-app并等待后台任务和进程退出，保留MySQL运行；不在写入期间迁移或备份')


def start_mysql(new=False):
    directories();c=settings()
    if port_open(c['mysql_port']):
        assert_mysql(password='' if new else None);return
    if not exe('mysqld').is_file() or not (RUNTIME/'mysql-data/mysql').exists():
        raise RuntimeError('项目MySQL程序或初始化数据缺失，请先setup')
    with open(RUNTIME/'logs/mysql.out.log','ab') as out,open(RUNTIME/'logs/mysql.err.log','ab') as err:
        proc=subprocess.Popen([str(exe('mysqld')),'--no-defaults',f'--basedir={ROOT/"env/mysql"}',f'--datadir={RUNTIME/"mysql-data"}',
            f'--port={c["mysql_port"]}','--bind-address=127.0.0.1','--mysqlx=0','--character-set-server=utf8mb4','--console'],
            stdout=out,stderr=err,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    (RUNTIME/'mysql.pid').write_text(str(proc.pid))
    last_error=None
    for _ in range(90):
        if proc.poll() is not None:raise RuntimeError('MySQL进程退出，查看runtime/logs/mysql.err.log')
        if port_open(c['mysql_port']):
            try:assert_mysql(password='' if new else None);return
            except Exception as error:last_error=type(error).__name__
        time.sleep(.5)
    raise RuntimeError(f'MySQL未通过归属与连接检查：{last_error}')


def migrate(database=None):
    require_app_stopped();assert_mysql();c=settings();database=name_checked(database or c['database'])
    from sqlalchemy import create_engine,inspect
    from sqlalchemy.engine import URL
    from sqlalchemy import text as sa_text
    from alembic import command
    from alembic.config import Config
    engine=create_engine(URL.create('mysql+pymysql',username='root',password=c['mysql_root_password'],host='127.0.0.1',port=c['mysql_port'],database=database))
    configuration=Config(str(ROOT/'alembic.ini'))
    with engine.connect() as con:
        configuration.attributes['connection']=con
        inspector=inspect(con);tables=set(inspector.get_table_names())
        expected={'app_user','login_session','batch','record'}
        adopted=False
        if 'alembic_version' not in tables and tables:
            if tables!=expected:raise RuntimeError('已有表结构不属于本项目初版，拒绝自动标记迁移')
            from app.db import Base
            for table in Base.metadata.sorted_tables:
                actual={col['name'] for col in inspector.get_columns(table.name)}
                if actual!={col.name for col in table.columns}:raise RuntimeError(f'{table.name}列不匹配，须人工核查')
            command.stamp(configuration,'0001_initial');adopted=True
        command.upgrade(configuration,'head')
        con.commit()
    with engine.connect() as con:
        head=con.execute(sa_text('SELECT version_num FROM alembic_version')).scalar_one()
    engine.dispose()
    report={'database':database,'revision':head,'adopted_existing_initial_schema':adopted,'verified_at':time.time()}
    (RUNTIME/'migration-report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    return report


def restrict_application(database=None):
    c=settings();database=name_checked(database or c['database']);user=name_checked(c['db_user'])
    if user.lower()=='root':raise RuntimeError('日常应用账户不能使用root')
    with connection(root=True) as con,con.cursor() as cur:
        grantee=f"'{user}'@'localhost'"
        cur.execute("SELECT PRIVILEGE_TYPE FROM information_schema.USER_PRIVILEGES WHERE GRANTEE=%s AND PRIVILEGE_TYPE<>'USAGE'",(grantee,))
        if cur.fetchall():raise RuntimeError('配置的应用账号具有全局权限，请使用项目独立账号')
        cur.execute("CREATE USER IF NOT EXISTS %s@'localhost' IDENTIFIED BY %s",(user,c['db_password']))
        cur.execute('SELECT COUNT(*) FROM information_schema.SCHEMA_PRIVILEGES WHERE GRANTEE=%s AND TABLE_SCHEMA=%s',(grantee,database))
        if cur.fetchone()[0]:cur.execute(f"REVOKE ALL PRIVILEGES ON `{database}`.* FROM %s@'localhost'",(user,))
        cur.execute(f"GRANT SELECT,INSERT,UPDATE,DELETE ON `{database}`.* TO %s@'localhost'",(user,))


def prepare(source=None, no_demo=False):
    directories();require_app_stopped()
    if not exe('mysqld').exists():
        if not source:raise RuntimeError('请提供MySQL 8.4 ZIP解压目录：setup --mysql-source PATH')
        source=Path(source).resolve()
        if not (source/'bin/mysqld.exe').is_file():raise RuntimeError('源目录不包含MySQL程序')
        for part in ('bin','lib','share'):shutil.copytree(source/part,ROOT/'env/mysql'/part,dirs_exist_ok=False)
        for part in ('LICENSE','README'):
            if (source/part).exists():shutil.copy2(source/part,ROOT/'env/mysql'/part)
    c=settings();database=name_checked(c['database']);name_checked(c['db_user'])
    data=RUNTIME/'mysql-data';initialized=(data/'mysql').exists()
    demo_pending=RUNTIME/'demo-seed.pending'
    if not c['db_password']:
        if initialized:raise RuntimeError('已有数据目录但凭据配置缺失，拒绝重新生成密码')
        save_settings({'db_password':secrets.token_urlsafe(24),'mysql_root_password':secrets.token_urlsafe(24),
            'storage_secret':secrets.token_urlsafe(32),'device_token':secrets.token_urlsafe(32)})
    if not initialized:
        if data.exists() and any(data.iterdir()):raise RuntimeError('数据目录非空且初始化不完整，拒绝覆盖')
        if port_open(settings()['mysql_port']):raise RuntimeError('MySQL端口已占用，先调整端口后初始化')
        # Preserve the intent across interrupted fresh installations. Existing
        # databases without this marker are never seeded automatically.
        if not no_demo:
            demo_pending.write_text('fresh-install-demo-v1',encoding='utf-8')
        data.mkdir(exist_ok=True)
        subprocess.run([str(exe('mysqld')),'--no-defaults','--initialize-insecure',f'--basedir={ROOT/"env/mysql"}',f'--datadir={data}'],check=True)
    start_mysql(new=not initialized);c=settings()
    if not initialized:
        with connection(root=True,password='') as con,con.cursor() as cur:
            cur.execute("ALTER USER 'root'@'localhost' IDENTIFIED BY %s",(c['mysql_root_password'],))
    assert_mysql()
    with connection(root=True) as con,con.cursor() as cur:cur.execute(f'CREATE DATABASE IF NOT EXISTS `{database}` CHARACTER SET utf8mb4')
    migrate();restrict_application()
    from app.db import initialize
    from app.security import create_admin
    initialize();password=secrets.token_urlsafe(18)
    if create_admin('admin',password):
        (RUNTIME/'login.local.txt').write_text(f'Web: http://localhost:{c["web_port"]}\nUsername: admin\nPassword: {password}\n',encoding='utf-8')
    if demo_pending.is_file():
        if no_demo:
            demo_pending.unlink()
        else:
            if demo_pending.read_text(encoding='utf-8') != 'fresh-install-demo-v1':
                raise RuntimeError('演示初始化标记无效；已保留数据')
            from app.demo_seed import seed_demo
            print('演示数据：'+seed_demo()['status'])
            demo_pending.unlink()
    print('独立实例与Alembic迁移已准备；应用账户仅CRUD。登录信息在runtime/login.local.txt，请勿提交。')


def lan_hint(web_port):
    """显示局域网访问地址；仅当 web_host 对外监听时提示，换路由器后 IP 自动跟随。

    VMware/WSL/vEthernet 等虚拟网卡只有本机和虚拟机使用，列出来只会造成困惑，过滤掉。
    """
    if settings().get('web_host')!='0.0.0.0':return ''
    import psutil
    virtual=('vmware','vethernet','wsl','virtualbox','hyper-v','loopback','tap')
    parts=[f'{name.strip()}: http://{a.address}:{web_port}'
           for name,addrs in psutil.net_if_addrs().items()
           for a in addrs if a.family==socket.AF_INET
           and not a.address.startswith(('127.','169.254.'))
           and not any(tag in name.lower() for tag in virtual)]
    return '；局域网访问 '+(' / '.join(parts)) if parts else ''


def start():
    directories();(RUNTIME/'watchdog.paused').unlink(missing_ok=True);start_mysql();c=settings()
    if port_open(c['web_port']):
        h=app_state()
        if h.get('database')!='ready':raise RuntimeError('已有应用数据库未就绪')
        print(f'应用已运行且数据库就绪 http://localhost:{c["web_port"]}{lan_hint(c["web_port"])}');return h
    env = dict(os.environ, PYTHONUTF8='1', PYTHONIOENCODING='utf-8')
    # HTTPX already brackets IPv6 literals when reading NO_PROXY.
    no_proxy = getproxies().get('no', '')
    if any(host.strip() == '[::1]' for host in no_proxy.split(',')):
        env['NO_PROXY'] = env['no_proxy'] = ','.join(
            '::1' if host.strip() == '[::1]' else host for host in no_proxy.split(','))
    last=None
    # 应用刚停的 1~2 分钟内，Windows 的 TIME_WAIT 连接会让端口重绑失败（10013）；退避重试等其释放。
    for attempt in range(4):
      with open(RUNTIME/'logs/app.out.log','ab') as out,open(RUNTIME/'logs/app.err.log','ab') as err:
        # 守护进程跑在 pythonw 下时 sys.executable 是无窗口版；应用主进程固定用控制台版 python.exe。
        py = ROOT/'.venv'/'Scripts'/'python.exe'
        if not py.is_file():py = sys.executable
        proc=subprocess.Popen([str(py),'-m','app'],cwd=ROOT,stdout=out,stderr=err,env=env,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
      (RUNTIME/'app.pid').write_text(str(proc.pid))
      identity=process_identity(proc.pid)
      if not identity:
        last='应用启动后立即退出';time.sleep(10*(attempt+1));continue
      (RUNTIME/'app-process.json').write_text(json.dumps(identity),encoding='utf-8')
      ready=False
      for _ in range(120):
        if proc.poll() is not None:
            tail=(RUNTIME/'logs/app.err.log').read_text('utf-8',errors='replace').strip().splitlines()[-1:]
            last=f'应用进程退出：returncode={proc.returncode}；'+(tail[0].strip() if tail else '无新增错误输出')
            break
        if port_open(c['web_port']):
            try:
                h=app_state()
                if h.get('database')=='ready':
                    print(f'应用及数据库就绪 http://localhost:{c["web_port"]}{lan_hint(c["web_port"])}；可选模型状态请查看健康页');return h
            except Exception as error:last=type(error).__name__
        time.sleep(.5)
      else:
        raise RuntimeError(f'应用就绪检查超时：{last}；进程保留供诊断，不输出启动成功')
      time.sleep(20*(attempt+1))
    raise RuntimeError(f'应用未能启动（{last}）；多为端口 TIME_WAIT 未释放，稍等 1-2 分钟再试或交由守护进程自动拉起')


def stop_app():
    import httpx
    (RUNTIME/'watchdog.paused').write_text(str(time.time()))
    c=settings()
    if port_open(c['web_port']):
        app_state()  # Verify ownership before sending the internal credential.
        try:
            result=httpx.post(f'http://127.0.0.1:{c["web_port"]}/api/internal/stop',headers={'X-Internal-Token':c['storage_secret']},timeout=5,trust_env=False)
            result.raise_for_status()
        except (httpx.ReadError,httpx.RemoteProtocolError):pass
    for _ in range(120):
        if not port_open(c['web_port']) and not own_app_running():return
        time.sleep(.5)
    raise RuntimeError('应用或后台任务尚未完全退出；不会强杀，也不会继续备份')


def stop():
    stop_app();c=settings()
    if port_open(c['mysql_port']):
        assert_mysql();env=os.environ.copy();env['MYSQL_PWD']=c['mysql_root_password']
        subprocess.run([str(exe('mysqladmin')),'--no-defaults','--protocol=TCP','-h127.0.0.1',f'-P{c["mysql_port"]}','-uroot','shutdown'],env=env,check=True)
        for _ in range(60):
            if not port_open(c['mysql_port']):break
            time.sleep(.5)
        if port_open(c['mysql_port']):raise RuntimeError('MySQL尚未退出')
    print('项目服务已正常停止')


def file_hash(path):
    value=hashlib.sha256()
    with open(path,'rb') as stream:
        for block in iter(lambda:stream.read(1024*1024),b''):value.update(block)
    return value.hexdigest()


def database_counts(database):
    database=name_checked(database)
    with connection(database=database) as con,con.cursor() as cur:
        cur.execute('SHOW TABLES');tables=[row[0] for row in cur.fetchall()]
        result={}
        for table in tables:
            name_checked(table);cur.execute(f'SELECT COUNT(*) FROM `{table}`');result[table]=cur.fetchone()[0]
        return result


def backup():
    directories();require_app_stopped();assert_mysql();c=settings()
    folder=RUNTIME/'backups'/('backup-'+time.strftime('%Y%m%d-%H%M%S')+'-'+secrets.token_hex(3));folder.mkdir()
    env=os.environ.copy();env['MYSQL_PWD']=c['mysql_root_password']
    with open(folder/'database.sql','wb') as stream:
        subprocess.run([str(exe('mysqldump')),'--no-defaults','--protocol=TCP','-h127.0.0.1',f'-P{c["mysql_port"]}','-uroot',
            '--single-transaction','--no-tablespaces','--set-gtid-purged=OFF',name_checked(c['database'])],stdout=stream,env=env,check=True)
    for part in ('uploads','reports'):shutil.copytree(RUNTIME/part,folder/part)
    manifest={'format':1,'database':c['database'],'created_at':time.time(),'counts':database_counts(c['database']),
        'files':{str(path.relative_to(folder)).replace('\\','/'):file_hash(path) for path in folder.rglob('*') if path.is_file()},
        'models':[{'path':str(path.relative_to(ROOT)).replace('\\','/'),'sha256':file_hash(path)} for path in (ROOT/'models').rglob('*') if path.is_file()] if (ROOT/'models').exists() else []}
    (folder/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
    (folder/'README.txt').write_text('应用停止时生成的数据库与媒体备份。密钥和模型权重不打包；模型清单在manifest。restore必须指定不存在的新库，不覆盖当前业务库。',encoding='utf-8')
    print(folder);return folder


def restore(folder,confirmed=False,target_database=None):
    directories();require_app_stopped();assert_mysql();c=settings()
    if not confirmed or not target_database:raise RuntimeError('需要--target-database 新库名及--confirm-empty；绝不覆盖当前库')
    target=name_checked(target_database)
    if target==c['database']:raise RuntimeError('目标不能为当前业务数据库')
    folder=Path(folder or '').resolve()
    if not (folder/'manifest.json').is_file():raise RuntimeError('缺少备份manifest.json，拒绝未经校验的SQL导入')
    manifest=json.loads((folder/'manifest.json').read_text('utf-8'))
    if manifest.get('format')!=1 or 'database.sql' not in manifest.get('files',{}):raise RuntimeError('备份格式无效')
    entries=list(folder.rglob('*'))
    if any(path.is_symlink() or (hasattr(path,'is_junction') and path.is_junction()) for path in entries):raise RuntimeError('备份中含符号链接或目录联接，拒绝恢复')
    actual_files={str(path.relative_to(folder)).replace('\\','/') for path in entries if path.is_file() and str(path.relative_to(folder)).replace('\\','/') not in ('manifest.json','README.txt')}
    if actual_files!=set(manifest['files']):raise RuntimeError('备份文件清单不完整或含额外文件')
    for relative,digest in manifest['files'].items():
        path=(folder/relative).resolve()
        if not path.is_relative_to(folder) or not path.is_file() or file_hash(path)!=digest:raise RuntimeError('备份文件路径或SHA256校验失败')
    destination=RUNTIME/'restores'/target
    if destination.exists():raise RuntimeError('恢复媒体目录已存在，拒绝覆盖')
    temporary_user='restore_'+secrets.token_hex(8);temporary_password=secrets.token_urlsafe(24)
    with connection(root=True) as con,con.cursor() as cur:
        cur.execute('SELECT COUNT(*) FROM information_schema.SCHEMATA WHERE SCHEMA_NAME=%s',(target,))
        if cur.fetchone()[0]:raise RuntimeError('目标数据库已经存在，拒绝覆盖或合并')
        cur.execute(f'CREATE DATABASE `{target}` CHARACTER SET utf8mb4')
        cur.execute("CREATE USER %s@'localhost' IDENTIFIED BY %s",(temporary_user,temporary_password))
        cur.execute(f"GRANT ALL ON `{target}`.* TO %s@'localhost'",(temporary_user,))
    try:
        env=os.environ.copy();env['MYSQL_PWD']=temporary_password
        with open(folder/'database.sql','rb') as stream:
            subprocess.run([str(exe('mysql')),'--no-defaults','--protocol=TCP','--binary-mode=1','--local-infile=0',
                '-h127.0.0.1',f'-P{c["mysql_port"]}',f'-u{temporary_user}',target],stdin=stream,env=env,check=True)
        counts=database_counts(target)
        if counts!=manifest['counts']:raise RuntimeError('恢复后的表行数与备份清单不符；保留新库供检查，未改业务库')
        destination.mkdir(parents=True)
        for part in ('uploads','reports'):shutil.copytree(folder/part,destination/part)
        for relative,digest in manifest['files'].items():
            if relative.startswith(('uploads/','reports/')) and file_hash(destination/relative)!=digest:raise RuntimeError('恢复媒体校验失败')
        restrict_application(target)
        result={'target_database':target,'active_database_unchanged':c['database'],'counts':counts,'media_directory':str(destination),
            'files_verified':len(manifest['files']),'configuration_switched':False,
            'next':'未自动切换。正式切换须先停应用并备份配置与当前媒体；确认保留原件后，将config.database改为目标库，并将恢复媒体放入清空后的活动目录。补齐模型、重建索引，使用备份时的管理员口令。不要覆盖未备份业务媒体。'}
        (destination/'restore-result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps(result,ensure_ascii=False,indent=2));return result
    finally:
        with connection(root=True) as con,con.cursor() as cur:cur.execute("DROP USER IF EXISTS %s@'localhost'",(temporary_user,))


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('action',choices=['setup','migrate','start','stop','stop-app','doctor','backup','restore','open-browser','watchdog'])
    parser.add_argument('--mysql-source');parser.add_argument('--backup');parser.add_argument('--target-database');parser.add_argument('--confirm-empty',action='store_true');parser.add_argument('--no-demo',action='store_true');args=parser.parse_args()
    if args.action=='watchdog':
        sys.path.insert(0,str(Path(__file__).resolve().parent))
        import watchdog
        watchdog.main();raise SystemExit(0)
    if args.action=='open-browser':
        import webbrowser,psutil
        app_state()
        port=settings()['web_port']
        def up(address):
            # 本机刚设完静态 IP 时接口可能短暂未就绪；重试两次、超时 2 秒。
            for _ in range(2):
                try:
                    with socket.create_connection((address,port),2):return True
                except OSError:time.sleep(0.6)
            return False
        # 优先 192.168.31.6（用户指定的设备网地址，带重试扛住网卡生效时序）；
        # 兜底 localhost；VMware/WSL 等虚拟网卡地址永不打开。
        virtual=('vmware','vethernet','wsl','virtualbox','hyper-v','loopback','tap')
        lan=[a.address for name,addrs in psutil.net_if_addrs().items()
             for a in addrs if a.family==socket.AF_INET and not a.address.startswith(('127.','169.254.'))
             and not any(tag in name.lower() for tag in virtual)]
        ordered=['192.168.31.6','127.0.0.1']+[ip for ip in lan if ip!='192.168.31.6']
        for candidate in ordered:
            if up(candidate):url=f'http://{candidate}:{port}';break
        webbrowser.open(url)
    elif args.action=='setup':prepare(args.mysql_source,args.no_demo)
    elif args.action=='migrate':print(json.dumps(migrate(),ensure_ascii=False));restrict_application()
    elif args.action=='start':start()
    elif args.action=='stop':stop()
    elif args.action=='stop-app':stop_app()
    elif args.action=='backup':backup()
    elif args.action=='restore':restore(args.backup,args.confirm_empty,args.target_database)
    else:print(json.dumps(app_state(),ensure_ascii=False,indent=2))
