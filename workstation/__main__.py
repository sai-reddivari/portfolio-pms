"""Launch the local workstation or export its reports."""
import argparse
from pathlib import Path
from wsgiref.simple_server import make_server

import psycopg
from psycopg.conninfo import make_conninfo

from .market_data.history import process_history
from .reports.benchmark import publish
from .reports.retail import valued_retail
from .retail import book_example
from .storage.postgres import prepare
from .web.export import export_demo
from .web.routes import application
from .web.views import retail_html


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
    dsn = make_conninfo(**common,user="saix_reader")
    if args.export_html or args.export_demo:
        with psycopg.connect(dsn) as db:
            db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            if args.export_demo:
                export_demo(db,args.export_demo)
            else:
                args.export_html.write_text(retail_html(valued_retail(db),offline=True))
        return
    with make_server("127.0.0.1",args.port,application(dsn)) as server:
        print(f"Open http://127.0.0.1:{args.port}/retail",flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
