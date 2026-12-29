import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / 'runtime'
CONFIG_FILE = RUNTIME / 'config.json'
DEFAULTS = dict(web_host='127.0.0.1', web_port=8088, mysql_port=13306,
                database='mushroom_v2', db_user='mushroom_app', db_password='',
                llm_base_url='', llm_model='', llm_api_key='',
                embedding_base_url='', embedding_model='', embedding_api_key='',
                agent_enabled=False,agent_provider='ollama',agent_base_url='http://127.0.0.1:11435',
                agent_model='qwen3:4b',agent_api_key='',
                mqtt_enabled=False,mqtt_host='127.0.0.1',mqtt_port=18883,
                mqtt_backend='embedded',emqx_host='127.0.0.1',emqx_port=1883,
                emqx_username='enoki-platform',emqx_password='',emqx_tls=False,
                emqx_dashboard_url='',camera_public_origin='',camera_upload_alias='',
                # 局域网摄像头接收端随平台启停：固件只推 JPEG，凭据由平台侧代填，重启后无需人工拉起。
                camera_receiver_enabled=True,camera_receiver_host='0.0.0.0',camera_receiver_port=500,
                camera_ingress_code='ESP32-P4',
                analysis_hdfs_url='', analysis_hdfs_user='')

def settings():
    return DEFAULTS | (json.loads(CONFIG_FILE.read_text('utf-8')) if CONFIG_FILE.exists() else {})

def directories():
    for name in ('uploads', 'reports', 'logs', 'rag', 'backups', 'cache'):
        (RUNTIME / name).mkdir(parents=True, exist_ok=True)

def save_settings(values):
    directories()
    current = settings() | values
    tmp = CONFIG_FILE.with_suffix('.tmp')
    tmp.write_text(json.dumps(current, ensure_ascii=False, indent=2), 'utf-8')
    tmp.replace(CONFIG_FILE)

def safe_file(relative):
    path = (ROOT / relative).resolve()
    if not path.is_relative_to(RUNTIME / 'uploads') and not path.is_relative_to(RUNTIME / 'reports'):
        raise ValueError('文件路径不在允许目录')
    return path
