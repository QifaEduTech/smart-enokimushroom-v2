import asyncio
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .security import authorized, admin, operator
from .config import settings, save_settings
from . import planting_agent as service

router = APIRouter(prefix='/api/agent', tags=['种植对话助手'])


class SessionInput(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    batch_id: int | None = Field(default=None, gt=0, strict=True)
    analysis_id: int | None = Field(default=None, gt=0, strict=True)
    title: str = Field(default='新对话', min_length=1, max_length=80)


class MessageInput(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    message: str = Field(min_length=1, max_length=2000)
    request_id: str = Field(pattern=r'^[A-Za-z0-9_-]{8,80}$')


class AgentConfig(BaseModel):
    model_config = ConfigDict(extra='forbid')
    agent_enabled: bool
    agent_provider: str
    agent_base_url: str = Field(max_length=500)
    agent_model: str = Field(min_length=1, max_length=120)
    agent_api_key: str | None = Field(default=None, max_length=2000)

    @field_validator('agent_provider')
    @classmethod
    def provider(cls, value):
        if value not in ('ollama', 'openai_compatible'):
            raise ValueError('仅支持ollama/openai_compatible')
        return value

    @field_validator('agent_base_url')
    @classmethod
    def base_url(cls, value):
        value = value.strip().rstrip('/')
        parsed = urlparse(value)
        if parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError('地址不能包含凭据、查询参数或片段')
        if not parsed.hostname or parsed.scheme not in ('http', 'https'):
            raise ValueError('需要有效HTTP/HTTPS地址')
        if parsed.scheme == 'http' and parsed.hostname not in ('localhost','127.0.0.1','::1'):
            raise ValueError('HTTP仅允许本机模型服务，远程服务请使用HTTPS')
        return value


@router.get('/status')
async def status(user=Depends(authorized)):
    return await service.probe()


@router.get('/settings')
def read_settings(user=Depends(admin)):
    return service.configuration() | {'agent_key_configured': bool(settings()['agent_api_key'])}


@router.put('/settings')
def update_settings(body: AgentConfig, user=Depends(admin)):
    payload = body.model_dump(exclude_none=True)
    if not payload.get('agent_api_key'):
        payload.pop('agent_api_key', None)  # Blank keeps existing secret.
    if body.agent_provider == 'ollama' and urlparse(body.agent_base_url).path not in ('','/'):
        raise HTTPException(422, 'Ollama地址填服务根地址，不加/v1或/api')
    save_settings(payload)
    return {'status':'saved'}


@router.get('/sessions')
def sessions(batch_id: int | None = Query(default=None, gt=0), offset: int = Query(default=0, ge=0), user=Depends(authorized)):
    return service.list_sessions(user, batch_id, offset)


@router.post('/sessions')
def create(body: SessionInput, user=Depends(authorized)):
    return service.create_session(user, body.batch_id, body.title, body.analysis_id)


@router.get('/sessions/{sid}')
def conversation(sid: str, user=Depends(authorized)):
    return service.get_conversation(user, sid)


@router.post('/sessions/{sid}/archive')
def archive(sid: str, user=Depends(authorized)):
    return service.archive_session(user, sid)


@router.post('/sessions/{sid}/messages')
async def send(sid: str, body: MessageInput, user=Depends(authorized)):
    return await service.send_message(user, sid, body.message, body.request_id)


class LiveDemoInput(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    script_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')
    analysis_id: int = Field(gt=0, strict=True)
    stage: str = Field(pattern=r'^(analysis|knowledge)$')
    question: str = Field(min_length=1, max_length=2000)


def _live_worker(script, payload):
    env = os.environ.copy()
    env['PYTHONUTF8'] = '1'
    return subprocess.run([sys.executable, str(script), '--worker'], input=json.dumps(payload, ensure_ascii=False),
                          text=True, encoding='utf-8', capture_output=True, timeout=170, env=env)


@router.post('/live-demo')
async def live_demo(body: LiveDemoInput, user=Depends(operator)):
    script = Path(__file__).resolve().parents[1] / 'scripts' / 'show_ai_live.py'
    if not script.is_file() or hashlib.sha256(script.read_bytes()).hexdigest() != body.script_sha256:
        raise HTTPException(409, '学生电脑与服务器的展示脚本不一致，请先同步脚本。')
    if service.GATE.locked():
        raise HTTPException(429, '模型正在处理其他请求，请稍后重试')
    payload = body.model_dump(exclude={'script_sha256'}) | {'user': user}
    async with service.GATE:
        try:
            result = await asyncio.to_thread(_live_worker, script, payload)
        except subprocess.TimeoutExpired as exc:
            raise HTTPException(504, '展示运行超时，请检查服务器模型及会话状态。') from exc
    try:
        data = json.loads(result.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError) as exc:
        raise HTTPException(500, '服务器展示进程启动失败，请检查服务器日志。') from exc
    if result.returncode or 'error' in data:
        raise HTTPException(400, data.get('error', '服务器展示运行失败'))
    return data['result']
