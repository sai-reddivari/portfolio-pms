"""Persist the institutional paper PM roster and its research decisions."""

from datetime import datetime, timezone
import json
from pathlib import Path

from psycopg.rows import dict_row, tuple_row
from psycopg.types.json import Jsonb

from ..accounting.strategy import CORES, INSTITUTIONAL


PORTFOLIO = INSTITUTIONAL
STATUS = "research only"
_DECISION_MODES = ("contemporaneous", "historical_replay")
_CORE_MANDATES = {
    "Global Macro": "Develop cross-country, currency and global macro theses for the listed core allocation.",
    "US Equities": "Develop US equity allocation and security views for the listed core allocation.",
    "US Fixed Income": "Develop duration, curve, credit and inflation views for the listed core allocation.",
}
_OVERLAY_MANDATES = {
    "Global Macro": "Evaluate contracts tied to macro releases, policy and international events.",
    "US Equities": "Evaluate contracts with plausible transmission to US equity exposures.",
    "US Fixed Income": "Evaluate contracts tied to US rates, inflation, policy and credit exposures.",
}


def _agent_key(strategy, role):
    return strategy.lower().replace(" ", "_") + "_" + role


def _required_text(value, name):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a nonempty string")
    return value


def _utc(value, name):
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value)
        except ValueError as exc:
            raise ValueError(f"{name} must be a timezone-aware timestamp") from exc
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise ValueError(f"{name} must be a timezone-aware timestamp")
    return value.astimezone(timezone.utc)


def _portfolio_id(cur):
    result = cur.execute("SELECT portfolio_id FROM paper_book.portfolio WHERE name = %s", (PORTFOLIO,)).fetchone()
    if result is None:
        raise ValueError(f"Set up the {PORTFOLIO} portfolio first")
    return result[0]


def install(db):
    """Install the research roster against existing portfolio and strategy IDs."""
    agents = [
        ("total_fund", "Total Fund PM", "total_fund_pm",
         "Form independent total-fund views, propose and review strategy risk budgets, and identify risks "
         "retained at the fund level after allocations and overlay recommendations."),
        ("head_of_overlay", "Head of Overlay", "head_of_overlay",
         "Review overlay analysts' event-contract research and distinguish cross-asset hedges, tactical "
         "exposures and event alpha. Assess aggregate cost, overlap, basis risk and residual exposure."),
    ]
    mandates = [
        ("Portfolio Overlay", "Cross-Asset Hedge", "head_of_overlay",
         "Assess event-contract protection for combined fund exposures, including payoff fit and residual loss."),
        ("Portfolio Overlay", "Tactical Exposure", "head_of_overlay",
         "Assess temporary directional event-contract exposures against their own risk and time horizon."),
        ("Portfolio Overlay", "Event Alpha", "head_of_overlay",
         "Assess fund-level event-contract pricing edges, independent of any claimed hedge benefit."),
    ]
    for strategy in CORES:
        core_key = _agent_key(strategy, "core")
        overlay_key = _agent_key(strategy, "overlay")
        agents.extend([
            (core_key, f"{strategy} Core PM", "core_pm",
             f"{_CORE_MANDATES[strategy]} State exposure, conviction and risk within the fund's allocation."),
            (overlay_key, f"{strategy} Overlay Analyst", "overlay_analyst",
             f"Research event contracts only. {_OVERLAY_MANDATES[strategy]} "
             "Assess hedges and event alpha separately, and present findings to the Head of Overlay."),
        ])
        mandates.extend([
            (strategy, "Core", core_key, _CORE_MANDATES[strategy]),
            (strategy, "Hedge", overlay_key,
             "Assess event-contract payoff against the core exposure, including basis risk, cost and residual loss."),
            (strategy, "Event Alpha", overlay_key,
             "Assess event-contract pricing edges and their standalone expected value and downside."),
        ])

    with db.transaction(), db.cursor(row_factory=tuple_row) as cur:
        cur.execute("SELECT pg_advisory_xact_lock(38041, 3)")
        pid = _portfolio_id(cur)
        strategy_ids = dict(cur.execute(
            "SELECT name, strategy_id FROM paper_book.strategy WHERE portfolio_id = %s", (pid,)
        ).fetchall())
        missing = set((*CORES, "Portfolio Overlay")) - strategy_ids.keys()
        if missing:
            raise ValueError(f"Missing institutional strategies: {', '.join(sorted(missing))}")
        cur.execute(Path(__file__).with_suffix(".sql").read_text(encoding="utf-8"))

        for key, name, role, remit in agents:
            cur.execute("""
                INSERT INTO paper_pm.agent (portfolio_id, agent_key, name, role, remit)
                VALUES (%s, %s, %s, %s, %s) ON CONFLICT DO NOTHING
            """, (pid, key, name, role, remit))
            saved = cur.execute("""
                SELECT name, role, remit FROM paper_pm.agent
                WHERE portfolio_id = %s AND agent_key = %s
            """, (pid, key)).fetchone()
            if saved != (name, role, remit):
                raise ValueError(f"Conflicting paper PM definition for {key}")

        for strategy, leaf, key, remit in mandates:
            sid = strategy_ids[strategy]
            cur.execute("""
                INSERT INTO paper_pm.mandate (portfolio_id, strategy_id, sub_strategy, agent_key, remit)
                VALUES (%s, %s, %s, %s, %s) ON CONFLICT DO NOTHING
            """, (pid, sid, leaf, key, remit))
            saved = cur.execute("""
                SELECT agent_key, remit FROM paper_pm.mandate
                WHERE portfolio_id = %s AND strategy_id = %s AND sub_strategy = %s
            """, (pid, sid, leaf)).fetchone()
            if saved != (key, remit):
                raise ValueError(f"Conflicting paper PM mandate for {strategy}/{leaf}")


def record(db, *, decision_id, agent_key, mode, decided_at, as_of_at, exposure_ref,
           exposure_as_of, price_ref, price_as_of, thesis, decision, strategy=None, sub_strategy=None):
    """Append a research decision, returning False for an identical retry.

    Use immutable exposure and price snapshot identifiers, with their source as-of timestamps.
    For a replay, decided_at is when the analysis took place and as_of_at is the simulated cutoff.
    A historical attribution may refer only to snapshots as of that cutoff or earlier.
    """
    for name, value in (("decision_id", decision_id), ("agent_key", agent_key),
                        ("exposure_ref", exposure_ref), ("price_ref", price_ref), ("thesis", thesis)):
        _required_text(value, name)
    if mode not in _DECISION_MODES:
        raise ValueError("mode must be contemporaneous or historical_replay")
    if (strategy is None) != (sub_strategy is None):
        raise ValueError("Specify strategy and sub_strategy together")
    if not isinstance(decision, dict) or not decision:
        raise ValueError("decision must be a nonempty JSON object")
    payload = Jsonb(decision, dumps=lambda value: json.dumps(value, allow_nan=False))

    decided_at = _utc(decided_at, "decided_at")
    as_of_at = _utc(as_of_at, "as_of_at")
    exposure_as_of = _utc(exposure_as_of, "exposure_as_of")
    price_as_of = _utc(price_as_of, "price_as_of")
    if max(exposure_as_of, price_as_of) > as_of_at:
        raise ValueError("Snapshot timestamps must be at or before as_of_at")
    if as_of_at > decided_at or (mode == "historical_replay" and as_of_at == decided_at):
        raise ValueError("A replay cutoff must precede decided_at and a contemporaneous cutoff may equal it")

    with db.transaction(), db.cursor(row_factory=tuple_row) as cur:
        pid = _portfolio_id(cur)
        role = cur.execute("""
            SELECT role FROM paper_pm.agent WHERE portfolio_id = %s AND agent_key = %s
        """, (pid, agent_key)).fetchone()
        if role is None:
            raise ValueError(f"Unknown paper PM {agent_key}")
        sid = None
        if strategy is not None:
            mandate = cur.execute("""
                SELECT s.strategy_id FROM paper_pm.mandate m
                JOIN paper_book.strategy s USING (portfolio_id, strategy_id)
                WHERE m.portfolio_id = %s AND m.agent_key = %s AND s.name = %s AND m.sub_strategy = %s
            """, (pid, agent_key, strategy, sub_strategy)).fetchone()
            if mandate is None:
                raise ValueError(f"{agent_key} has no mandate for {strategy}/{sub_strategy}")
            sid = mandate[0]
        elif role[0] in ("core_pm", "overlay_analyst"):
            raise ValueError(f"Specify a strategy and sub_strategy for {agent_key}")

        details = (agent_key, sid, sub_strategy, mode, decided_at, as_of_at,
                   exposure_ref, exposure_as_of, price_ref, price_as_of, thesis)
        inserted = cur.execute("""
            INSERT INTO paper_pm.decision (portfolio_id, decision_id, agent_key, strategy_id, sub_strategy,
                mode, decided_at, as_of_at, exposure_ref, exposure_as_of, price_ref, price_as_of, thesis, decision)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (portfolio_id, decision_id) DO NOTHING
            RETURNING decision_id
        """, (pid, decision_id, *details, payload)).fetchone()
        if inserted:
            return True
        saved = cur.execute("""
            SELECT agent_key, strategy_id, sub_strategy, mode, decided_at, as_of_at,
                   exposure_ref, exposure_as_of, price_ref, price_as_of, thesis, decision = %s
            FROM paper_pm.decision WHERE portfolio_id = %s AND decision_id = %s
        """, (payload, pid, decision_id)).fetchone()
        if saved != (*details, True):
            raise ValueError(f"Conflicting paper PM decision {decision_id}")
        return False


def report(db):
    """Return JSON-compatible mandates and the latest decisions for the two modes."""
    with db.cursor(row_factory=dict_row) as cur:
        agents = cur.execute("""
            SELECT portfolio_id, agent_key, name, role, remit
            FROM paper_pm.agent ORDER BY name, agent_key
        """).fetchall()
        result = {"portfolio": PORTFOLIO, "portfolio_id": None, "status": STATUS, "agents": agents}
        if not agents:
            return result

        pid = agents[0]["portfolio_id"]
        result["portfolio_id"] = pid
        by_key = {}
        for agent in agents:
            by_key[agent["agent_key"]] = agent
            agent.update(mandates=[], latest_contemporaneous=None, latest_historical_replay=None)

        for row in cur.execute("""
            SELECT agent_key, strategy, sub_strategy, remit
            FROM paper_pm.mandate_directory WHERE portfolio_id = %s
            ORDER BY strategy, sub_strategy
        """, (pid,)):
            by_key[row.pop("agent_key")]["mandates"].append(row)

        for row in cur.execute("""
            SELECT DISTINCT ON (agent_key, mode) decision_id, agent_key, strategy, sub_strategy, mode,
                   decided_at, as_of_at, exposure_ref, exposure_as_of, price_ref, price_as_of,
                   thesis, decision, recorded_at
            FROM paper_pm.decision_log WHERE portfolio_id = %s
            ORDER BY agent_key, mode, decided_at DESC, recorded_at DESC, decision_id DESC
        """, (pid,)):
            for field in ("decided_at", "as_of_at", "exposure_as_of", "price_as_of", "recorded_at"):
                row[field] = row[field].astimezone(timezone.utc).isoformat()
            by_key[row["agent_key"]]["latest_" + row["mode"]] = row
    return result
