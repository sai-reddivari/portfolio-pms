"""PostgreSQL regressions run inside a rollback-only transaction in a scratch database."""

import json
import os
import unittest

import psycopg
from psycopg.errors import ObjectNotInPrerequisiteState

from . import event_store


def event(source_id="first", **changes):
    return {
        "source": "feed",
        "source_id": source_id,
        "kind": "quote",
        "key": "XYZ",
        "session": "2026-12-16",
        "event_at": "2026-12-16T15:00:00Z",
        "received_at": "2026-12-16T15:01:00Z",
        "payload": {"price": 110},
        **changes,
    }


class EventStoreTest(unittest.TestCase):
    def setUp(self):
        dsn = os.getenv("SAIFI_EVENT_STORE_TEST_DSN")
        if not dsn:
            self.skipTest("Set SAIFI_EVENT_STORE_TEST_DSN to a writable scratch PostgreSQL database")
        self.db = psycopg.connect(dsn, connect_timeout=3)
        self.addCleanup(self.db.close)
        self.addCleanup(self.db.rollback)
        self.db.execute("SET LOCAL lock_timeout = '5s'")
        if self.db.execute("SELECT to_regnamespace('paper_stream')").fetchone()[0] is not None:
            self.fail("Use a scratch database without a paper_stream schema")
        if self.db.execute("SELECT 1 FROM pg_roles WHERE rolname = 'saix_reader'").fetchone() is None:
            self.db.execute("CREATE ROLE saix_reader")
        event_store.install(self.db)

    def test_out_of_order_and_tiebreaks(self):
        late_stale = event("stale", event_at="2026-12-16T14:59:00Z", received_at="2026-12-16T16:00:00Z")
        later_receipt = event("later-receipt", received_at="2026-12-16T15:02:00Z")
        same_time = event("same-time", received_at="2026-12-16T10:02:00-05:00")
        initial = event()
        self.assertEqual(event_store.ingest(self.db, [initial, late_stale]), 2)
        self.assertEqual(event_store.current(self.db)[0]["source_id"], "first")
        self.assertEqual(event_store.ingest(self.db, [later_receipt, same_time]), 2)
        self.assertEqual(event_store.current(self.db)[0]["source_id"], "same-time")

        missing_event_time = event("receipt-time", event_at=None, received_at="2026-12-16T15:03:00Z")
        other_session = event("other-session", session="2026-12-15")
        other_kind = event("other-kind", kind="bar")
        other_key = event("other-key", key="ABC")
        other_source = event("receipt-time", source="alternate")
        self.assertEqual(
            event_store.ingest(self.db, [missing_event_time, other_session, other_kind, other_key, other_source]), 5
        )
        current = event_store.current(self.db)
        self.assertEqual(len(current), 5)
        winner = next(row for row in current if row["source"] == "feed" and row["source_id"] == "receipt-time")
        self.assertIsNone(winner["event_at"])
        self.assertEqual(winner["received_at"], "2026-12-16T15:03:00+00:00")
        self.assertIsInstance(winner["seq"], int)
        self.assertIsInstance(winner["recorded_at"], str)
        json.dumps(current)
        self.assertEqual(event_store.reconcile(self.db), [])

    def test_duplicates_and_conflicts(self):
        original = event()
        self.assertEqual(event_store.ingest(self.db, [original, original]), 1)
        repeat = event(received_at="2026-12-16T16:00:00Z")
        self.assertEqual(event_store.ingest(self.db, [repeat]), 0)
        self.assertEqual(event_store.current(self.db)[0]["received_at"], "2026-12-16T15:01:00+00:00")
        with self.assertRaisesRegex(ValueError, "conflicting event"):
            event_store.ingest(self.db, [event("new", key="ABC"), event(payload={"price": 999})])
        self.assertEqual(self.db.execute("SELECT count(*) FROM paper_stream.event").fetchone(), (1,))
        self.assertEqual(event_store.reconcile(self.db), [])

        generated = event(None, key="NO-ID", payload={"foo": 1, "bar": 2})
        canonical_repeat = event(None, key="NO-ID", payload={"bar": 2, "foo": 1},
                                 received_at="2026-12-16T10:01:00-05:00")
        later_observation = event(None, key="NO-ID", payload={"foo": 1, "bar": 2},
                                  received_at="2026-12-16T15:02:00Z")
        self.assertEqual(event_store.ingest(self.db, [generated, canonical_repeat, later_observation]), 2)
        self.assertEqual(self.db.execute("SELECT count(*) FROM paper_stream.event").fetchone(), (3,))
        self.assertTrue(event_store.current(self.db)[0]["source_id"].startswith("sha256:"))

    def test_batch_and_outer_transaction_rollback(self):
        with self.assertRaisesRegex(ValueError, "timezone-aware"):
            event_store.ingest(self.db, [event(), event("invalid", event_at="2026-12-16T15:00:00")])
        self.assertEqual(self.db.execute("SELECT count(*) FROM paper_stream.event").fetchone(), (0,))
        self.assertEqual(event_store.current(self.db), [])

        with self.assertRaisesRegex(RuntimeError, "abort"):
            with self.db.transaction():
                event_store.ingest(self.db, [event()])
                event_store.checkpoint(self.db)
                raise RuntimeError("abort")
        self.assertEqual(event_store.current(self.db), [])
        self.assertEqual(self.db.execute("SELECT count(*) FROM paper_stream.event").fetchone(), (0,))
        self.assertEqual(self.db.execute("SELECT count(*) FROM paper_stream.snapshot").fetchone(), (0,))

    def test_reconcile_detects_corruption_and_full_replay_repairs_it(self):
        later = event("later", event_at="2026-12-16T16:00:00Z")
        other = event("other", key="ABC")
        event_store.ingest(self.db, [event(), later, other])
        expected = event_store.current(self.db)
        self.db.execute("""
            UPDATE paper_stream.projection SET event_seq = (
                SELECT seq FROM paper_stream.event WHERE source_id = 'first'
            ) WHERE entity_key = 'XYZ'
        """)
        self.db.execute("DELETE FROM paper_stream.projection WHERE entity_key = 'ABC'")
        missing, stale = event_store.reconcile(self.db)
        self.assertEqual((missing["key"], missing["actual_seq"]), ("ABC", None))
        self.assertEqual(stale["key"], "XYZ")
        self.assertLess(stale["actual_seq"], stale["expected_seq"])
        json.dumps([missing, stale])
        self.assertEqual(event_store.restore(self.db), max(row["seq"] for row in expected))
        self.assertEqual(event_store.current(self.db), expected)
        self.assertEqual(event_store.reconcile(self.db), [])

    def test_snapshot_watermark_late_events_and_immutable_history(self):
        empty_snapshot = event_store.checkpoint(self.db)
        event_store.ingest(self.db, [event(), event("untouched", key="UNCHANGED")])
        snapshot = event_store.checkpoint(self.db)
        self.assertGreater(snapshot, empty_snapshot)
        before = event_store.current(self.db)
        watermark, snapshot_seqs = self.db.execute("""
            SELECT watermark, event_seqs FROM paper_stream.snapshot WHERE snapshot_id = %s
        """, (snapshot,)).fetchone()
        self.assertEqual(watermark, max(row["seq"] for row in before))
        self.assertEqual(set(snapshot_seqs), {row["seq"] for row in before})

        late_stale = event("stale", event_at="2026-12-16T14:59:00Z", received_at="2026-12-16T17:00:00Z")
        newer = event("newer", key="ABC", event_at="2026-12-16T16:00:00Z")
        event_store.ingest(self.db, [late_stale, newer])
        expected = event_store.current(self.db)
        self.db.execute("DELETE FROM paper_stream.projection")
        self.assertEqual(len(event_store.reconcile(self.db)), 3)
        self.assertGreater(event_store.restore(self.db), watermark)
        self.assertEqual(event_store.current(self.db), expected)
        self.assertEqual(event_store.reconcile(self.db), [])
        self.assertEqual(self.db.execute("""
            SELECT watermark, event_seqs FROM paper_stream.snapshot WHERE snapshot_id = %s
        """, (snapshot,)).fetchone(), (watermark, snapshot_seqs))

        with self.assertRaises(ObjectNotInPrerequisiteState), self.db.transaction():
            self.db.execute("UPDATE paper_stream.snapshot SET watermark = 0")
        with self.assertRaises(ObjectNotInPrerequisiteState), self.db.transaction():
            self.db.execute("DELETE FROM paper_stream.event")
        privileges = self.db.execute("""
            SELECT has_schema_privilege('saix_reader', 'paper_stream', 'USAGE'),
                   has_table_privilege('saix_reader', 'paper_stream.event', 'SELECT'),
                   has_table_privilege('saix_reader', 'paper_stream.projection', 'SELECT'),
                   has_table_privilege('saix_reader', 'paper_stream.snapshot', 'SELECT'),
                   has_table_privilege('saix_reader', 'paper_stream.event', 'INSERT')
        """).fetchone()
        self.assertEqual(privileges, (True, True, True, True, False))
