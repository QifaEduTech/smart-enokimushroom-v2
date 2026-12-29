"""Bridge a platform snapshot to the native Spark SQL CLI on the workstation."""
import base64
import json
import hashlib
import re
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from .batch_analysis import BOUNDS, METRICS
from .spark_snapshot import encode_records, normalize_samples

RESULT_PREFIX = 'BATCH_RESULT='
REASONS = {'quality', 'malformed', 'range', 'conflict', 'duplicate'}
# Continue from the first-pass classifications written in the interactive session.
PUBLISH_SQL = f"""CREATE OR REPLACE TEMP VIEW ranked AS
SELECT position,
  MIN(struct(captured_at, temperature, humidity, co2, lux)) OVER identity_window
    <> MAX(struct(captured_at, temperature, humidity, co2, lux)) OVER identity_window AS conflict,
  ROW_NUMBER() OVER (PARTITION BY device_code, message_id ORDER BY position) AS seq
FROM checked
WHERE initial IS NULL AND message_id <> ''
WINDOW identity_window AS (PARTITION BY device_code, message_id);

CREATE OR REPLACE TEMP VIEW decisions AS
SELECT position, CASE
  WHEN initial IS NOT NULL THEN initial
  WHEN conflict THEN 'conflict'
  WHEN seq > 1 THEN 'duplicate'
END AS reason
FROM checked LEFT JOIN ranked USING (position);

SELECT COALESCE(reason, 'kept') AS status, COUNT(*) AS samples
FROM decisions GROUP BY COALESCE(reason, 'kept') ORDER BY status;

SELECT concat('{RESULT_PREFIX}', to_json(sort_array(collect_list(
    named_struct('position', position, 'reason', reason))), map('ignoreNullFields', 'false')))
FROM decisions;
"""


def _initial_sql(records, hdfs=None):
    content = encode_records(records)
    if hdfs is None:
        data = base64.b64encode(content).decode()
        input_sql = f"SELECT decode(unbase64('{data}'), 'UTF-8') AS payload"
    else:
        uri, digest = hdfs['uri'], hdfs['sha256']
        if not re.fullmatch(r'webhdfs://[a-zA-Z0-9.-]+:\d+/enoki/analysis/batch-\d+/[a-f0-9]{32}\.json', uri):
            raise ValueError('HDFS 快照地址格式无效')
        if digest != hashlib.sha256(content).hexdigest():
            raise ValueError('平台快照和 HDFS 输入摘要不一致')
        input_sql = f"""SELECT CASE WHEN sha2(value, 256) = '{digest}' THEN value
    ELSE raise_error('HDFS snapshot SHA-256 mismatch') END AS payload FROM text.`{uri}`"""
    fields = ', '.join(f'{field}:DOUBLE' for field in ('captured_at', *METRICS))
    missing = ' OR '.join(f'row.{field} IS NULL' for field in ('captured_at', *METRICS))
    outside = ' OR '.join(f'row.{field} NOT BETWEEN {lower} AND {upper}'
                          for field, (lower, upper) in BOUNDS.items())
    schema = f'ARRAY<STRUCT<position:INT,message_id:STRING,device_code:STRING,quality:STRING,boolean_value:BOOLEAN,{fields}>>'
    return f"""SET spark.sql.cli.print.header=false;
CREATE TEMP VIEW raw AS
SELECT row.*, (row.boolean_value OR {missing}) AS malformed,
       ({outside}) AS out_of_range
FROM (
    SELECT explode(from_json(payload, '{schema}')) AS row FROM ({input_sql})
);
"""


def _read_shell(process):
    payload = None
    pending = ''
    for char in iter(lambda: process.stdout.read(1), ''):
        pending += char
        if char == '\n':
            if pending.startswith(RESULT_PREFIX):
                payload = json.loads(pending[len(RESULT_PREFIX):])
                print('已读取 Spark 清洗结果。输入 quit; 退出并提交。', flush=True)
            else:
                print(pending, end='', flush=True)
            pending = ''
        elif pending.lstrip().startswith('spark-sql (') and pending.endswith('> '):
            print(pending, end='', flush=True)
            pending = ''
        elif pending.endswith('> ') and pending.strip() == '>':
            # Forward the CLI's indented continuation prompt as it arrives.
            print(pending, end='', flush=True)
            pending = ''
    if pending:
        print(pending, end='', flush=True)
    return payload


def _apply_decisions(frame, decisions):
    if (not isinstance(decisions, list) or len(decisions) != len(frame)
            or any(not isinstance(row, dict) or type(row.get('position')) is not int
                   or row['position'] != index or 'reason' not in row
                   or (row['reason'] is not None and (not isinstance(row['reason'], str) or row['reason'] not in REASONS))
                   for index, row in enumerate(decisions))):
        raise RuntimeError('Spark SQL 结果必须为每条原始记录返回唯一的位置和有效的排除原因。')
    rejected = [{'key': frame.at[row['position'], 'key'], 'reason': row['reason']}
                for row in decisions if row['reason']]
    clean = frame.loc[[row['position'] for row in decisions if row['reason'] is None]]
    return clean.sort_values(['captured_at', 'key']), rejected


def clean_in_shell(rows, *, hdfs=None):
    import pyspark

    launcher = Path(pyspark.__file__).resolve().parent / 'bin' / 'spark-sql.cmd'
    if not launcher.is_file():
        raise RuntimeError('找不到 spark-sql.cmd，请在大数据工位的项目 .venv 安装 PySpark 4.1.1。')
    frame, records = normalize_samples(rows)
    with TemporaryDirectory(prefix='enoki-spark-') as directory:
        workspace = Path(directory)
        (workspace / 'input.sql').write_text(_initial_sql(records, hdfs), encoding='ascii')
        (workspace / 'publish.sql').write_text(PUBLISH_SQL, encoding='ascii')
        print('Spark SQL 已准备当前快照。请按 scripts/spark-cleaning.sql 输入 9 行，包括 source publish.sql; 和 quit;。', flush=True)
        warehouse = workspace / 'spark-warehouse'
        warehouse.mkdir()
        with subprocess.Popen([str(launcher), '--master', 'local[2]', '--conf', 'spark.ui.enabled=false',
                               '--conf', 'spark.sql.catalogImplementation=in-memory',
                               '--conf', f'spark.sql.warehouse.dir={warehouse.as_uri()}', '--conf',
                               'spark.driver.host=127.0.0.1', '--conf', 'spark.driver.bindAddress=127.0.0.1',
                               '--conf', 'spark.sql.shuffle.partitions=2', '-i', 'input.sql'],
                              cwd=workspace, stdout=subprocess.PIPE, encoding='utf-8', errors='replace') as process:
            decisions = _read_shell(process)
            if process.wait() != 0:
                raise RuntimeError('Spark SQL 退出失败。请检查终端中的 Java 或 SQL 错误。')
    if decisions is None:
        raise RuntimeError('未收到 Spark SQL 结果。请在退出前运行 source publish.sql;。')
    return _apply_decisions(frame, decisions)
