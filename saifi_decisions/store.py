from pathlib import Path
import json
import psycopg
from workstation.storage.postgres import PRIVATE
from workstation.storage.portfolio_audit import audit
from workstation.strategies import overlay_review as research
from . import policy as p

ROOT=Path(__file__).parent

def connect(name='postgres'):
    return psycopg.connect(host=str(PRIVATE),dbname=name,user='saix_owner',autocommit=True,connect_timeout=4)

def canonical(data):
    return json.dumps(data,default=str,allow_nan=False,sort_keys=True)

def record(db,ref,kind,data,purpose='Protection'):
    db.execute('INSERT INTO saifi_control.journal (ref,kind,purpose,evidence) VALUES (%s,%s,%s,%s::jsonb)',
               (ref,kind,purpose,canonical(data)))

def verified(db):
    report=audit(db)
    p.check(not report['breaks'],'Reconcile the ledger first')
    return {k:report[k] for k in ('bookings','cash_entries','fills')}

def definition():
    return json.loads(canonical(dict(master=p.MASTER,caps=p.CAP,targets=p.TARGET,purposes=p.PURPOSES,
            policies=p.POLICIES,retained='Keep core holdings and upside. No standalone bets or cross-portfolio funding.',
            band_pp=3,basket=p.BASKET,basket_limit_pct=65,overlay=['Protection'],shocks=p.SHOCK)))

def install():
    with connect() as fund,connect('saifi_paper_desk') as desk, fund.transaction(), desk.transaction():
        before=verified(fund)
        p.check(research.SHOCKS==p.SHOCK,'Recheck stress mappings')
        for db,name in ((desk,'desk'),(fund,'fund')):
            db.execute("SET LOCAL lock_timeout='3s'")
            for source in ('control',name):
                db.execute((ROOT/(source+'.sql')).read_text())
        rules=definition()
        ref='policy/'+p.VERSION
        old=fund.execute('select evidence from saifi_control.journal where ref=%s',(ref,)).fetchone()
        if old:
            p.check(old[0]==rules,'Version the policy before changing it')
        else:
            record(fund,ref,'mandate',rules,'Multi-Strategy')
        p.check(before==verified(fund),'Ledger changed')
        print(before,desk.execute('select count(*) from desk.posting').fetchone())
if __name__=='__main__':
    install()
