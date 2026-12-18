"""Local paper research only. No order action on the scheduled entry point."""
from datetime import datetime, UTC, timedelta
from decimal import Decimal as D
import json, sys, uuid
from .store import definition, connect, record, canonical, verified, research as r
from . import policy as p

def clock():
    return datetime.now(UTC)

def balances(db,book):
    cash=dict(db.execute("""SELECT d.strategy,e.cash FROM paper_book.institutional_eod e
       JOIN paper_book.strategy_directory d USING(sleeve_id) WHERE d.portfolio=%s AND
       d.sub_strategy='Core' AND e.session=%s""",(r.INSTITUTIONAL,book['session'])))
    spent=db.execute("""SELECT coalesce(sum(f.price*f.quantity+f.fee),0)
        FROM paper_book.binary_fill f JOIN paper_book.booking b USING(booking_id)
        JOIN paper_book.portfolio p USING(portfolio_id) WHERE p.name=%s AND f.action='BUY'
        AND b.event_date>=date_trunc('year',%s::date)""",(r.INSTITUTIONAL,book['session'])).fetchone()[0]
    return spent,sum((D(str(h['cost'])) for h in book['hedges']),D(0)),cash

def snapshot(db):
    proof=verified(db)
    book=r.exposures(db)
    day=datetime.fromisoformat(book['session']).date()
    age=(clock().astimezone(r.NEW_YORK).date()-day).days
    p.check(age>=0,'Future book')
    mapping=p.assess(book['sleeves'])
    policy=db.execute('SELECT evidence FROM saifi_control.journal WHERE ref=%s',('policy/'+p.VERSION,)).fetchone()
    p.check(policy and policy[0]==definition() and r.SHOCKS==p.SHOCK,'Mandate version mismatch')
    return book, mapping, balances(db,book), proof

def run(db,slot):
    ref='run/'+slot
    with db.transaction():
        if db.execute('SHOW transaction_isolation').fetchone()[0] != 'repeatable read':
            db.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ')
        if db.execute("select 1 from saifi_control.journal where ref=%s",(ref,)).fetchone():
            return load(db,ref)
        book,risk,(spent,active,cash),counts=snapshot(db)
    result=dict(ref=ref,session=book['session'],started=clock().isoformat(),book=book,risk=risk,
                counts=counts,spent=spent,outstanding=active,cash=cash,candidates=[],skipped=[])
    age=(clock().astimezone(r.NEW_YORK).date()-datetime.fromisoformat(book['session']).date()).days
    for spec in r.SCREENS:
        if age>1:
            result['skipped'].append('Refresh the listed book before screening contracts.')
            break
        try:
            idea,proof,count=r.screen(spec,book)
            if not idea:
                result['skipped'].append(f'{spec[2]} · no match in {count} markets')
                continue
            p.check(D(str(proof['fee_multiplier']))==1,'Nonstandard fee')
            sleeve=idea['sleeve']
            cases=p.compare(idea,spent,active,cash[sleeve])
            baseline=p.stress(risk,idea['focus']=='GLD')
            p.check(abs(baseline[sleeve]-D(str(idea['stress'])))<=D('.01'),'Stress mismatch')
            result['candidates'].append(dict(idea=idea,evidence=proof,cases=cases,baseline=baseline))
        except Exception as e:
            result['skipped'].append(spec[2]+' · '+(str(e)[:120] if isinstance(e,ValueError) else type(e).__name__))
    result['finished']=clock().isoformat()
    with db.transaction():
        db.execute('SELECT pg_advisory_xact_lock(38041,1)')
        p.check(canonical(r.exposures(db))==canonical(book) and verified(db)==counts,'Portfolio changed during research')
        record(db,ref,'research',result)
    return load(db,ref)

def load(db,ref):
    row=db.execute('SELECT evidence FROM saifi_control.journal WHERE ref=%s',(ref,)).fetchone()
    p.check(row,'Missing record')
    return row[0]

def digest(result):
    return dict(run=result['ref'],session=result['session'],counts=result['counts'],
        available=result['cash'],outstanding=result['outstanding'],shared_exposures=result['risk']['groups'],
        retained='Core exposures, no tactical or independent alpha authority',
        review=[x for x in result['risk']['limits'] if D(x['excess'])>0],skipped=result['skipped'],
        opportunities=[dict(ticker=c['idea']['ticker'],why=c['idea']['thesis'],trial_limits_and_risk=c['idea']['reason'],
            target_loss=c['idea']['target_loss'],overlap=c['idea']['overlap'],spread=c['idea']['spread'],
            conservative=c['cases']['Conservative'],outcome=c['idea']['outcome'],observed=c['idea']['observed_at'],
            offset=[str(c['cases'][name]['pays']) for name in p.POLICIES]) for c in result['candidates']])

def scheduled():
    now=clock().astimezone(r.NEW_YORK)
    p.check(now.hour in (10,13,16) and 15<=now.minute<45,'Outside scheduled window')
    return now.strftime('%Y-%m-%d-%H')

def save_note(db,slot,text):
    p.check(load(db,'run/'+slot)['ref']=='run/'+slot,'No run')
    p.check(10<=len(text)<=2500,'Invalid note length')
    with db.transaction():
        db.execute('SELECT pg_advisory_xact_lock(38041,1)')
        if db.execute('SELECT 1 FROM saifi_control.journal WHERE ref=%s',('note/'+slot,)).fetchone():
            return False
        record(db,'note/'+slot,'AI assessment',dict(run='run/'+slot,text=text))
        return True

if __name__=='__main__':
    with connect() as db:
        cmd=sys.argv[1]
        if cmd=='note':
            print('Saved' if save_note(db,scheduled(),sys.stdin.read().strip()) else 'Note already exists')
        else:
            p.check(cmd in ('scheduled','review'),'Research commands only')
            slot=scheduled() if cmd=='scheduled' else uuid.uuid4().hex
            if db.execute('select 1 from saifi_control.journal where ref=%s',('note/'+slot,)).fetchone():
                print('Note already exists')
            else:
                print(json.dumps(digest(run(db,slot)),indent=1))
