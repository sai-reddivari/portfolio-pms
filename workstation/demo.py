"""Serve the workshop benchmark."""
import argparse
from wsgiref.simple_server import make_server

import psycopg
from psycopg.conninfo import make_conninfo

from .web.routes import application
from .reports.benchmark import publish
from .storage.postgres import prepare


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--end", default="2026-12-02")
    parser.add_argument("--port", type=int, default=8791)
    parser.add_argument("--publish-only", action="store_true")
    args = parser.parse_args()
    common = prepare()
    with psycopg.connect(**common, user="saix_owner") as db:
        count = publish(db, args.end)
    print(f"Published {count} benchmark closes to PostgreSQL.", flush=True)
    if args.publish_only:
        return
    dsn = make_conninfo(**common, user="saix_reader")
    with make_server("127.0.0.1", args.port, application(dsn, benchmark_home=True)) as server:
        print(f"Open http://127.0.0.1:{args.port}/benchmarks/benchmark-1", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
