"""Integration check: run against a seeded local PostgreSQL book, always roll back.

PMS_TEST_PAPER_DB=1 python -m unittest workstation.accounting.trade_import_test
"""
import csv
from io import StringIO
import os
import unittest
from unittest.mock import patch

import psycopg

from .institutional import OPENING, book_opening, marks, publish_eod
from .trade_import import COLUMNS, SOURCE, import_csv, read_tickets
from ..storage.postgres import PRIVATE


def example(rows):
    stream = StringIO()
    writer = csv.writer(stream)
    writer.writerow(COLUMNS)
    writer.writerows(rows)
    stream.seek(0)
    return stream


class CsvValidation(unittest.TestCase):
    def test_fractional_and_zero(self):
        for qty in ("0", "-1.0", "3.5"):
            with self.subTest(qty=qty), self.assertRaisesRegex(ValueError, "whole shares"):
                read_tickets(example([("bad","2026-12-09","US Equities","MSFT",qty)]))


@unittest.skipUnless(os.getenv("PMS_TEST_PAPER_DB") == "1","Requires seeded private PostgreSQL and verified price history")
class InstitutionalImport(unittest.TestCase):
    def test_lifecycle_and_atomicity(self):
        with psycopg.connect(host=str(PRIVATE), dbname="postgres", user="saix_owner",autocommit=True) as db:
            count = lambda: db.execute("SELECT count(*) FROM paper_book.booking WHERE source=%s",(SOURCE,)).fetchone()[0]
            before = count()
            # The live book can have later non-equity fills or additional MSFT lots.
            # Give the importer a private, rolled-back copy of the original opening state.
            name = "Test — Institutional FIFO import"
            with (db.transaction(force_rollback=True),
                  patch("workstation.accounting.institutional.NAME", name),
                  patch("workstation.accounting.trade_import.NAME", name)):
                pid,aid,sleeves = book_opening(db)
                publish_eod(db,pid,aid,sleeves,OPENING)
                sid,day,iid,q,basis,starting_realized = db.execute("""SELECT s.sleeve_id,h.session,i.instrument_id,
                    h.quantity,h.basis,e.realized FROM paper_book.institutional_holding_eod h
                    JOIN paper_book.sleeve s USING(sleeve_id) JOIN paper_book.listed_instrument i USING(instrument_id)
                    JOIN paper_book.institutional_eod e USING(sleeve_id,session)
                    WHERE i.symbol='MSFT' AND s.name='US Equities' AND s.portfolio_id=%s
                    AND h.session=%s""",(pid,OPENING)).fetchone()
                original_qty = int(q)
                self.assertGreater(original_qty,10)
                px = marks(["MSFT"],day,day,db)[day]["MSFT"][0]
                row = lambda key,qty: ("rollback-test-"+key,day.isoformat(),"US Equities","MSFT",qty)
                run = lambda *rows: import_csv(db,example(rows))
                buy,partial = row("buy",2),row("partial",-10)
                a,b = run(buy,partial)
                self.assertEqual((a.price,b.price),(px,px))
                self.assertEqual((a.status,b.status),("booked","booked"))
                def daily():
                    return db.execute("""SELECT h.quantity,h.basis,e.realized FROM paper_book.institutional_eod e
                        LEFT JOIN paper_book.institutional_holding_eod h ON h.session=e.session
                        AND h.sleeve_id=e.sleeve_id AND h.instrument_id=%s WHERE e.sleeve_id=%s AND e.session=%s""",
                        (iid,sid,day)).fetchone()
                # The seed has one existing MSFT lot. Partial sale releases its
                # proportionate original basis, and leaves the new lot intact.
                released = basis*10/original_qty
                qty,basis_after,realized = daily()
                self.assertEqual(qty,original_qty-8)
                self.assertEqual(basis_after,basis-released+2*px+a.fee)
                self.assertEqual(realized-starting_realized,10*px-b.fee-released)
                x,y = run(buy,partial)
                self.assertEqual((x.booking_id,y.booking_id),(a.booking_id,b.booking_id))
                self.assertEqual((x.status,y.status),("already_booked","already_booked"))
                with self.assertRaisesRegex(ValueError,"Conflicting trade ID"):
                    run(row("buy",3))
                close = run(row("close",-int(qty)))[0]
                self.assertEqual(daily(),(None,None,realized+qty*px-close.fee-basis_after))
                with self.assertRaisesRegex(ValueError,"exceeds .* inventory"):
                    run(row("would-otherwise-book",1),row("oversell",-2))
                with self.assertRaisesRegex(ValueError,"Insufficient funded cash"):
                    run(row("overspend",100_000_000))
                with patch("workstation.accounting.trade_import.marks",return_value={}):
                    with self.assertRaisesRegex(ValueError,"Missing as-traded open"):
                        run(row("missing-mark",1))
                self.assertEqual(count(),before+3)
            self.assertEqual(count(),before)
