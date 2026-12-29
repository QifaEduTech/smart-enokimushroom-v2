"""Publish a Spark input snapshot via single-node WebHDFS."""
import hashlib
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid4

import httpx

from .config import settings
from .spark_snapshot import encode_records, normalize_samples


class HdfsError(RuntimeError):
    pass


def export_snapshot(batch_id, rows):
    config = settings()
    origin = config['analysis_hdfs_url'].strip().rstrip('/')
    if not origin:
        return None
    user = config['analysis_hdfs_user'].strip()
    try:
        endpoint = urlsplit(origin)
        port = endpoint.port
    except ValueError as error:
        raise HdfsError('HDFS 地址无效，请检查服务器配置') from error
    if (endpoint.scheme != 'http' or not endpoint.hostname or not port or endpoint.username
            or endpoint.path or endpoint.query or endpoint.fragment or not user
            or ':' in endpoint.hostname):
        raise HdfsError('HDFS 配置需要 HTTP 地址、端口和写入用户名')

    directory = f'/enoki/analysis/batch-{batch_id}'
    path = f'{directory}/{uuid4().hex}.json'
    _, records = normalize_samples(rows)
    content = encode_records(records)
    try:
        with httpx.Client(timeout=8, follow_redirects=False, trust_env=False) as client:
            base = origin + '/webhdfs/v1'
            mkdir = client.put(base + directory, params={'op': 'MKDIRS', 'user.name': user, 'permission': '755'})
            mkdir.raise_for_status()
            if mkdir.json().get('boolean') is not True:
                raise HdfsError('HDFS 未创建快照目录')
            create = client.put(base + path, params={'op': 'CREATE', 'user.name': user,
                                                     'overwrite': 'false', 'permission': '644', 'replication': 1})
            if create.status_code != 307:
                create.raise_for_status()
                raise HdfsError('HDFS 未返回 DataNode 写入地址')
            target = urlsplit(create.headers.get('Location', ''))
            if (target.scheme != 'http' or not target.port or target.path != '/webhdfs/v1' + path):
                raise HdfsError('HDFS 返回的 DataNode 写入地址无效')
            # Single node: use the configured host with the DataNode HTTP port.
            upload_url = urlunsplit(('http', f'{endpoint.hostname}:{target.port}', target.path, target.query, ''))
            upload = client.put(upload_url, content=content, headers={'Content-Type': 'application/octet-stream'})
            upload.raise_for_status()
            if upload.status_code != 201:
                raise HdfsError('HDFS 未确认快照写入')
    except (httpx.HTTPError, ValueError, AttributeError) as error:
        raise HdfsError('HDFS 快照写入失败，请检查服务、地址与目录权限') from error
    return {'uri': f'webhdfs://{endpoint.hostname}:{port}{path}', 'sha256': hashlib.sha256(content).hexdigest()}
