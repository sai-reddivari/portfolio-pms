"""Launch the local workstation or export its reports."""
import argparse
import subprocess
from pathlib import Path
from wsgiref.simple_server import make_server

import psycopg
from psycopg.conninfo import make_conninfo

from .market_data.history import process_history
from .reports.benchmark import publish
from .reports.retail_dashboard import report as retail_report
from .retail import book_example
from .storage.postgres import prepare
from .web.export import export_demo
from .web.routes import application
from .web.views import retail_html
from .storage.reference_sync import sync
from .reports import factor_risk, algorithm_registry
from .accounting.strategy import ensure_hierarchy
from .reports.benchmark_registry import publish_registry


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port",type=int,default=8792)
    exports = parser.add_mutually_exclusive_group()
    exports.add_argument("--export-html",type=Path)
    exports.add_argument("--export-demo",type=Path)
    args = parser.parse_args()
    common = prepare()
    with psycopg.connect(**common,user="saix_owner",autocommit=True) as db:
        publish(db, "2026-12-02")
        book_example(db)
        for error in process_history(db):
            print("Price history pending:",error,flush=True)
        with db.transaction():
            ensure_hierarchy(db)
            sync(db)
            publish_registry(db)
            factor_risk.publish(db)
            algorithm_registry.publish(db)
    dsn = make_conninfo(**common,user="saix_reader")
    if args.export_html or args.export_demo:
        with psycopg.connect(dsn) as db:
            db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            if args.export_demo:
                export_demo(db,args.export_demo)
            else:
                args.export_html.write_text(retail_html(retail_report(db),offline=True))
        return
    from .accounting.strategy_closeout_worker import arm, load_status
    if load_status().get("state") in {"WAITING","RETRYING"}:
        try:
            arm()
        except (OSError,subprocess.SubprocessError) as exc:
            print(f"Paper close-out worker could not rearm ({type(exc).__name__}).",flush=True)
    with make_server("127.0.0.1",args.port,application(dsn)) as server:
        print(f"Open http://127.0.0.1:{args.port}/retail",flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
