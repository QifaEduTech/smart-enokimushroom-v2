"""Initialize demo data in the configured project database."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.db import initialize
from app.demo_seed import seed_demo

if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    try:
        initialize()
        result = seed_demo()
        if result['status'] == 'created':
            print(f"演示数据已创建：{result['batch_code']}。请在页面中选择该批次。")
        else:
            print(f"演示数据已初始化，已跳过：{result['batch_code']}。")
    except Exception as exc:
        print(f'演示数据初始化失败：{exc}', file=sys.stderr)
        raise SystemExit(1)
