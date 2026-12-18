"""Portfolio-specific two-level allocations. Existing sleeve IDs remain stable."""
from pathlib import Path

from ..storage.migrations import apply_sql

INSTITUTIONAL = "Institutional Multi-Strategy"
RETAIL = "Prediction Markets Retail Trading"
ETF = "SAIX ETF Portfolio"
FX_PORTFOLIO = "USD/JPY Portfolio"
FX_HISTORY = "Historical Replay (Slipped Execution)"
FX_FORWARD = "Live Trading (5:05 PM New York Entry)"
CORES = ("Global Macro", "US Equities", "US Fixed Income")
# (strategy, sub-strategy, physical sleeve). Existing integrations book to the physical ID.
ALLOCATIONS = {
    INSTITUTIONAL: [(s, "Core", s) for s in CORES]
                   + [(s, "Hedge", s+" Hedge") for s in (*CORES, "Portfolio Overlay")],
    RETAIL: [("Event Trading", "Politics", "Retail"),
             ("Event Trading", "Sports", "Sports"),
             ("Event Trading", "Entertainment", "Entertainment"),
             ("Event Trading", "ShortExpiration", "ShortExpiration"),
             ("Perps", "Directional", "Perps"),
             ("Weather", "Chicago Temperature", "Chicago Temperature")],
    FX_PORTFOLIO: [(FX_HISTORY,"Replay","USD/JPY Historical"), (FX_FORWARD,"Forward Trial","USD/JPY Forward")],
    ETF: [("Index Tracking", "Replication", "replication")],
}


def ensure_hierarchy(db):
    """Install the catalog for portfolios that have been created on this workstation."""
    with db.transaction():
        apply_sql(db,Path(__file__).with_suffix(".sql"))
        for pid, name in db.execute("SELECT portfolio_id,name FROM paper_book.portfolio ORDER BY portfolio_id"):
            for parent, leaf, physical in ALLOCATIONS.get(name, ()):
                db.execute("""INSERT INTO paper_book.strategy(portfolio_id,name)
                    SELECT %s,%s WHERE NOT EXISTS (SELECT FROM paper_book.strategy WHERE portfolio_id=%s AND name=%s)
                    ON CONFLICT DO NOTHING""", (pid,parent,pid,parent))
                db.execute("""INSERT INTO paper_book.sleeve(portfolio_id,name)
                    SELECT %s,%s WHERE NOT EXISTS (SELECT FROM paper_book.sleeve WHERE portfolio_id=%s AND name=%s)
                    ON CONFLICT DO NOTHING""", (pid,physical,pid,physical))
                db.execute("""INSERT INTO paper_book.sub_strategy(sleeve_id,portfolio_id,strategy_id,name)
                    SELECT l.sleeve_id,l.portfolio_id,s.strategy_id,%s FROM paper_book.sleeve l
                    JOIN paper_book.strategy s USING(portfolio_id)
                    WHERE l.portfolio_id=%s AND l.name=%s AND s.name=%s ON CONFLICT DO NOTHING""",
                    (leaf,pid,physical,parent))
                saved = db.execute("""SELECT strategy,sub_strategy FROM paper_book.strategy_directory
                    WHERE portfolio_id=%s AND sleeve=%s""",(pid,physical)).fetchone()
                if saved != (parent,leaf):
                    raise ValueError(f"Conflicting strategy mapping for {name}/{physical}")


def retail_sleeve(db, portfolio_id, ticker, product="binary"):
    """Resolve known retail ticket families to a PM-approved allocation."""
    series = ticker.upper().split("-")[0]
    if product.lower() in {"perp","perps","perpetual"}:
        leaf = "Perps"
    else:
        try:
            leaf = {"KXPRESPERSON":"Retail","KXLUTNICKOUT":"Retail","KXOSCARPIC":"Entertainment",
                    "KXNCAAF":"Sports","KXBRENTD":"ShortExpiration","KXBRENTW":"ShortExpiration",
                    "KXGOLDD":"ShortExpiration","KXHIGHCHI":"Chicago Temperature",
                    "KXLOWTCHI":"Chicago Temperature"}[series]
        except KeyError as exc:
            raise ValueError(f"Choose a retail allocation for {series}") from exc
    row = db.execute("""SELECT sleeve_id FROM paper_book.strategy_directory
        WHERE portfolio_id=%s AND portfolio=%s AND sleeve=%s""",(portfolio_id,RETAIL,leaf)).fetchone()
    if not row:
        raise ValueError(f"Missing retail strategy mapping for {leaf}")
    return row[0]
