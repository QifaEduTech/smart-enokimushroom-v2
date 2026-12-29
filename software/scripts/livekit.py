"""现场编码函数库：四岗展示脚本调用的封装层。

本文件是预备代码，不计入学生现场敲码行数；学生敲的是 show_iot / show_vision /
show_ai 三个调用编排脚本。函数只读或走公开接口；凭据由调用方传入，缺省 getpass 输入。
换机兜底：AI 岗在知识索引缺失时自动补建，平台或生成模型不可用时回放排练记录，
两种情况各打印一行提示，保证脚本不因电脑环境差异报错退出。
"""
import getpass
import json
import random
import sys
import threading
import time
from pathlib import Path

import httpx

BASE = 'http://127.0.0.1:8088/api'
ROOT = Path(__file__).resolve().parents[1]
for _stream in (sys.stdout, sys.stderr):  # 换机后控制台可能是GBK等编码：显示不了的字符用?代替，不报错退出
    if hasattr(_stream, 'reconfigure'):
        _stream.reconfigure(errors='replace')


def ask(prompt):
    """凭据输入：getpass 不回显，练习与现场行为一致。"""
    return getpass.getpass(prompt)


def login(username='demo', password=None, required=True):
    """登录换令牌，返回请求头；required=False 时平台未启动或账号不可用则提示并返回 None。"""
    password = password or ask('演示账号密码(不回显): ')
    try:
        token = httpx.post(f'{BASE}/auth/login', json={'username': username, 'password': password},
                           timeout=10).json().get('token')
    except (httpx.HTTPError, ValueError):
        token = None
    if token:
        return {'Authorization': f'Bearer {token}'}
    if required:
        raise ConnectionError(f'平台登录失败：请先运行 scripts\\start.cmd，并核对账号密码（{username}）')
    print('（平台未启动或账号不可用：依赖平台的环节显示排练记录）')
    return None


def health():
    """服务健康：数据库/模型/本地检索就绪状态。"""
    return httpx.get(f'{BASE}/health').json()


# ---------- 物联网岗 ----------

def mqtt_connect(device, org, secret):
    """设备级凭据连接本地MQTT并启动网络循环，返回 (client, 主题根 enoki/v1/{org}/{device})。"""
    import paho.mqtt.client as paho
    client = paho.Client(paho.CallbackAPIVersion.VERSION2, client_id='live-show')
    client.username_pw_set(device, secret)
    client.connect('127.0.0.1', 18883, keepalive=30)
    client.loop_start()
    return client, f'enoki/v1/{org}/{device}'


def publish_once(client, topic_root, message_id, metrics):
    """按契约发布一条遥测：message_id 是幂等键。"""
    payload = {'message_id': message_id, 'captured_at': time.time(), 'metrics': metrics}
    client.publish(f'{topic_root}/telemetry', json.dumps(payload, ensure_ascii=False), qos=1)
    return payload


def run_terminal(client, topic_root, device, seconds, base=None):
    """在已连接的 client 上启动模拟终端：订阅命令、0.8秒回执、每秒上报；返回上报条数。"""
    acked, sent = set(), 0
    stamp = lambda: time.strftime('%H:%M:%S')

    def on_command(c, u, message):
        try:
            command = json.loads(message.payload.decode('utf-8'))
        except Exception:
            return
        cid = command.get('command_id')
        if cid in acked:
            return
        acked.add(cid)
        print(stamp(), '收到命令', command.get('action'), command.get('params'))
        threading.Timer(0.8, lambda: send_ack(c, cid, command.get('action'))).start()

    def send_ack(c, cid, action):
        c.publish(f'{topic_root}/ack', json.dumps({'command_id': cid, 'status': 'succeeded',
                  'note': '现场编码终端执行完成（软件回执，非实物）'}, ensure_ascii=False), qos=1)
        print(stamp(), '已回执', cid[:8], action)

    client.subscribe(f'{topic_root}/commands', qos=1)
    print(stamp(), '已订阅命令')
    client.publish(f'{topic_root}/status', json.dumps({'online': True}), qos=1)
    print(stamp(), f'{device} 每秒上报，{seconds}秒自动停止')
    base = base or {'temperature': 22.0, 'humidity': 86.0, 'co2': 900.0, 'lux': 0.0}
    deadline = time.time() + seconds
    try:
        while time.time() < deadline:
            metrics = {'co2': round(base['co2'] + random.uniform(-15, 15), 1),
                       'temperature': round(base['temperature'] + random.uniform(-0.2, 0.2), 2),
                       'humidity': round(base['humidity'] + random.uniform(-0.5, 0.5), 2),
                       'lux': base['lux']}
            publish_once(client, topic_root, f'live-{device}-{int(time.time() * 1000)}', metrics)
            sent += 1
            time.sleep(1)
    except KeyboardInterrupt:
        print('现场编码终端手动停止')
    finally:
        client.publish(f'{topic_root}/status', json.dumps({'online': True, 'closing': True}), qos=1)
        client.disconnect()
        client.loop_stop()
    print('现场编码终端已断开；共上报', sent, '条')
    return sent


def telemetry_query(head, batch_id, device_code=None, limit=200):
    """遥测查询（扁平字段：temperature/humidity/co2/lux/quality）。"""
    params = {'batch_id': batch_id, 'limit': limit}
    if device_code:
        params['device_code'] = device_code
    return httpx.get(f'{BASE}/telemetry', headers=head, params=params).json()['items']


def publish_telemetry(client, topic_root, metrics, message_id=None):
    """发布一条遥测；message_id 缺省按时间戳自动生成（重跑不受历史记录影响），返回消息编号。"""
    mid = message_id or f'live-{int(time.time() * 1000)}'
    payload = {'message_id': mid, 'captured_at': time.time(), 'metrics': metrics}
    client.publish(f'{topic_root}/telemetry', json.dumps(payload, ensure_ascii=False), qos=1)
    return mid


def wait_telemetry(head, batch_id, device_code, message_id, timeout=6):
    """轮询等待遥测入库，返回记录；超时返回 None。"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        for row in telemetry_query(head, batch_id, device_code):
            if row['message_id'] == message_id:
                return row
        time.sleep(0.5)
    return None


def count_telemetry(head, batch_id, device_code, message_id):
    return len([r for r in telemetry_query(head, batch_id, device_code) if r['message_id'] == message_id])


def health_ok(head=None):
    """前置核验并打印一行；数据库与本地检索就绪时返回 True。"""
    state = health()
    print('health:', state.get('database'), 'model', state.get('model_ready'),
          'rag', state.get('embedding', {}).get('ready'))
    return state.get('database') == 'ready' and state.get('embedding', {}).get('ready', True)


def find_event(head, batch_id, message_id):
    for event in disease_events(head, batch_id):
        if event['message_id'] == message_id:
            return event
    return None


def assert_mapping(head, event):
    """类别映射核对并打印，返回是否一致。"""
    codes = disease_codes(head)
    ok = event['disease_name'] == codes.get(event['disease_code'])
    print('映射核对', event['disease_code'], '→', codes.get(event['disease_code']), '；一致 =', ok)
    return ok


def devices(head):
    """设备台账：device_id/online/batch_code 等。"""
    return httpx.get(f'{BASE}/devices', headers=head).json()


# ---------- 视觉岗 ----------

def demo_event(head, batch_id, mid, disease_code='green_mold', risk='MEDIUM'):
    """生成合成演示事件（无权重闭环入口）；同 mid 重推返回 deduplicated。"""
    response = httpx.post(f'{BASE}/batches/{batch_id}/disease-demo', headers=head,
                          json={'scenario': 'mold', 'disease_code': disease_code,
                                'risk_level': risk, 'message_id': mid})
    return response.json()


def disease_events(head, batch_id=None, limit=100):
    """病害事件列表（item 含 message_id/disease_name/source/alarm_id/alarm_status/boxes）。"""
    params = {'limit': limit}
    if batch_id:
        params['batch_id'] = batch_id
    return httpx.get(f'{BASE}/disease-events', headers=head, params=params).json()['items']


def disease_codes(head):
    """类别映射：{代码: 显示名称}。"""
    return {c['code']: c['name'] for c in httpx.get(f'{BASE}/disease-codes', headers=head).json()}


def alarms(head, batch_id):
    return httpx.get(f'{BASE}/alarms?batch_id={batch_id}', headers=head).json()


def commands(head, batch_id):
    """批次指令记录（overview.commands）：含 id/device/action/params/status/origin/reason。"""
    return httpx.get(f'{BASE}/batches/{batch_id}/overview', headers=head).json()['commands']


def review(head, alarm_id, action='ack', note=''):
    """告警复核：ack/resolve/close/false_positive，保留操作人与依据。"""
    return httpx.post(f'{BASE}/alarms/{alarm_id}/review', headers=head,
                      json={'action': action, 'note': note})


def stats_disease(head, batch_id):
    """病害统计：total / by_source / demo_count 分列。"""
    return httpx.get(f'{BASE}/stats/disease?batch_id={batch_id}', headers=head).json()


def filter_by_conf(boxes, thresholds):
    """推理后处理策略演示：按多档置信度阈值过滤检测框，返回 {阈值: [框]}。"""
    result = {}
    for threshold in thresholds:
        result[threshold] = [b for b in boxes if (b.get('confidence') or 0) >= threshold]
    return result


# ---------- AI岗 ----------

def build_splitter():
    """中文感知切片器：按句切分、字符计数，与平台 ingest 同参数。"""
    import re
    from llama_index.core.node_parser import SentenceSplitter
    return SentenceSplitter(chunk_size=420, chunk_overlap=40, tokenizer=lambda v: list(v),
                            chunking_tokenizer_fn=lambda v: re.findall(r'[^。！？\n]+[。！？\n]?|[。！？\n]', v))


def split_chunks(splitter, text):
    return splitter.split_text(text)


def rag_index():
    """加载本地向量索引，返回 (index, manifest)。

    依次尝试：平台已建好的索引 → 新电脑首次运行时经平台自动建索引 → 平台未启动时
    用 knowledge_samples 在内存建临时索引 → 以上都不可用时回放排练记录。
    """
    import json
    from llama_index.core import StorageContext, load_index_from_storage
    manifest_file = ROOT / 'runtime' / 'rag' / 'current.json'
    try:
        if not manifest_file.exists():
            _provision_index()
        manifest = json.loads(manifest_file.read_text('utf-8'))
        index = load_index_from_storage(StorageContext.from_defaults(persist_dir=str(ROOT / manifest['path'])),
                                        embed_model=_embedding())
        return index, manifest
    except Exception as error:
        print(f'（平台知识索引不可用：{type(error).__name__}；改用本机临时索引）')
    try:
        return _local_index()
    except Exception as error:
        print(f'（本机临时索引不可用：{type(error).__name__}；检索结果显示排练记录）')
        return _RecordedIndex(), dict(RECORDED_MANIFEST)


def _embedding():
    """项目内的本地向量模型（CPU 推理），与平台建索引用的是同一个。"""
    import sys
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from app.knowledge import embedding
    return embedding()


def _provision_index():
    """新电脑首次运行：知识库为空时经平台导入 knowledge_samples 演示资料，再构建向量索引。"""
    head = login('admin')
    docs = httpx.get(f'{BASE}/knowledge/documents', headers=head, timeout=10).json()
    print('（首次运行：正在准备知识索引，约需十几秒）', flush=True)
    if not docs:
        for path in sorted((ROOT / 'knowledge_samples').glob('*')):
            if path.suffix.lower() in ('.pdf', '.docx', '.md', '.txt'):
                httpx.post(f'{BASE}/knowledge/documents', headers=head, timeout=120,
                           files={'file': (path.name, path.read_bytes())},
                           data={'source': '知识库演示素材'}).raise_for_status()
    httpx.post(f'{BASE}/knowledge/index', headers=head, timeout=300).raise_for_status()


def _local_index():
    """平台不可用时的替代：用 knowledge_samples 在内存建临时索引；分片器与向量模型和平台一致，检索是真实的。"""
    import hashlib
    from llama_index.core import VectorStoreIndex
    from llama_index.core.schema import TextNode
    embed_model = _embedding()  # 顺带把项目根加入 sys.path，下一行才能导入 app
    from app.knowledge import extract
    nodes = []
    for path in sorted((ROOT / 'knowledge_samples').glob('*')):
        if path.suffix.lower() not in ('.pdf', '.docx', '.md', '.txt'):
            continue
        try:
            chunks = split_chunks(build_splitter(), extract(path))
        except Exception:
            continue
        nodes += [TextNode(text=chunk, id_=f'{path.name}:{i}', metadata={'name': path.name, 'chunk': i + 1},
                           excluded_embed_metadata_keys=['name', 'chunk']) for i, chunk in enumerate(chunks)]
    if not nodes:
        raise FileNotFoundError('knowledge_samples 下没有可用的演示资料')
    digest = hashlib.sha256(''.join(node.text for node in nodes).encode()).hexdigest()
    return VectorStoreIndex(nodes, embed_model=embed_model), {'chunks': len(nodes), 'fingerprint': digest}


# 排练记录：2026-12-04 开发机上真实运行得到的检索结果与生成回答，仅在索引、模型或平台不可用时回放。
RECORDED_MANIFEST = {'chunks': 52, 'fingerprint': '553ea0fc245e597c2ea242ce5cf1f6e247e29e5d6f3fe61f783283470e1abfe5'}
RECORDED_HITS = [
    (0.8463, '白灵菇栽培管理资料.md', 1, ' 白灵菇出菇期光照管理 光照需求概述白灵菇属于低温型食用菌，菌丝生'),
    (0.6854, '白玉菇栽培技术知识库.docx', 10, '6.3\u3000生育期控形白玉菇的商品形态由二氧化碳、光照和温度三者共同塑造，其中二氧'),
    (0.6794, '白玉菇栽培技术知识库.docx', 21, '加湿系统 | 高压微雾或超声波加湿，经风道送入，喷头不得直对菇体 | 直喷会在菌'),
    (0.6468, '白玉菇栽培技术知识库.docx', 2, '10\u3000常见问题处置\t13附录A\u3000关键参数速查卡\t15附录B\u3000引用标准与参考文'),
]
RECORDED_ANSWER = (
    '您的查询“股票大盘今天收盘点数是多少”涉及股票市场信息，但根据您提供的资料和批次事实，我无法提供任何股票相关数据。原因如下：\n\n'
    '1. **资料范围限制**：您给定的资料（[1] 白玉菇栽培技术知识库.docx）仅包含金针菇（白玉菇）种植技术内容，包括关键控制点、问题处置流程和参数速查卡等，**完全不涉及股票市场或金融数据**。资料中无任何股票大盘、收盘点数、市场行情等信息。\n\n'
    '2. **批次事实空缺**：当前批次事实为 `{}`（空值），表示未提供任何批次生产数据，也无股票相关事实可引用。\n\n'
    '3. **无依据虚构**：作为金针菇种植资料助手，我严格遵循“不虚构指标”的原则。资料中无任何依据支持股票大盘点数的计算或陈述，因此**不能编造或推测任何股票数据**。\n\n'
    '4. **职责边界**：我的角色仅限于金针菇种植技术咨询（如资料[1]中所述），不涉及股票市场、金融分析或外部数据。若需股票信息，请查询正规金融平台（如证券交易所官网、专业财经APP）。\n\n'
    '**结论**：基于给定资料与批次事实，**无依据明确说明股票大盘今天收盘点数**。请勿将本助手用于股票市场查询。')


class _RecordedIndex:
    """索引与向量模型都不可用时使用：retrieve() 回放排练记录，返回结构与真实索引一致。"""

    def as_retriever(self, similarity_top_k=4):
        from types import SimpleNamespace
        hits = [SimpleNamespace(score=score,
                                node=SimpleNamespace(metadata={'name': name, 'chunk': chunk}, text=text))
                for score, name, chunk, text in RECORDED_HITS[:similarity_top_k]]
        return SimpleNamespace(retrieve=lambda question: hits)


def retrieve(index, question, top_k=4):
    return index.as_retriever(similarity_top_k=top_k).retrieve(question)


def platform_ask(head, question, batch_id=None):
    """平台知识问答（与本地检索共用同一索引）。

    平台未接入生成模型、未启动或请求超时时，返回排练记录中的真实回答（mode=recorded）。
    """
    body = {'question': question}
    if batch_id:
        body['batch_id'] = batch_id
    result = {}
    if head:
        try:
            result = httpx.post(f'{BASE}/knowledge/ask', headers=head, json=body, timeout=120).json()
        except (httpx.HTTPError, ValueError):
            result = {}
    if isinstance(result, dict) and 'generated' in result.get('mode', ''):
        return result
    if head:
        print('（平台未接入生成模型或生成超时：以下回答为排练时的真实运行记录）')
    return {'answer': RECORDED_ANSWER, 'citations': [{}], 'mode': 'recorded', 'warnings': []}


def agronomy_text():
    """切片演示用的白灵菇光照管理文本（与知识库演示版素材同口径）。"""
    return ('白灵菇属于低温型食用菌，菌丝生长阶段不需要光照，原基形成和子实体发育阶段一般需要适量散射光。'
            '光照不足时原基分化慢，出菇不齐，菇形也容易出现异常，所以出菇期的光照管理直接影响商品外观。'
            '光照过强则可能使菇体色泽变深、品质下降，完全黑暗也不便于观察和定向管理。'
            '生产中一般记录照度、光源和照射时段，按品种要求和栽培阶段调整，不以固定数值代替品种说明。'
            '出现光照持续偏低时，先核对传感器是否被遮挡或灯具故障，再结合阶段要求决定是否补光。'
            '补光由规则联动执行，执行结果以设备回执为准，人工也可以切换到手动模式单独控制各排灯。'
            '补光后应复查照度是否回到恢复阈值，避免频繁启停缩短灯具寿命。'
            '巡检时把环境光照、设备状态和处置记录放在同一批次核对。'
            '绿霉菌污染多因培养料灭菌不彻底或环境高温高湿引起，发现污染袋应立即移出菇房并对局部消毒。'
            '菌盖腐烂与褐斑病属于细菌性病害，高温高湿且通风不足时容易发生，管控重点是降低菇体表面湿度。'
            '识别结果只能提示风险等级与复核线索，确诊和处置方案需人工复核现场样本后确定。')


def demo_question():
    return '白灵菇出菇期光照不足会有什么影响，为什么要补光？'


def bad_question():
    return '股票大盘今天收盘点数是多少'


# ---------- 方案②：公开权重真实推理（ultralytics 可选，缺失时优雅跳过） ----------
def predict_conf(image_path, conf, weights='yolo11n.pt'):
    """用公开 COCO 预训练权重做真实推理，返回 [(类别, 置信度), ...]；未安装返回 None。"""
    try:
        from ultralytics import YOLO
    except ImportError:
        print('（ultralytics 未安装，跳过真实推理段；现场运行用 uv run --with ultralytics）')
        return None
    local = ROOT / 'models' / weights
    model = YOLO(str(local) if local.exists() else weights)
    result = model.predict(source=str(image_path), conf=conf, verbose=False)[0]
    return [(result.names[int(b.cls)], round(float(b.conf), 3)) for b in result.boxes]
