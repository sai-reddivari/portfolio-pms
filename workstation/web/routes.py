"""Read-only workstation HTTP routes; each screen and its JSON share the same report."""
import json
import sqlite3
from contextlib import contextmanager
from datetime import date
from html import escape
from urllib.parse import parse_qs

import psycopg

from ..reports.benchmark import get_report
from ..reports.benchmark_registry import benchmarks
from ..reports.positions import report as position_report
from ..reports.trades import report as trade_report
from ..reports.retail_dashboard import report as retail_report
from ..strategies.saix import run_replay
from .benchmark import BASE, STYLES, render_report
from .institutional import institutional_html, pending_targets
from .reference import dispatch as reference_page
from ..reports import decision_support, factor_risk, usdjpy
from . import factor_risk as factor_view, usdjpy as fx_view
from .decision_support import algorithm_html, hedge_html
from pathlib import Path
from . import technical_guide, book, guide, cash, fx_research
from ..reports.cash import report as cash_report
from ..reports import portfolio_comparison
from . import portfolio_comparison as performance_view
from .benchmark import registry_html
from .views import retail_html, saix_html


@contextmanager
def reading(dsn):
    with psycopg.connect(dsn) as db:
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        yield db


def saix_report(db, policy):
    from ..reports.saix_book import booked_cutoff, booked_report

    if policy not in {"cash-first", "full-replication"}:
        raise ValueError("Unknown SAIX policy")
    try:
        if policy == "cash-first":
            cutoff = booked_cutoff(db)
        else:
            result = booked_report(db)
    except LookupError:
        return run_replay(policy=policy)
    if policy == "cash-first":
        return run_replay(end=cutoff, policy=policy)
    result["position_metrics"] = position_report(db, {"date": result["snapshots"][-1]["date"],
                                                     "portfolio_id": result["booking_portfolio_id"]})["positions"]
    return result


def institutional_report(db, as_of=None):
    exists = db.execute("SELECT to_regclass('paper_book.institutional_eod')").fetchone()[0]
    if exists and db.execute("SELECT EXISTS(SELECT FROM paper_book.institutional_eod)").fetchone()[0]:
        from ..reports.institutional import report
        result=report(db, as_of, with_sleeve_history=True)
        from ..reports.institutional_dashboard import enrich
        if db.execute("SELECT to_regclass('paper_book.hedge_ticket')").fetchone()[0]:
            from psycopg.rows import dict_row
            with db.cursor(row_factory=dict_row) as cur:
                cutoff=result["as_of"]
                cur.execute("""WITH cutoff AS (SELECT %s::date AS day)
                    SELECT h.ticker,h.side,h.quantity,h.limit_price,
                        CASE WHEN b.booking_id IS NOT NULL THEN 'BOOKED'
                             WHEN h.observed_at IS NULL OR (h.observed_at AT TIME ZONE 'America/New_York')::date > cutoff.day
                                 OR h.state='BOOKED' THEN 'WAITING'
                             ELSE h.state END AS state,
                        CASE WHEN (h.observed_at AT TIME ZONE 'America/New_York')::date <= cutoff.day THEN h.reason END AS reason,
                        b.booking_id,CASE WHEN b.booking_id IS NOT NULL THEN h.booked_cost END AS booked_cost,
                        h.assessment,d.strategy,d.sub_strategy
                    FROM paper_book.hedge_ticket h JOIN paper_book.strategy_directory d USING(portfolio_id,sleeve_id)
                    CROSS JOIN cutoff LEFT JOIN paper_book.booking b ON b.booking_id=h.booking_id AND b.event_date <= cutoff.day
                    WHERE d.portfolio=%s AND (h.decision_at AT TIME ZONE 'America/New_York')::date <= cutoff.day
                    ORDER BY h.ticker""",(cutoff,result["portfolio"]))
                result["hedge_tickets"]=cur.fetchall()
        if as_of:
            result["trade_proposals"]=[p for p in result.get("trade_proposals",[]) if str(p["decided_at"])[:10] <= str(as_of)]
        return enrich(db,result)
    return pending_targets()


def params(query, allowed):
    values = parse_qs(query, keep_blank_values=True)
    if set(values) - set(allowed) or any(len(v) != 1 for v in values.values()):
        raise ValueError("Unexpected or duplicate query parameter")
    options = {k:v[0] for k,v in values.items() if v[0]}
    if "date" in options:
        options["date"] = date.fromisoformat(options["date"]).isoformat()
    return options


def application(dsn, *, benchmark_home=False):
    def app(environ, respond):
        path = environ.get("PATH_INFO","/")
        route = path.removesuffix(".json")
        json_requested = path.endswith(".json")
        query = environ.get("QUERY_STRING","")
        status, kind = "200 OK","text/html; charset=utf-8"
        try:
            if environ["REQUEST_METHOD"] not in ("GET","HEAD"):
                status, content = "405 Method Not Allowed","Read-only reports"
            elif path == "/benchmarks/style.css":
                kind, content = "text/css; charset=utf-8", STYLES
            elif route == BASE or (path == "/" and benchmark_home):
                data = get_report(dsn, query)
                content = data if json_requested else render_report(data)
            elif route == "/order-recovery":
                from ..reports.order_recovery import report
                from .order_recovery import render
                params(query, [])
                content = report() if json_requested else render()
            elif path == "/paper-oms":
                from .paper_oms import render
                params(query, [])
                content = render()
            elif path == "/trade-lab":
                from .trade_lab import render
                content = render()
            elif route == "/investment-team":
                from ..storage import pm_registry
                from .investment_team import render
                with reading(dsn) as db:
                    data = pm_registry.report(db)
                content = data if json_requested else render(data)
            elif route == "/operations":
                from ..operations import latest
                from .operations import render as operations_view
                params(query, [])
                with reading(dsn) as db:
                    data = latest(db)
                content = data if json_requested else operations_view(data)
            elif path == "/stream-audit.json":
                from ..storage import ledger_stream, event_store
                with reading(dsn) as db:
                    content = {"ledger": ledger_stream.audit(db), "projection_breaks": event_store.reconcile(db)}
            elif route == "/chicago":
                selection = params(query, ["checkpoint"] if json_requested else []).get("checkpoint")
                if json_requested:
                    from ..weather_book import read_frame
                    if selection and (not selection.isdecimal() or len(selection)>18):
                        raise ValueError("Invalid Chicago checkpoint")
                    with reading(dsn) as db:
                        content = read_frame(db, int(selection) if selection else None)
                else:
                    content = Path(__file__).with_name("chicago.html").read_text()
            elif path == "/technical-guide":
                content = technical_guide.render()
            elif path == "/technical-guide.pdf":
                kind = "application/pdf"
                content = Path(__file__).with_name("technical-guide.pdf").read_bytes()
            elif path == "/":
                content=guide.render()
            elif route == "/cash":
                options=params(query,["portfolio_id","account_id","portfolio","account","currency","start_date","end_date"])
                with reading(dsn) as db:
                    data=cash_report(db,options)
                content=data if json_requested else cash.render(data)
            elif path == "/usdjpy/research":
                content=fx_research.render_index()
            elif path.startswith("/usdjpy/research/"):
                try:
                    content=fx_research.render_exhibit(path.removeprefix("/usdjpy/research/"))
                except KeyError:
                    status, content="404 Not Found","Unknown research exhibit"
            elif route == "/retail":
                with reading(dsn) as db:
                    data = retail_report(db)
                content = data if json_requested else retail_html(data)
            elif route == "/saix":
                policy = params(query, ["policy"]).get("policy","full-replication")
                with reading(dsn) as db:
                    data=saix_report(db,policy)
                    if json_requested:
                        content=data
                    else:
                        other="cash-first" if policy=="full-replication" else "full-replication"
                        content=saix_html(data,comparison=saix_report(db,other))
            elif route == "/performance":
                options=params(query,["portfolio","as_of"])
                portfolio=options.get("portfolio","saix")
                if portfolio not in {"saix","institutional"}:
                    raise ValueError("Choose SAIX or Institutional")
                as_of=date.fromisoformat(options["as_of"]) if options.get("as_of") else None
                with reading(dsn) as db:
                    data=portfolio_comparison.report(db,portfolio,as_of=as_of)
                content=data if json_requested else performance_view.render(data)
            elif route in ("/saix/rebalancing-policy","/usdjpy/execution-policy"):
                params(query,[])
                scope=route.split("/")[1]
                with reading(dsn) as db:
                    data=decision_support.algorithms(db)
                data={"algorithms":[r for r in data["algorithms"] if r["key"].startswith(scope+"-")]}
                content=data if json_requested else algorithm_html(data,portfolio=scope)
            elif route in ("/factor-risk","/usdjpy","/trading-algorithms","/hedge-research"):
                params(query,[])
                reader,renderer={
                    "/factor-risk":(factor_risk.report,factor_view.render),
                    "/usdjpy":(usdjpy.report,fx_view.render),
                    "/trading-algorithms":(decision_support.algorithms,algorithm_html),
                    "/hedge-research":(decision_support.hedge_review,hedge_html),
                }[route]
                with reading(dsn) as db:
                    data=reader(db)
                content=data if json_requested else renderer(data)
            elif route == "/institutional":
                as_of = params(query, ["date"]).get("date")
                with reading(dsn) as db:
                    data = institutional_report(db, as_of)
                content = data if json_requested else institutional_html(data)
            elif route in ("/securities","/prices","/pricing-rules","/corporate-actions"):
                with reading(dsn) as db:
                    content = reference_page(db,route,query,json_requested)
            elif route == "/benchmarks" or route.startswith("/benchmarks/"):
                params(query, [])
                with reading(dsn) as db:
                    data = benchmarks(db,route.split("/")[2] if route.startswith("/benchmarks/") else None)
                content = data if json_requested else registry_html(data)
            elif route in ("/positions","/trades"):
                trades = route == "/trades"
                allowed = book.POSITION_KEYS | ({"start_date","end_date"} if trades else {"date","include_closed"})
                options = params(query,allowed)
                with reading(dsn) as db:
                    data = (trade_report if trades else position_report)(db,options)
                content = data if json_requested else book.render(data,options,trades=trades)
            else:
                status, content = "404 Not Found","Unknown report"
        except LookupError as exc:
            status, content = "404 Not Found", escape(str(exc))
        except ValueError as exc:
            status, content = "400 Bad Request", escape(str(exc))
        except (psycopg.Error,sqlite3.Error):
            status, content = "503 Service Unavailable","Database unavailable"
        if isinstance(content, dict):
            kind = "application/json; charset=utf-8"
            content = json.dumps(content, indent=2, default=str, allow_nan=False) + "\n"
        data = content if isinstance(content, bytes) else content.encode()
        respond(status,[("Content-Type",kind),("Content-Length",str(len(data))),("Cache-Control","no-store"),
                        ("X-Content-Type-Options","nosniff")])
        return [b"" if environ["REQUEST_METHOD"]=="HEAD" else data]
    return app
