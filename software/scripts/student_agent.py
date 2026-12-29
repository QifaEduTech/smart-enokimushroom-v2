"""Explicit student-PC Ollama lifecycle. Never invoked by normal setup/start.

This script is delivered for student PCs; do not execute setup/start on the
development PC. Runtime and weights stay under the project root.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import zipfile

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.config import RUNTIME, save_settings
from manage import process_identity, port_open

VERSION = 'v0.40.16'
ARCHIVE_SHA256 = '50fcf5ad54277f2fa5d173ebfc93bcb017adbc0c9ef2314daabc96ca9e6aa64e'
DOWNLOAD_URL = f'https://github.com/ollama/ollama/releases/download/{VERSION}/ollama-windows-amd64.zip'
DOWNLOAD_URLS = (f'https://gh-proxy.com/{DOWNLOAD_URL}', DOWNLOAD_URL)
HOME = ROOT / 'env' / 'ollama'
EXE = HOME / 'ollama.exe'
MODELS = ROOT / 'models' / 'ollama'
STATE = RUNTIME / 'student-agent-process.json'
BASE = 'http://127.0.0.1:11435'
MODEL = 'qwen3:4b'


def checksum(file):
    h = hashlib.sha256()
    with file.open('rb') as stream:
        for block in iter(lambda: stream.read(1024*1024), b''):
            h.update(block)
    return h.hexdigest()


def owned():
    if not STATE.exists():
        return None
    saved = json.loads(STATE.read_text('utf-8'))
    current = process_identity(saved['identity']['pid'])
    if current == saved['identity'] and Path(current['executable']).resolve() == EXE.resolve():
        return saved
    return None


def client(timeout=15):
    return httpx.Client(base_url=BASE, timeout=timeout, trust_env=False)


def start():
    if os.name != 'nt':
        raise RuntimeError('本地模型启动脚本目前仅支持Windows环境')
    if port_open(11435):
        if not owned():
            raise RuntimeError('11435被其他进程占用，未接管或停止该进程')
        with client() as c:
            c.get('/api/version').raise_for_status()
        print('本项目模型服务已运行')
        return
    if owned():
        raise RuntimeError('本项目模型进程存在但端口未就绪，请先检查日志或运行stop-agent.cmd')
    if not EXE.is_file():
        raise RuntimeError('模型运行程序尚未就绪，请先运行 setup-agent.cmd 完成本地模型部署')
    MODELS.mkdir(parents=True, exist_ok=True)
    (RUNTIME/'logs').mkdir(parents=True,exist_ok=True)
    env = dict(os.environ, OLLAMA_HOST=BASE.removeprefix('http://'), OLLAMA_MODELS=str(MODELS),
               OLLAMA_NUM_PARALLEL='1', OLLAMA_MAX_LOADED_MODELS='1', OLLAMA_CONTEXT_LENGTH='4096',
               OLLAMA_KEEP_ALIVE='5m', NO_PROXY='127.0.0.1,localhost', no_proxy='127.0.0.1,localhost')
    with (RUNTIME/'logs/student-agent.out.log').open('ab') as out, (RUNTIME/'logs/student-agent.err.log').open('ab') as err:
        process = subprocess.Popen([str(EXE),'serve'],cwd=HOME,env=env,stdout=out,stderr=err,
                                   creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    identity = process_identity(process.pid)
    if not identity:
        raise RuntimeError('模型进程启动失败，查看runtime/logs/student-agent.err.log')
    STATE.write_text(json.dumps({'identity':identity,'model_dir':str(MODELS),'base_url':BASE}),encoding='utf-8')
    for _ in range(60):
        if process.poll() is not None:
            raise RuntimeError('模型服务已退出，查看student-agent.err.log')
        try:
            with client(2) as c:c.get('/api/version').raise_for_status()
            print('本项目模型服务已启动：'+BASE)
            return
        except httpx.HTTPError:
            time.sleep(.5)
    raise RuntimeError('模型服务就绪超时，进程保留供诊断')


def install_runtime():
    marker = HOME/'distribution.json'
    if EXE.exists():
        if not marker.exists() or json.loads(marker.read_text('utf-8')).get('sha256') != ARCHIVE_SHA256:
            raise RuntimeError('已有Ollama程序但版本来源不匹配，保留原文件，请人工核对')
        return
    cache = RUNTIME/'cache'/'student-agent'
    cache.mkdir(parents=True,exist_ok=True)
    archive = cache/f'ollama-{VERSION}-windows-amd64.zip'
    if not archive.exists() or checksum(archive) != ARCHIVE_SHA256:
        part = archive.with_suffix('.part')
        print('下载Ollama程序，约1.6GB；优先使用下载加速源，失败后尝试官方源。')
        for attempt, url in enumerate((*DOWNLOAD_URLS, DOWNLOAD_URL)):
            try:
                print(f'下载源 {attempt+1}/3: {url}', flush=True)
                offset = part.stat().st_size if part.exists() else 0
                with httpx.Client(follow_redirects=True,timeout=60) as c:
                    with c.stream('GET',url,headers={'Range':f'bytes={offset}-'} if offset else {}) as r:
                        if r.status_code==416:
                            if checksum(part)==ARCHIVE_SHA256:part.replace(archive);break
                            part.unlink();continue
                        r.raise_for_status()
                        if r.status_code==206 and not r.headers.get('Content-Range','').startswith(f'bytes {offset}-'):
                            raise RuntimeError('下载分段不匹配')
                        with part.open('ab' if offset and r.status_code==206 else 'wb') as out:
                            written=offset if offset and r.status_code==206 else 0
                            previous=written//(32*1024*1024)
                            for block in r.iter_bytes(1024*1024):
                                out.write(block);written+=len(block)
                                if written//(32*1024*1024)>previous:
                                    previous=written//(32*1024*1024)
                                    print(f'已下载 {written//(1024*1024)} MB',flush=True)
                if checksum(part)!=ARCHIVE_SHA256:
                    part.unlink();raise RuntimeError('安装包SHA256不匹配，未解压')
                part.replace(archive);break
            except Exception as error:
                if attempt==2:raise
                print(f'下载失败（{type(error).__name__}），切换下载源并复用已下载分段…',flush=True);time.sleep(2)
        if not archive.exists() or checksum(archive)!=ARCHIVE_SHA256:
            raise RuntimeError('安装包下载或校验未完成，未解压')
    HOME.mkdir(parents=True,exist_ok=True)
    with zipfile.ZipFile(archive) as z:
        for item in z.infolist():
            if not (HOME/item.filename).resolve().is_relative_to(HOME.resolve()):
                raise RuntimeError('安装包包含越界路径')
        z.extractall(HOME)
    if not EXE.is_file():raise RuntimeError('安装包中未找到ollama.exe')
    marker.write_text(json.dumps({'version':VERSION,'sha256':ARCHIVE_SHA256,'source':DOWNLOAD_URL}),encoding='utf-8')


def check_model():
    if not owned():raise RuntimeError('未找到本项目管理的模型服务，请运行start-agent.cmd')
    with client() as c:
        response=c.post('/api/show',json={'model':MODEL});response.raise_for_status();show=response.json()
        if 'tools' not in show.get('capabilities',[]):raise RuntimeError('模型未声明工具调用能力')
        tags=c.get('/api/tags').json()
    result={'model':MODEL,'base_url':BASE,'model_info':show.get('details',{}),
            'capabilities':show.get('capabilities',[]),'installed_models':tags.get('models',[]),
            'note':'仅模型存在与声明检查；实际工具调用和质量须实测'}
    (RUNTIME/'student-agent-check.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(f'{MODEL}已安装，工具能力已声明；详情runtime/student-agent-check.json')


def setup():
    if os.name!='nt':raise RuntimeError('本地模型部署脚本目前仅支持Windows环境')
    if not (RUNTIME/'config.json').exists():raise RuntimeError('请先运行项目setup.cmd完成基础部署')
    if shutil.disk_usage(ROOT).free < 10*1024**3:raise RuntimeError('项目盘建议至少预留10GB可用空间')
    install_runtime();start()
    print('下载Qwen3 4B模型到 '+str(MODELS)+'；断网后可重新运行续传。')
    with client(120) as c:
        with c.stream('POST','/api/pull',json={'model':MODEL,'stream':True}) as response:
            response.raise_for_status();last=''
            for line in response.iter_lines():
                if not line:continue
                item=json.loads(line)
                if item.get('error'):raise RuntimeError('模型下载失败：'+item['error'])
                progress=item.get('status','')
                if item.get('total'):progress+=f" {int(item.get('completed',0)*100/item['total'])}%"
                if progress!=last:print(progress,flush=True);last=progress
    check_model()
    validate_model()
    save_settings({'agent_enabled':True,'agent_provider':'ollama','agent_base_url':BASE,'agent_model':MODEL})
    print('助手配置已保存。启动项目后在知识助手中检查模型并开始对话。')


def validate_model():
    """Student-only real generation smoke test with clearly synthetic inputs."""
    if not owned():raise RuntimeError('请先启动本项目模型服务')
    tool={'type':'function','function':{'name':'read_test_room',
          'description':'查询部署自检用的合成菌房，不涉及真实业务或设备。',
          'parameters':{'type':'object','properties':{},'required':[]}}}
    messages=[{'role':'system','content':'你是中文助手。需要查询数据时必须先调用工具，不要猜测。'},
              {'role':'user','content':'请调用read_test_room工具查询自检菌房信息。'}]
    options={'num_ctx':4096,'num_predict':300,'temperature':0}
    with client(180) as c:
        first=c.post('/api/chat',json={'model':MODEL,'messages':messages,'tools':[tool],
                                      'think':False,'stream':False,'options':options})
        first.raise_for_status();data=first.json();message=data.get('message',{})
        calls=message.get('tool_calls',[])
        if not calls or calls[0].get('function',{}).get('name')!='read_test_room':
            raise RuntimeError('模型未正确调用测试工具，未启用助手；请检查模型版本和工具能力')
        messages.append(message)
        messages.append({'role':'tool','content':'{"room":"部署自检菌房","co2":900,"source":"合成测试数据"}'})
        final=c.post('/api/chat',json={'model':MODEL,'messages':messages,'tools':[tool],
                                      'think':False,'stream':False,'options':options})
        final.raise_for_status();result=final.json();answer=result.get('message',{}).get('content','')
        if not answer.strip() or '900' not in answer:
            raise RuntimeError('模型未正确使用自检数据，未启用助手；请人工核验模型输出')
    record={'model':MODEL,'at':time.time(),'tool_call_verified':True,'synthetic_value_verified':True,
            'answer':answer,'total_duration_ns':result.get('total_duration'),
            'note':'本地环境实际模型的合成数据工具自检，不代表农艺质量或硬件验收'}
    (RUNTIME/'student-agent-model-validation.json').write_text(json.dumps(record,ensure_ascii=False,indent=2),encoding='utf-8')
    print('模型工具调用与合成数据回答自检通过，记录runtime/student-agent-model-validation.json')


def stop():
    state=owned()
    if not state:
        if port_open(11435):raise RuntimeError('端口不是已核验的本项目进程，未停止')
        print('本项目模型服务未运行');return
    try:
        with client(20) as c:c.post('/api/generate',json={'model':MODEL,'keep_alive':0})
    except httpx.HTTPError:pass
    if not owned():raise RuntimeError('进程身份发生变化，未终止')
    subprocess.run(['taskkill','/PID',str(state['identity']['pid']),'/T','/F'],check=True,capture_output=True)
    for _ in range(40):
        if not owned() and not port_open(11435):
            STATE.unlink(missing_ok=True);print('本项目模型服务已停止');return
        time.sleep(.25)
    raise RuntimeError('模型服务尚未完全停止，请检查进程')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['setup','start','stop','check','validate'])
    args=parser.parse_args()
    if hasattr(sys.stdout,'reconfigure'):sys.stdout.reconfigure(encoding='utf-8')
    {'setup':setup,'start':start,'stop':stop,'check':check_model,'validate':validate_model}[args.action]()


if __name__=='__main__':main()
