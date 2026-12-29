"""Compute a batch-analysis snapshot in a fresh process for the live coding demo."""
import argparse
from functools import partial
from getpass import getpass
from pathlib import Path
import sys

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import batch_analysis as analysis
from app.environment_evidence import sample_digest


def show(snapshot, result):
    counts = result['counts']
    print(f"批次 {snapshot.get('batch_code', '本地练习')} | 来源 {snapshot['source']}")
    if evidence := snapshot.get('history_evidence'):
        print(f"AI 消息 #{evidence['turn_id']} | 证据 {evidence['evidence_id']} | 原始明细 {evidence['loaded_records']} 条")
        print(f"输入摘要 {evidence['input_digest']}")
    excluded = {}
    labels = {'quality': '质量标记', 'malformed': '格式错误', 'range': '超量程',
              'conflict': '相同编号内容冲突', 'duplicate': '重复消息'}
    for item in result['rejected']:
        label = labels[item['reason']]
        excluded[label] = excluded.get(label, 0) + 1
    print(f"清洗 | 原始 {counts['input']} 条，有效 {counts['kept']} 条，排除 {counts['excluded']} 条 {excluded}")
    print(f"分析 | 时间窗 {counts['windows']}，可判定 {counts['eligible']}，无采样 {counts['empty']}")
    names = {'temperature': '温度偏高', 'humidity': '湿度偏高', 'co2': 'CO₂偏高', 'lux': '光照偏低'}
    for rule in result['rules']:
        print(f"挖掘 | {names[rule['left']]} → {names[rule['right']]}，"
              f"命中 {rule['matches']}/{rule['windows']} 窗，支持度 {rule['support']:.1%}，"
              f"置信度 {rule['confidence']:.1%}，提升度 {rule['lift']:.2f}")
    if not result['rules']:
        print('挖掘 | 当前窗口未达到关联展示条件')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--batch-id', type=int, help='页面选中的批次 ID')
    parser.add_argument('--snapshot-id', type=int, help='复用电脑端运行详情中的输入快照编号')
    account = parser.add_mutually_exclusive_group()
    account.add_argument('--username', default='demo')
    account.add_argument('--ask-username', action='store_true', help='运行时输入平台账号')
    parser.add_argument('--url', default='http://127.0.0.1:8088')
    parser.add_argument('--offline', action='store_true', help='用固定样本计算，仅打印本地结果')
    engine = parser.add_mutually_exclusive_group()
    engine.add_argument('--spark', action='store_true', help='在工位使用本地 PySpark 清洗')
    engine.add_argument('--spark-sql', action='store_true', help='打开 Spark SQL 命令行进行交互式清洗')
    args = parser.parse_args()
    cleaner = analysis.clean_samples
    if args.spark:
        try:
            from app.spark_cleaning import SparkCleaner
            cleaner = SparkCleaner()
        except (ImportError, RuntimeError) as error:
            print(f'无法启动 Spark：{error}', file=sys.stderr)
            return 1
    if args.spark_sql:
        from app.spark_sql_cleaning import clean_in_shell
        cleaner = clean_in_shell
    if args.offline:
        start, end, rows = analysis.demonstration_snapshot()
        settings = {'start': start, 'end': end, 'window_seconds': 900, 'min_samples': 2,
                    'min_windows': 10, 'min_matches': 3, 'thresholds': analysis.DEFAULT_THRESHOLDS}
        show({'source': 'demo_fixture'}, analysis.analyze(rows, settings, cleaner=cleaner))
        print('本地练习，结果未保存到平台')
        return 0
    if not args.batch_id or args.batch_id < 1:
        parser.error('联机运行请提供 --batch-id')
    username = input('平台账号: ').strip() if args.ask_username else args.username
    if not username:
        parser.error('请输入平台账号')
    try:
        with httpx.Client(base_url=args.url.rstrip('/'), timeout=30, trust_env=False) as client:
            response = client.post('/api/auth/login', json={'username': username, 'password': getpass('密码: ')})
            response.raise_for_status()
            client.headers['Authorization'] = 'Bearer ' + response.json()['token']
            base = f'/api/batches/{args.batch_id}/analysis'
            if args.snapshot_id:
                response = client.get(f'{base}/snapshots/{args.snapshot_id}')
            else:
                response = client.post(f'{base}/snapshots', json={'source': 'demo_fixture'})
            response.raise_for_status()
            snapshot = response.json()
            evidence = snapshot.get('history_evidence')
            if evidence and sample_digest(snapshot['rows']) != evidence['input_digest']:
                print('快照输入摘要与 AI 历史证据不符', file=sys.stderr)
                return 1
            if reference := snapshot.get('hdfs'):
                if not args.spark_sql:
                    raise ValueError('此快照已发布到 HDFS，请使用 --spark-sql')
                print(f"HDFS 输入快照 #{snapshot['id']} | {reference['uri']}", flush=True)
                cleaner = partial(cleaner, hdfs=reference)
            result = analysis.analyze(snapshot['rows'], snapshot['settings'], cleaner=cleaner)
            show(snapshot, result)
            response = client.post(f'{base}/runs', json={'snapshot_id': snapshot['id'],
                                                        'expected_digest': analysis.result_digest(result)})
            response.raise_for_status()
            print(f"系统分析编号 #{response.json()['id']} | 输入快照 #{snapshot['id']}")
    except httpx.HTTPStatusError as error:
        print(f'平台请求失败（HTTP {error.response.status_code}）: {error.response.text[:300]}', file=sys.stderr)
        return 1
    except httpx.RequestError as error:
        print(f'无法连接平台: {error}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (ImportError, OSError, RuntimeError, ValueError) as error:
        print(f'分析未保存：{error}', file=sys.stderr)
        raise SystemExit(1) from None
    finally:
        if 'pyspark.sql' in sys.modules:
            spark = sys.modules['pyspark.sql'].SparkSession.getActiveSession()
            if spark is not None:
                spark.stop()
