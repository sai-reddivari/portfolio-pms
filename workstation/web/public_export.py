"""Create a public release only from a consistent, read-only paper snapshot."""

import json
from pathlib import Path
import sys
import psycopg
from workstation.storage.postgres import PRIVATE
from workstation.storage import pm_registry
from workstation.accounting.desk import MANDATES
from workstation.operations import latest
from workstation.web import hosted_reports as hosted
from workstation.web import book, routes
from workstation.web.export import export_demo
from workstation.web.reference import dispatch, actions_html
from workstation.web.investment_team import render
from workstation.web import shell
from zipfile import ZipFile, ZIP_DEFLATED
import re


def pack(db, output, video):
    web = Path(__file__).parent
    output = Path(output)
    export_demo(db, output / "review.zip")
    with ZipFile(output / "review.zip") as z:
        files = {k: z.read(k) for k in z.namelist()}

    def page(key, title, html):
        files[key + ".html"] = shell.page(title, html, offline=True).encode()

    # Public release omits account identifiers, service logs, URLs and quote payloads from the operations feed.
    op = latest(db)
    checks = op["checks"]
    status = "No discrepancies reported" if checks["breaks"] == [] else "Requires review"
    page("operations", "Paper Operations", hosted.operations(op))
    page("securities", "Security Master", hosted.directory(db))
    history = routes.trade_report(db, {"start_date":"1900-01-01"})
    history["trades"] = [t for t in history["trades"] if t["portfolio"] in hosted.LABELS]
    if history["trades"]:
        history["start_date"] = str(min(t["date"] for t in history["trades"]))
    if checks["breaks"] or checks["fills"] != len(history["trades"]):
        raise ValueError("Saved reconciliation and demo trade count differ. Check the next complete operations run.")
    files["trades.html"] = book.render(history, {}, trades=True, offline=True).encode()
    team = render(pm_registry.report(db)).split('<main id="main">')[1].split("</main>")[0]
    team = (
        team[team.index("<style>") :]
        .replace('href="/operations#', 'href="operations.html#')
        .replace("The local beta", "This dated simulation")
    )
    page("investment-team", "Investment Team", team)
    # Fixed case study with saved NWS readings and sample market data only.
    page("chicago", "Chicago Temperature", (web / "chicago_replay.html").read_text())
    for key, title in [
        ("corporate-actions", "Corporate actions"),
        ("pricing-rules", "Pricing rules"),
    ]:
        if key == "corporate-actions":
            data = dispatch(db, "/" + key, {}, True)
            data["actions"] = [a for a in data["actions"] if a["entitlements"]]
            rendered = actions_html(data).replace(" events. Select", " portfolio events. Select")
        else:
            rendered = dispatch(db, "/" + key, {}, False).replace("<p>JSON</p>", "")
        view = rendered.split('<main id="main">')[1].split("</main>")[0]
        view = re.sub(r"<form.*?</form>", "", view, flags=re.S)
        view = re.sub(r"<a [^>]*>(.*?)</a>", r"\1", view)
        view = (
            view[: view.rfind("</details>") + 10]
            if key == "pricing-rules" and "</details>" in view
            else view
        )
        if key == "corporate-actions" and "</table>" in view:
            view = view[: view.rfind("</table>") + 8] + "</div>"
        page(key, title, view)
    basket = [
        x[0]
        for x in db.execute(
            "SELECT i.provider_symbol FROM paper_book.saix_benchmark_member t JOIN paper_ref.instrument i USING(instrument_id) ORDER BY 1"
        )
    ]
    model = [
        {"sleeve": s, "symbol": t, "weight": float(w)}
        for s, t, w in db.execute("""SELECT s.strategy,i.provider_symbol,h.market_value
        FROM paper_book.institutional_holding_eod h JOIN paper_book.strategy_directory s USING(sleeve_id)
        JOIN paper_ref.instrument i USING(instrument_id) WHERE h.session='2026-12-16' AND h.market_value>0 AND
        i.instrument_subtype IN ('EQUITY_ETF','COMMON_STOCK','BOND_ETF','GOLD_TRUST') ORDER BY 1,2""")
    ]
    total = sum(x["weight"] for x in model)
    for x in model:
        x["weight"] = round(x["weight"] / total, 8)
    assert len(basket) == 10 and len(model) > 0
    config = json.dumps(dict(mandates=MANDATES, basket=basket, model=model)).replace("<", r"\u003c")
    page(
        "prices",
        "Illustrative prices",
        """<h1>Illustrative prices for paper orders</h1><p>The public Portfolio Desk uses fixed example prices so you can reproduce each trade and its cash impact. These figures are independent of the four dated strategy reports.</p>
    <a href="desk.html#orders">Enter a paper order →</a><div class="scroll"><table><thead><tr><th>Symbol</th><th>Simulated price in USD</th></tr></thead><tbody id="prices"></tbody></table></div><script>"""
        + (web / "public_desk.js").read_text()
        + "\nfor(const r of createPublicDesk("
        + config
        + ").read().prices.filter(r=>r.session==='2026-12-16')){const tr=document.getElementById('prices').insertRow();tr.insertCell().textContent=r.symbol;tr.insertCell().textContent=r.mark.toFixed(2)}</script>",
    )
    src = Path("workstation/web")
    js = (src / "desk_web.js").read_text()
    js = (
        js[: js.index("    const r = await fetch('/desk.json'")]
        + """    data = publicDesk.read();
"""
        + js[js.index("    dates = [...new Set") :]
    )
    js = (
        js[: js.index("      const signature =")]
        + """      const v = publicDesk.post(b);
"""
        + js[js.index("      if (v.portfolio)") :]
    )
    js = js.replace("      requestKeys.delete(signature);", "").replace(
        "  const requestKeys = new Map();", ""
    )
    js = js.replace(
        "  $('reload').onclick = () => refresh().catch(e => message(e.message, true));",
        "  $('reload').onclick = () => { if (confirm('Clear all paper activity in this tab and restart the example?')) location.reload(); };",
    )
    js = (
        js.replace("Dated price replay", "Fixed example prices")
        .replace("FMP closing mark", "Synthetic price")
        .replace("AAPL uses synthetic marks.", "All prices are synthetic.")
        .replace("saved closing prices", "simulated prices")
        .replace("saved closing price", "simulated price")
        .replace(
            "Copy the relative weights of the model’s listed holdings by sleeve.",
            "Use the Dec 16 model weights with simulated prices.",
        )
        .replace("at their index weights once", "at simulated index weights once")
        .replace("share the PMS cash ledger", "appear in this tab’s simulated ledger")
        .replace("at the saved", "at the simulated")
    )
    html = (
        (src / "desk_web.html")
        .read_text()
        .replace("Local paper books", "Browser simulation")
        .replace("Refresh ledger", "Reset desk")
        .replace("Local PostgreSQL ·", "Temporary simulation ·")
        .replace(
            '<div class="tabs"',
            '<p class="meta">Practice with synthetic prices. All changes stay in this page and clear when you reload or leave. Use sample data only. <a href="partial-fills.mp4" target="_blank" rel="noopener">Watch how partial fills change a position (41 seconds) →</a></p><div class="tabs"',
        )
    )
    page(
        "desk",
        "Portfolio desk",
        "<style>"
        + (src / "desk_web.css").read_text()
        + "</style>"
        + html
        + "<script>\n"
        + "\n".join((src / f).read_text() for f in ["paper_oms.js", "friday.js", "ideas_demo.js"])
        + "\n"
        + (web / "public_desk.js").read_text()
        + "\nconst publicDesk=createPublicDesk("
        + config
        + ");\n"
        + js
        + "</script>",
    )
    files["partial-fills.mp4"] = Path(video).read_bytes()
    hosted.decorate(files, db)
    print("Model", len(model), "reconciliation", status)
    return files


def build(files, output):
    from html.parser import HTMLParser

    class Links(HTMLParser):
        def handle_starttag(self, tag, attrs):
            for field, value in attrs:
                if (
                    field in ("href", "src", "action")
                    and value
                    and not value.startswith(("https://", "mailto:", "#", "data:image/png;base64,"))
                ):
                    target = value.split("#")[0].split("?")[0]
                    if target not in files:
                        raise ValueError((filename, target[:100]))

    header = '<section class="nav-desk"><h2>Trading Desk</h2>'
    nav = (
        '<a href="desk.html">Portfolio Desk</a><a href="desk.html#ideas">Ideas · Beta</a>'
        '<a href="desk.html#friday">Portfolio Hedge · Beta</a>'
    )
    for filename in list(files):
        if not filename.endswith(".html"):
            continue
        s = files[filename].decode()
        if filename == "chicago.html":
            s=s.replace('class="subnav" href="chicago.html"', 'class="subnav" aria-current="page" href="chicago.html"')
        if filename == "index.html":
            start = s.index("<p>Follow a paper trade")
            end = s.index('<section class="architecture-panel">', start)
            s = (
                s[:start]
                + """<p>Track how a partial fill changes your holdings, test a hedge after a stock sale, or follow a fund redemption through settlement. The four portfolios below use dated market inputs and simulated trades.</p></header>
            <section class="guide-desk"><h2>Trading Desk</h2>
            <p>See what you own, what can still fill and how much risk remains. Try a paper order, then compare the trader’s view with the support desk’s record.</p>
            <div class="ops-links"><a href="desk.html#positions">Open Portfolio Desk →</a><a href="paper-oms.html">Place a futures order →</a><a href="order-recovery.html">Replay a cancellation →</a><a href="trade-lab.html">Paper Trade Lab →</a></div>
            <p style="border-top:1px solid #617299;padding-top:.8rem">Two scripted prototypes show how you could fund a gold purchase or resize a futures hedge after selling stock.</p>
            <div class="ops-links"><a href="desk.html#ideas">Ideas · Beta →</a><a href="desk.html#friday">Portfolio Hedge · Beta →</a><a href="partial-fills.mp4">Watch partial fills (41s) →</a></div></section>"""
                + s[end:]
            )
            s = s.replace(
                '<h2>Portfolio Operations</h2><div class="ops-links">',
                '<h2>Portfolio Operations</h2><div class="ops-links"><a href="operations.html">Review reconciliation →</a><a href="investment-team.html">Investment Team →</a><a href="chicago.html">Chicago Temperature →</a>',
            )
        s = s.replace(header, header + nav).replace(
            '<section class="nav-book"><h2>Portfolio Operations</h2>',
            '<section class="nav-book"><h2>Portfolio Operations</h2><a href="operations.html">Paper Operations</a>',
        )
        s = s.replace(
            '<section class="nav-reference"><h2>Reference Data</h2>',
            '<section class="nav-reference"><h2>Reference Data</h2><a href="prices.html">Illustrative Prices</a><a href="corporate-actions.html">Corporate Actions</a><a href="pricing-rules.html">Pricing Rules</a>',
        )
        s = s.replace(
            ">Event-Contract Hedge Scenarios</a>",
            '>Event-Contract Hedge Scenarios</a><a class="subnav" href="investment-team.html">Investment Team</a>',
        ).replace(
            ">Contract Payoff Lab</a>",
            '>Contract Payoff Lab</a><a class="subnav" href="chicago.html">Chicago Temperature</a>',
        )
        if filename == "order-recovery.html":
            s = (
                s.replace("filter='', playing=null;", "filter='', playing=null, paused=false;")
                .replace(
                    "playing?'Ⅱ Pause':'▶ Replay'", "playing?'Ⅱ Pause':paused?'▶ Resume':'▶ Replay'"
                )
                .replace(
                    "if(b.id==='play'&&playing){stop();render();return;}",
                    "if(b.id==='play'&&playing){stop();paused=true;render();return;}",
                )
                .replace(
                    "jump(key,0);\n   playing=setInterval",
                    "if(!paused)jump(key,0);paused=false;\n   playing=setInterval",
                )
                .replace(
                    "function jump(k,i,v=role){key=", "function jump(k,i,v=role){paused=false;key="
                )
            )
        if re.search(
            r"localhost|127\.0\.0\.1|[.]local-runtime|/Users/|/private/tmp|deskKey|desk\.json|api[_-]key|password=|<script[^>]* src=|fetch\s*\(|\btest fund\b|localhost|private hiring|interview prep|postgres(?:ql)?://",
            s,
            re.I,
        ):
            raise ValueError("Review disclosure in " + filename)
        Links().feed(s)
        files[filename] = s.encode()
    hosted.verify(files)
    files["_headers"] = (
        b"/*\n  X-Content-Type-Options: nosniff\n  Referrer-Policy: strict-origin-when-cross-origin\n  Content-Security-Policy: connect-src 'none'; object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'\n"
    )
    files["_redirects"] = (
        b"/saix /saix-full-replication 302\n/ideas /desk#ideas 302\n/portfolio-hedge /desk#friday 302\n"
    )
    with ZipFile(output / "SaiFi-Release.zip", "w", compression=ZIP_DEFLATED) as z:
        for name, body in files.items():
            assert Path(name).name == name and (
                name.endswith((".html", ".pdf", ".mp4")) or name in ["_headers", "_redirects"]
            )
            z.writestr(name, body)
    print("Release", len(files), "files")


if __name__ == "__main__":
    Path(sys.argv[1]).mkdir(parents=True,exist_ok=True)
    with psycopg.connect(host=str(PRIVATE), dbname="postgres", user="saix_reader") as db:
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        build(pack(db, sys.argv[1], sys.argv[2]), Path(sys.argv[1]))
