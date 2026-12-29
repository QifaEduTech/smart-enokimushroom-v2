"""Exercise WebHDFS transport and the batch-analysis handoff."""
import hashlib
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
from threading import Thread
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest

from app import batch_analysis, hdfs_snapshot
from app.spark_snapshot import encode_records, normalize_samples
from test_batch_analysis import analysis_client, create_batch


@pytest.fixture
def webhdfs(monkeypatch):
    files = {}
    operations = []

    class Handler(BaseHTTPRequestHandler):
        def respond(self, status, content=b'', **headers):
            self.send_response(status)
            self.send_header('Content-Length', str(len(content)))
            for key, value in headers.items():
                self.send_header(key, value)
            self.end_headers()
            self.wfile.write(content)

        def log_message(self, *_):
            pass

        def dispatch(self):
            uri = urlsplit(self.path)
            args = parse_qs(uri.query)
            op = args.get('op', [''])[0].upper()
            operations.append(op)
            if op == 'MKDIRS':
                self.respond(200, b'{"boolean":true}')
            elif op == 'CREATE' and 'datanode' not in args:
                self.respond(307, Location=f'{origin}{uri.path}?' + urlencode({'op': 'CREATE', 'datanode': 1}))
            elif op == 'CREATE':
                files[uri.path] = self.rfile.read(int(self.headers['Content-Length']))
                self.respond(201)
            elif op == 'GETFILEBLOCKLOCATIONS' and uri.path in files:
                payload = {'BlockLocations': {'BlockLocation': []}}
                self.respond(200, json.dumps(payload).encode(), **{'Content-Type': 'application/json'})
            elif op in ('GETFILESTATUS', 'LISTSTATUS', 'OPEN') and uri.path in files:
                data = files[uri.path]
                if op in ('GETFILESTATUS', 'LISTSTATUS'):
                    payload = {'FileStatus': {'length': len(data), 'blockSize': 134217728, 'type': 'FILE',
                                             'modificationTime': 0, 'accessTime': 0, 'replication': 1,
                                             'owner': 'enoki', 'group': 'enoki', 'permission': '644', 'pathSuffix': ''}}
                    if op == 'LISTSTATUS':
                        payload = {'FileStatuses': {'FileStatus': [payload['FileStatus']]}}
                    self.respond(200, json.dumps(payload).encode(), **{'Content-Type': 'application/json'})
                elif 'datanode' not in args:
                    self.respond(307, Location=f'{origin}{self.path}&datanode=1')
                else:
                    self.respond(200, data[int(args.get('offset', [0])[0]):], **{'Content-Type': 'application/octet-stream'})
            else:
                self.respond(404, b'{"RemoteException":{"exception":"FileNotFoundException","javaClassName":"java.io.FileNotFoundException","message":"missing"}}', **{'Content-Type': 'application/json'})

        do_PUT = dispatch
        do_GET = dispatch

    with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
        origin = f'http://127.0.0.1:{server.server_port}'
        monkeypatch.setattr(hdfs_snapshot, 'settings', lambda: {'analysis_hdfs_url': origin, 'analysis_hdfs_user': 'enoki'})
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield files, operations
        finally:
            server.shutdown()
            worker.join()


def test_hdfs_snapshot_and_verified_run(analysis_client, webhdfs):
    batch = create_batch(analysis_client, 'HDFS-DEMO')
    base = f'/api/batches/{batch}/analysis'
    assert 'hdfs' not in analysis_client.post(f'{base}/snapshots', json={'source': 'demo_fixture'}).json()
    files, operations = webhdfs
    assert not operations
    response = analysis_client.post(f'{base}/snapshots', json={'source': 'demo_fixture', 'terminal': True})
    assert response.status_code == 200, response.text
    snapshot = response.json()
    reference = snapshot['hdfs']
    data = files['/webhdfs/v1' + urlsplit(reference['uri']).path]
    assert data == encode_records(normalize_samples(snapshot['rows'])[1])
    assert reference['sha256'] == hashlib.sha256(data).hexdigest()
    assert operations == ['MKDIRS', 'CREATE', 'CREATE']
    assert analysis_client.get(f'{base}/snapshots/{snapshot["id"]}').json() == snapshot
    result = batch_analysis.analyze(snapshot['rows'], snapshot['settings'])
    submitted = analysis_client.post(f'{base}/runs', json={'snapshot_id': snapshot['id'],
                                                        'expected_digest': batch_analysis.result_digest(result)})
    assert submitted.status_code == 200, submitted.text
    run = submitted.json()
    assert run['terminal_verified'] and run['scope']['hdfs'] == reference
    assert analysis_client.post(f'{base}/runs/{run["id"]}/assistant-handoff').status_code == 200


def test_unreachable_hdfs_does_not_create_snapshot(analysis_client, monkeypatch):
    from sqlalchemy import select
    from app.db import Record, transaction

    batch = create_batch(analysis_client, 'HDFS-UNAVAILABLE')

    def fail(*_):
        raise hdfs_snapshot.HdfsError('HDFS 快照写入失败')

    monkeypatch.setattr(hdfs_snapshot, 'export_snapshot', fail)
    result = analysis_client.post(f'/api/batches/{batch}/analysis/snapshots', json={'source': 'demo_fixture', 'terminal': True})
    assert result.status_code == 503
    with transaction() as db:
        assert db.scalar(select(Record).where(Record.batch_id == batch, Record.kind == 'analysis_snapshot')) is None


@pytest.mark.skipif(os.environ.get('ENOKI_TEST_SPARK_HDFS') != '1', reason='requires Windows Spark SQL and JDK')
def test_windows_spark_sql_reads_webhdfs(analysis_client, webhdfs, monkeypatch):
    import subprocess
    from app import spark_sql_cleaning

    batch = create_batch(analysis_client, 'HDFS-SPARK-DEMO')
    base = f'/api/batches/{batch}/analysis'
    created = analysis_client.post(f'{base}/snapshots', json={'source': 'demo_fixture', 'terminal': True})
    assert created.status_code == 200, created.text
    snapshot = created.json()
    rows, reference = snapshot['rows'], snapshot['hdfs']
    files, operations = webhdfs
    original = subprocess.Popen
    code = Path('scripts/spark-cleaning.sql').read_text(encoding='utf-8')

    def interactive(*args, **kwargs):
        process = original(*args, **kwargs, stdin=subprocess.PIPE)
        process.stdin.write(code)
        process.stdin.close()
        return process

    monkeypatch.setattr(spark_sql_cleaning.subprocess, 'Popen', interactive)
    actual, rejected = spark_sql_cleaning.clean_in_shell(rows, hdfs=reference)
    expected, reasons = batch_analysis.clean_samples(rows)
    assert actual['key'].tolist() == expected['key'].tolist()
    assert sorted(rejected, key=lambda row: row['key']) == sorted(reasons, key=lambda row: row['key'])
    assert 'OPEN' in operations
    result = batch_analysis.analyze(rows, snapshot['settings'], cleaner=lambda rows: (actual, rejected))
    response = analysis_client.post(f'{base}/runs', json={'snapshot_id': snapshot['id'],
                                                        'expected_digest': batch_analysis.result_digest(result)})
    assert response.status_code == 200, response.text
    run = response.json()
    assert run['terminal_verified'] and run['scope']['hdfs'] == reference
    assert analysis_client.post(f'{base}/runs/{run["id"]}/assistant-handoff').status_code == 200
    name = '/webhdfs/v1' + urlsplit(reference['uri']).path
    files[name] += b' '
    with pytest.raises(RuntimeError):
        spark_sql_cleaning.clean_in_shell(rows, hdfs=reference)

    local, local_rejected = spark_sql_cleaning.clean_in_shell(rows)
    assert local['key'].tolist() == actual['key'].tolist()
    assert local_rejected == rejected
