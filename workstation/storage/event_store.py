"""Persist normalized events, current state and replay checkpoints in PostgreSQL."""

from datetime import date, datetime, timezone
from hashlib import sha256
import json
from pathlib import Path

from psycopg.rows import dict_row, tuple_row
from psycopg.types.json import Jsonb


_SQL = Path(__file__).with_suffix(".sql")

_ADVANCE_PROJECTION = """
    INSERT INTO paper_stream.projection AS current
        (source, kind, entity_key, session, event_seq)
    SELECT source, kind, entity_key, session, seq
      FROM paper_stream.event WHERE seq = %s
    ON CONFLICT (source, kind, entity_key, session) DO UPDATE
      SET event_seq = EXCLUDED.event_seq
      WHERE (SELECT (effective_at, received_at, seq)
               FROM paper_stream.event WHERE seq = EXCLUDED.event_seq)
          > (SELECT (effective_at, received_at, seq)
               FROM paper_stream.event WHERE seq = current.event_seq)
"""


def install(db):
    """Install the event store and grant read access to the existing reporting role."""
    with db.transaction():
        db.execute("SELECT pg_advisory_xact_lock(38041, 2)")
        db.execute(_SQL.read_text(encoding="utf-8"))


def _lock_writer(cursor):
    # Updating the row makes a concurrent writer with an older repeatable-read
    # snapshot fail with a serialization error instead of publishing stale state.
    updated = cursor.execute("UPDATE paper_stream.writer_lock SET singleton = true")
    if updated.rowcount != 1:
        raise RuntimeError("paper_stream writer lock row is missing")


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _timestamp(value, field):
    if not isinstance(value, str):
        raise ValueError(f"{field} must be a timezone-aware ISO timestamp")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"{field} must be a timezone-aware ISO timestamp") from exc
    if parsed.utcoffset() is None:
        raise ValueError(f"{field} must be a timezone-aware ISO timestamp")
    return parsed.astimezone(timezone.utc)


def _iso_timestamp(value):
    return value.astimezone(timezone.utc).isoformat() if value is not None else None


def _normalize(event):
    source, kind, key = (event[field] for field in ("source", "kind", "key"))
    for field, value in (("source", source), ("kind", kind), ("key", key)):
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{field} must be a nonempty string")

    event_at = event.get("event_at")
    if event_at is not None:
        event_at = _timestamp(event_at, "event_at")
    received_at = _timestamp(event["received_at"], "received_at")

    session = event["session"]
    try:
        parsed_session = date.fromisoformat(session)
    except (TypeError, ValueError) as exc:
        raise ValueError("session must be a YYYY-MM-DD date") from exc
    if session != parsed_session.isoformat():
        raise ValueError("session must be a YYYY-MM-DD date")

    payload = event["payload"]
    if not isinstance(payload, dict):
        raise ValueError("payload must be a JSON object")
    source_id = event.get("source_id")
    if source_id is None:
        identity = [source, kind, key, session, _iso_timestamp(event_at),
                    _iso_timestamp(received_at), payload]
        source_id = "sha256:" + sha256(_json(identity).encode("utf-8")).hexdigest()
    elif not isinstance(source_id, str) or not source_id.strip():
        raise ValueError("source_id must be a nonempty string")

    return source, source_id, kind, key, parsed_session, event_at, received_at, Jsonb(payload, dumps=_json)


def ingest(db, events):
    """Append a batch and advance its projections atomically. Return the new event count."""
    count = 0
    with db.transaction(), db.cursor(row_factory=tuple_row) as cursor:
        _lock_writer(cursor)
        for event in events:
            source, source_id, kind, key, session, event_at, received_at, payload = _normalize(event)
            row = cursor.execute("""
                INSERT INTO paper_stream.event
                    (source, source_id, kind, entity_key, session, event_at, received_at, payload)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (source, source_id) DO NOTHING
                RETURNING seq
            """, (source, source_id, kind, key, session, event_at, received_at, payload)).fetchone()
            if row is None:
                # Repeat observations preserve the original receipt and sequence.
                matches, = cursor.execute("""
                    SELECT ROW(kind, entity_key, session, event_at, payload)
                        IS NOT DISTINCT FROM ROW(%s::text, %s::text, %s::date, %s::timestamptz, %s::jsonb)
                    FROM paper_stream.event WHERE source = %s AND source_id = %s
                """, (kind, key, session, event_at, payload, source, source_id)).fetchone()
                if not matches:
                    raise ValueError(f"conflicting event for source {source!r} and source_id {source_id!r}")
                continue
            cursor.execute(_ADVANCE_PROJECTION, row)
            count += 1
    return count


def checkpoint(db):
    """Capture the latest state from the event log in an immutable snapshot. Return its ID."""
    with db.transaction(), db.cursor(row_factory=tuple_row) as cursor:
        _lock_writer(cursor)
        snapshot_id, = cursor.execute("""
            INSERT INTO paper_stream.snapshot (watermark, event_seqs)
            SELECT (SELECT coalesce(max(seq), 0) FROM paper_stream.event),
                   ARRAY(
                       SELECT DISTINCT ON (source, kind, entity_key, session) seq
                       FROM paper_stream.event
                       ORDER BY source, kind, entity_key, session, effective_at DESC, received_at DESC, seq DESC
                   )
            RETURNING snapshot_id
        """).fetchone()
    return snapshot_id


def restore(db):
    """Rebuild the projection from the last snapshot and subsequent events. Return the replay watermark."""
    with db.transaction(), db.cursor(row_factory=tuple_row) as cursor:
        _lock_writer(cursor)
        saved = cursor.execute("""
            SELECT watermark, event_seqs FROM paper_stream.snapshot ORDER BY snapshot_id DESC LIMIT 1
        """).fetchone()
        watermark, event_seqs = saved if saved is not None else (0, [])
        cursor.execute("DELETE FROM paper_stream.projection")
        cursor.execute("""
            WITH candidates AS (
                SELECT source, kind, entity_key, session, seq, effective_at, received_at
                  FROM paper_stream.event JOIN unnest(%s::bigint[]) AS seeds(seed_seq) ON seq = seed_seq
                UNION ALL
                SELECT source, kind, entity_key, session, seq, effective_at, received_at
                  FROM paper_stream.event WHERE seq > %s
            )
            INSERT INTO paper_stream.projection (source, kind, entity_key, session, event_seq)
            SELECT DISTINCT ON (source, kind, entity_key, session) source, kind, entity_key, session, seq
            FROM candidates
            ORDER BY source, kind, entity_key, session, effective_at DESC, received_at DESC, seq DESC
        """, (event_seqs, watermark))
        replayed_watermark, = cursor.execute("""
            SELECT coalesce(max(seq), 0) FROM paper_stream.event
        """).fetchone()
    return replayed_watermark


def reconcile(db):
    """Independently derive the expected projection in SQL and report missing or stale state."""
    with db.transaction(), db.cursor(row_factory=dict_row) as cursor:
        rows = cursor.execute("""
            WITH ranked AS (
                SELECT source, kind, entity_key, session, seq,
                    row_number() OVER (
                        PARTITION BY source, kind, entity_key, session
                        ORDER BY coalesce(event_at, received_at) DESC, received_at DESC, seq DESC
                    ) AS position
                FROM paper_stream.event
            ), expected AS (
                SELECT source, kind, entity_key, session, seq FROM ranked WHERE position = 1
            )
            SELECT source, kind, entity_key AS key, session, expected.seq AS expected_seq,
                   projection.event_seq AS actual_seq
            FROM expected FULL JOIN paper_stream.projection USING (source, kind, entity_key, session)
            WHERE expected.seq IS DISTINCT FROM projection.event_seq
            ORDER BY source, kind, key, session
        """).fetchall()
    for row in rows:
        row["session"] = row["session"].isoformat()
    return rows


def current(db, *, sources=None):
    """Return the latest normalized event for each source, kind, key and session."""
    with db.transaction(), db.cursor(row_factory=dict_row) as cursor:
        rows = cursor.execute("""
            SELECT e.source, e.kind, e.entity_key AS key, e.session, e.source_id, e.seq,
                   e.event_at, e.received_at, e.recorded_at, e.payload
            FROM paper_stream.projection p JOIN paper_stream.event e ON e.seq = p.event_seq
            WHERE %s::text[] IS NULL OR e.source = ANY(%s::text[])
            ORDER BY e.source, e.kind, e.entity_key, e.session
        """, (sources, sources)).fetchall()
    for row in rows:
        row["session"] = row["session"].isoformat()
        for field in ("event_at", "received_at", "recorded_at"):
            row[field] = _iso_timestamp(row[field])
    return rows
