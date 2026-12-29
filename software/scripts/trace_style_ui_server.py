"""Explicitly isolated SQLite UI fixture. Never connects to the production database."""
import argparse
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--test-only', action='store_true', required=True)
    parser.add_argument('--port', type=int, default=18091)
    args = parser.parse_args()
    import uvicorn
    from fastapi import Depends, FastAPI
    from sqlalchemy import select
    from app import api, admin_api, batch_analysis_api, db, domain, ledger, ops_api
    from app import product_trace, product_trace_api, report_proof
    from app.desktop import mount_desktop
    from app.security import admin, create_admin

    cache = ROOT / 'runtime/cache'
    cache.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='trace-style-', dir=cache) as folder:
        db.initialize('sqlite:///' + str(Path(folder) / 'test.sqlite'))
        ledger.settings = lambda: {'storage_secret': 'isolated-trace-style-only'}
        report_proof.settings = lambda: {'storage_secret': 'isolated-trace-style-only'}
        create_admin('qa', 'qa-trace-style-only')
        with db.transaction() as session:
            batch = db.Batch(code='TRACE-STYLE-TEST', name='包装溯源界面测试', room='隔离测试菌房', source='simulated', state={})
            session.add(batch)
            session.flush()
            domain.add(session, 'telemetry', {'temperature': 16, 'humidity': 82, 'co2': 850, 'lux': 300,
                                            'quality': 'VALID', 'source': 'simulated'}, batch.id)
            domain.add(session, 'growth', {'stage': '采收期', 'height_mm': 120, 'count': 30}, batch.id)
        app = FastAPI()
        for module in (api, admin_api, ops_api, batch_analysis_api, product_trace, product_trace_api):
            app.include_router(module.router)
        mount_desktop(app, ROOT)
        server = uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', port=args.port, log_level='warning'))

        @app.post('/__qa/tamper')
        def tamper(user=Depends(admin)):
            with db.transaction() as session:
                sample = session.scalar(select(db.Record).where(db.Record.kind == 'telemetry'))
                sample.data = {**sample.data, 'temperature': 40}
            return {'test_only': True}

        @app.post('/__qa/shutdown')
        def shutdown(user=Depends(admin)):
            server.should_exit = True
            return {'test_only': True}

        print(f'ISOLATED TRACE UI TEST ONLY: http://127.0.0.1:{args.port}', flush=True)
        try:
            server.run()
        finally:
            db._engine.dispose()


if __name__ == '__main__':
    main()
