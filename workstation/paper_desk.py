"""Run the loopback paper desk alongside the workstation. No broker connections."""

import argparse
import json
from pathlib import Path
from secrets import token_urlsafe
from socketserver import ThreadingMixIn
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer, make_server

import psycopg
from psycopg.conninfo import make_conninfo

from .accounting.desk import execute
from .accounting.desk_report import report
from .accounting.desk_setup import CONFIG, PRIVATE, setup
from .web import shell
from .web.routes import application
from .web.shell import page

WEB = Path(__file__).parent / "web"


class DeskServer(ThreadingMixIn, WSGIServer):
    """An idle browser connection must not block another tab."""

    daemon_threads = True


class DeskHandler(WSGIRequestHandler):
    timeout = 10


def server(port):
    if "/desk" not in dict(shell.DESK):
        shell.DESK = (("/desk", "Portfolio desk"), *shell.DESK)
    base = application(make_conninfo(host=str(PRIVATE), dbname="postgres", user="saix_reader"))
    host = f"127.0.0.1:{port}"
    key = token_urlsafe(32)

    def app(env, respond):
        path = env["PATH_INFO"]

        def send(data, status="200 OK", html=False):
            payload = data if html else json.dumps(data, default=str)
            respond(
                status,
                [
                    (
                        "Content-Type",
                        ("text/html" if html else "application/json") + "; charset=utf-8",
                    ),
                    ("Cache-Control", "no-store"),
                    ("X-Frame-Options", "DENY"),
                    ("Referrer-Policy", "no-referrer"),
                    ("X-Content-Type-Options", "nosniff"),
                ],
            )
            return [payload.encode()]

        if env.get("HTTP_HOST") != host:
            return send({}, "403 Forbidden")
        if path not in ("/desk", "/desk.json"):
            return base(env, respond)
        method = env["REQUEST_METHOD"]
        if path == "/desk" and method == "GET":
            scripts = "".join(
                (WEB / file).read_text() + "\n"
                for file in ("paper_oms.js", "friday.js", "ideas_demo.js", "desk_web.js")
            )
            return send(
                page(
                    "Portfolio desk",
                    "<style>"
                    + (WEB / "desk_web.css").read_text()
                    + "</style>"
                    + (WEB / "desk_web.html").read_text()
                    + f'<script>const deskKey="{key}";\n'
                    + scripts
                    + "</script>",
                ),
                html=True,
            )
        if path != "/desk.json" or method not in ("GET", "POST"):
            return send({}, "405 Method Not Allowed")
        try:
            if method == "POST":
                if (
                    env.get("HTTP_ORIGIN") != "http://" + host
                    or env.get("HTTP_X_DESK") != key
                    or env.get("CONTENT_TYPE") != "application/json"
                ):
                    return send({"error": "Reload the local desk and try again."}, "403 Forbidden")
                size = int(env.get("CONTENT_LENGTH") or 0)
                if not 0 < size <= 150000:
                    return send({"error": "Submit at most 150 KB per request."}, "400 Bad Request")
                body = json.loads(env["wsgi.input"].read(size))
            with psycopg.connect(**CONFIG) as db:
                if method == "GET":
                    db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
                    return send(report(db))
                result = execute(db, body)
            return send(result)
        except psycopg.errors.UniqueViolation:
            return send(
                {"error": "This name or identifier already exists. Choose a different one."},
                "409 Conflict",
            )
        except ValueError as ex:
            return send({"error": str(ex)}, "400 Bad Request")
        except (KeyError, TypeError, AttributeError, IndexError, psycopg.IntegrityError):
            return send(
                {"error": "Check the allocation, instrument, quantity and required fields."},
                "400 Bad Request",
            )
        except psycopg.Error:
            return send(
                {"error": "Paper ledger unavailable. Refresh before retrying."},
                "503 Service Unavailable",
            )

    return app


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8796)
    args = parser.parse_args()
    from .storage.postgres import prepare

    prepare()
    setup()
    with make_server(
        "127.0.0.1",
        args.port,
        server(args.port),
        server_class=DeskServer,
        handler_class=DeskHandler,
    ) as http:
        print(f"http://127.0.0.1:{args.port}/desk", flush=True)
        try:
            http.serve_forever()
        except KeyboardInterrupt:
            pass
