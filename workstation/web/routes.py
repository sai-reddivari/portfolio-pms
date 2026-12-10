"""Read-only workstation HTTP routes and JSON responses."""
import json
from html import escape
from urllib.parse import parse_qs

import psycopg

from ..reports.benchmark import get_report
from .benchmark import BASE, STYLES, render_report
from ..reports.retail import valued_retail
from ..strategies.saix import run_replay
from .views import retail_html, saix_html


def application(dsn, *, benchmark_home=False):
    def app(environ, respond):
        path = environ.get("PATH_INFO","/")
        status, kind = "200 OK","text/html; charset=utf-8"
        try:
            if environ["REQUEST_METHOD"] not in ("GET","HEAD"):
                status, content = "405 Method Not Allowed","Read-only reports"
            elif path == "/benchmarks/style.css":
                kind, content = "text/css; charset=utf-8", STYLES
            elif path in (BASE, BASE + ".json") or (path == "/" and benchmark_home):
                report = get_report(dsn, environ.get("QUERY_STRING", ""))
                content = report if path.endswith(".json") else render_report(report)
            elif path in ("/","/retail","/retail.json"):
                with psycopg.connect(dsn) as db:
                    db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
                    report = valued_retail(db)
                content = report if path.endswith(".json") else retail_html(report)
            elif path in ("/saix","/saix.json"):
                policy = parse_qs(environ.get("QUERY_STRING","")).get("policy",["full-replication"])[0]
                if policy not in ("full-replication","cash-first"):
                    raise ValueError("Unknown SAIX policy")
                report = run_replay(policy=policy)
                content = report if path.endswith(".json") else saix_html(report)
            else:
                status, content = "404 Not Found","Unknown report"
        except LookupError as exc:
            status, content = "404 Not Found", escape(str(exc))
        except ValueError as exc:
            status, content = "400 Bad Request", escape(str(exc))
        except psycopg.Error:
            status, content = "503 Service Unavailable","Database unavailable"
        if isinstance(content, dict):
            kind = "application/json; charset=utf-8"
            content = json.dumps(content, indent=2, default=str, allow_nan=False) + "\n"
        data = content.encode()
        respond(status,[("Content-Type",kind),("Content-Length",str(len(data))),("Cache-Control","no-store"),
                        ("X-Content-Type-Options","nosniff")])
        return [b"" if environ["REQUEST_METHOD"]=="HEAD" else data]
    return app
