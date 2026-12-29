import hashlib
import hmac
import secrets
import time
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select, delete, func
from .db import transaction, User, LoginSession, Record

bearer = HTTPBearer(auto_error=False)
ROLES = ('admin', 'operator', 'viewer')

def password_hash(password):
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac('sha256', password.encode(), salt.encode(), 240000).hex()
    return f'{salt}${digest}'

def password_valid(password, encoded):
    salt, digest = encoded.split('$')
    return hmac.compare_digest(hashlib.pbkdf2_hmac('sha256', password.encode(), salt.encode(), 240000).hex(), digest)

def create_admin(username, password):
    if len(password) < 6:
        raise ValueError('管理员口令至少6位')
    with transaction() as db:
        if db.scalar(select(User).where(User.username == username)):
            return False
        db.add(User(username=username, password=password_hash(password), role='admin'))
    return True

def org_name(db, org_id):
    if org_id is None:
        return None
    row = db.get(Record, org_id)
    return row.data.get('name') if row and row.kind == 'org' else None

def login(username, password):
    with transaction() as db:
        user = db.scalar(select(User).where(User.username == username))
        if user is None or not password_valid(password, user.password):
            raise HTTPException(401, '账号或密码错误')
        if user.disabled:
            raise HTTPException(401, '账号已停用，请联系管理员')
        token = secrets.token_urlsafe(32)
        db.add(LoginSession(token_hash=hashlib.sha256(token.encode()).hexdigest(), user_id=user.id, expires=time.time()+43200))
        return {'token': token, 'user': {'id': user.id, 'username': user.username, 'role': user.role,
                'org_id': user.org_id, 'org_name': org_name(db, user.org_id), 'display_name': user.display_name or user.username}}

def _current(db, credentials):
    session = db.scalar(select(LoginSession).where(LoginSession.token_hash == hashlib.sha256(credentials.credentials.encode()).hexdigest()))
    if session is None or session.expires < time.time():
        raise HTTPException(401, '登录已过期')
    user = db.get(User, session.user_id)
    if not user:
        raise HTTPException(401, '账号不可用')
    if user.disabled:
        raise HTTPException(401, '账号已停用')
    return {'id': user.id, 'username': user.username, 'role': user.role,
            'org_id': user.org_id, 'display_name': user.display_name or user.username}

def authorized(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)):
    if credentials is None:
        raise HTTPException(401, '请先登录')
    with transaction() as db:
        return _current(db, credentials)

def optional_user(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)):
    """Endpoints that accept either a user session or device credentials."""
    if credentials is None:
        return None
    with transaction() as db:
        return _current(db, credentials)

def operator(user=Depends(authorized)):
    """Mutating endpoints require at least operator; viewers are read-only at the API layer."""
    if user['role'] not in ('admin', 'operator'):
        raise HTTPException(403, '只读账号无权执行该操作')
    return user

def admin(user=Depends(authorized)):
    if user['role'] != 'admin':
        raise HTTPException(403, '需要管理员权限')
    return user

def disable_user(user_id):
    with transaction() as db:
        user = db.get(User, user_id)
        if not user:
            raise HTTPException(404, '用户不存在')
        if user.role == 'admin' and not user.disabled:
            enabled_admins = db.scalar(select(func.count()).select_from(User).where(User.role == 'admin', User.disabled == False))
            if enabled_admins <= 1:
                raise HTTPException(409, '不能停用最后一个可用管理员')
        user.disabled = True
        db.execute(delete(LoginSession).where(LoginSession.user_id == user_id))
        return {'id': user_id, 'disabled': True}
