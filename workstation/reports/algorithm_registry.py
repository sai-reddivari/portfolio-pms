"""Publish the workstation's versioned paper policies and their eligible sleeves."""
from pathlib import Path

from ..storage.migrations import apply_sql


POLICIES = (
    ("saix-replication-v1","Benchmark Rebalancing","Replicate the ten-stock SAIX reference basket.",
     "Review after the close on flows, a 10 bp single-name gap or 25 bp of investable cash.",
     "Book whole-share fills under the declared replay timing. The cash-first policy runs as a comparison.",
     "SAIX ETF Portfolio","Index Tracking","replication"),
    ("usdjpy-forward-v1","USD/JPY Upside Signal","Run a prospective long-or-flat paper trial.",
     "Use the frozen daily score at 5:05 p.m. New York time. An eligible score of at least 0.34184247875202556 qualifies.",
     "Seek a size-qualified ask through 5:10 p.m. and a bid at the next eligible 5 p.m. close. Forward quote capture awaits activation.",
     "USD/JPY Portfolio","Live Trading (5:05 PM New York Entry)","USD/JPY Forward"),
    ("usdjpy-replay-v1","USD/JPY Historical Replay","Measure a delayed-entry version of the signal on the reserved year.",
     "Apply the frozen score cutoff, one fully funded USD 1,000 position and an exit-day cooldown.",
     "Use the next Tokyo fixing and New York close with an assumed spread and commission.",
     "USD/JPY Portfolio","Historical Replay (Slipped Execution)","USD/JPY Historical"),
)


def publish(db):
    with db.transaction():
        apply_sql(db,Path(__file__).parents[1]/"storage"/"algorithms.sql")
        for key,name,purpose,rule,execution,portfolio,strategy,sleeve in POLICIES:
            db.execute("""INSERT INTO paper_book.algorithm VALUES(%s,%s,%s,%s,%s)
                ON CONFLICT(key) DO UPDATE SET name=excluded.name,purpose=excluded.purpose,
                decision_rule=excluded.decision_rule,execution=excluded.execution""",
                (key,name,purpose,rule,execution))
            db.execute("""INSERT INTO paper_book.algorithm_assignment
                SELECT %s,portfolio_id,strategy_id,sleeve_id FROM paper_book.strategy_directory
                WHERE portfolio=%s AND strategy=%s AND sleeve=%s ON CONFLICT DO NOTHING""",
                (key,portfolio,strategy,sleeve))

