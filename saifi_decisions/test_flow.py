"""Run against the private test restore only. All database changes roll back."""
from contextlib import closing
from unittest.mock import patch
import unittest,sqlite3,tempfile
from pathlib import Path
from .review import *
from .orders import block,resize,decide,attribution
from .store import ROOT,definition

class Tests(unittest.TestCase):
    def test_budget(self):
        i=dict(price='.20',target_loss=150000,depth=200000)
        sizes=p.compare(i,0,0,500000)
        self.assertEqual(len(set(v['qty'] for v in sizes.values())),4)
        for name,(year,cap,limit) in p.POLICIES.items():
            self.assertLessEqual(sizes[name]['cost'],cap)
            self.assertEqual(p.compare(i,year,0,500000)[name]['qty'],0)
            self.assertEqual(p.compare(i,0,limit,500000)[name]['qty'],0)
        self.assertEqual(p.compare(dict(i,depth='11.7'),0,0,500000)['Conservative']['qty'],11)

    def test_book(self):
        with connect('saifi_control_test_v1') as db,tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(db.info.dbname,'saifi_control_test_v1')
            with db.transaction(force_rollback=True):
                db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
                for source in ('control','fund'):
                    db.execute((ROOT/(source+'.sql')).read_text())
                counts=verified(db)
                record(db,'policy/'+p.VERSION,'mandate',definition())
                now=clock()
                today=now.astimezone(r.NEW_YORK).date().isoformat()
                book=r.exposures(db)
                db.execute("""INSERT INTO paper_book.institutional_eod
                  SELECT sleeve_id,%s,cash,receivable,market_value,nav,pnl,realized,unrealized,income
                  FROM paper_book.institutional_eod WHERE session=%s ON CONFLICT DO NOTHING""",(today,book['session']))
                db.execute("INSERT INTO paper_book.institutional_holding_eod SELECT sleeve_id,%s,instrument_id,quantity,basis,close,market_value,pnl FROM paper_book.institutional_holding_eod WHERE session=%s ON CONFLICT DO NOTHING",(today,book["session"]))
                db.execute("INSERT INTO paper_book.position_performance_eod SELECT portfolio_id,account_id,sleeve_id,instrument_id,%s,quantity,basis,close,market_value,realized_pnl,unrealized_pnl,accrued_dividend,paid_dividend,itd_pnl,daily_pnl,mtd_pnl FROM paper_book.position_performance_eod WHERE session=%s ON CONFLICT DO NOTHING",(today,book["session"]))
                from workstation.storage import ledger_stream
                ledger_stream.capture(db)

                book['session']=today
                from workstation.strategies.overlay_review_test import OverlayTest
                fixture=OverlayTest()
                fixture.setUp()
                market=fixture.m
                close=fixture.close
                market.update(title='Synthetic WTI settlement',ticker='KXWTI-ROLL-T79.49',
                    event_ticker='KXWTI-ROLL',floor_strike=79.49,
                    rules_primary=f'If the daily settlement price for WTI crude oil(February 2027 contract) on {close:%B} {close.day}, {close.year} is above 79.49 USD/Bbl, then the market resolves to Yes.')
                ev=dict(fixture.e,series_ticker='KXWTI',yes_bid=['.80','500'])
                def discovery(series,outcome,terms):
                    return (market if series=='KXWTI' else None),1
                with patch.object(r,'select_chain',side_effect=discovery),patch.object(r,'capture',return_value=ev):
                    saved=run(db,'mock')
                    self.assertEqual(saved,run(db,'mock'))
                self.assertTrue(save_note(db,'mock','A research opinion only.'))
                self.assertFalse(save_note(db,'mock','Duplicate opinion.'))
                self.assertEqual(len(saved['candidates']),1,saved['skipped'])
                c=saved['candidates'][0]
                self.assertTrue(block(saved,c,now+timedelta(days=1)))
                with self.assertRaises(ValueError):resize(c,501)
                saved.update(ref='run/test',candidates=[c,c])
                record(db,'run/test','research',saved)
                decide(db,'test/1',0,'reject')
                self.assertEqual(verified(db),counts)
                with self.assertRaises(ValueError):decide(db,'test/1',100,'approve')
                target=Path(tmp)/'isolated.sqlite'
                with closing(sqlite3.connect(f'file:{r.DATABASE}?mode=ro',uri=True)) as source,closing(sqlite3.connect(target)) as dest:
                    source.backup(dest)
                def proof(_):
                    return dict(c['evidence'],observed_at=clock().isoformat())
                with patch.object(r,'DATABASE',target),patch.object(r,'capture',side_effect=proof):
                    with patch.object(r,'capture',return_value=c['evidence']),self.assertRaises(ValueError):
                        decide(db,'test/0',100,'approve')
                    self.assertEqual(verified(db),counts)
                    result=decide(db,'test/0',100,'approve')
                    self.assertIn('reconciled',result)
                    self.assertEqual(attribution(db)[0][3],D('21.12'))
                    self.assertEqual(verified(db)['fills'],counts['fills']+1)
                    with self.assertRaises(ValueError):decide(db,'test/0',100,'approve')
            self.assertEqual(verified(db),counts)
