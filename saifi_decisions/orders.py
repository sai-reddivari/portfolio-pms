"""Human-controlled paper order workflow. Research has no approval capability."""
from datetime import datetime,timedelta
from decimal import Decimal as D
from .review import clock,load,record,snapshot,canonical,verified,p,r

def candidate(db,key):
    run,index=key.split('/')
    data=load(db,'run/'+run)
    p.check(index.isdecimal() and int(index)<len(data['candidates']),'Unknown candidate')
    return data,data['candidates'][int(index)]

def block(data,c,now):
    i=c['idea']
    if data['session']!=now.astimezone(r.NEW_YORK).date().isoformat():
        return 'Wait for the current New York closing book and run a new review.'
    if not timedelta(0)<=now-datetime.fromisoformat(i['observed_at'])<=timedelta(minutes=15):
        return 'Research expired. Run a new review.'
    if i['overlap']:
        return 'Existing protection overlaps this risk.'
    if i['series'] not in r.AUTO or i['outcome']!='NO' or not r._authorized_fixing(i['series'],i['terms'],i['ticker'].split('-T')[-1]):
        return 'Research only. The order service supports reviewed oil and gold settlements.'
    if D(str(i['spread']))>r.MAX_SPREAD:
        return 'The spread exceeds five cents.'
    if not c['cases']['Conservative']['qty']:
        return 'No available size.'
    return ''

def resize(c,n,*,preview=False):
    i=c['idea']
    p.check(0<n<=c['cases']['Conservative']['qty'],'Size exceeds the conservative policy or quoted depth.')
    cost,fee=p.price(n,D(str(i['price'])))
    target=D(str(i['target_loss']))
    p.check(preview or target/100<=n-cost<=target,'Net protection must cover 1–100% of the targeted stress loss.')
    return dict(i,quantity=n,fee=float(fee),cost=float(cost),if_pays=float(D(str(i['stress']))+n-cost),
                if_misses=float(D(str(i['stress']))-cost),offset_pct=float((n-cost)*100/target))

def validate(i,e,at,now):
    observed=datetime.fromisoformat(e['observed_at'])
    p.check(at<=observed<=now<=at+timedelta(seconds=60),'Invalid execution clock')
    p.check(e['market']['ticker']==i['ticker'] and r._terms(e['market'])==i['terms'],'Terms changed')
    _,px,_,spread,depth=r._quote(e,i['series'],i['outcome'],now)
    p.check(spread<=r.MAX_SPREAD and depth>=i['quantity'] and D(str(e['fee_multiplier']))==1,
            'Quote depth, spread or fee changed')
    p.check(px==D(str(i['price'])),'Price changed. Review a fresh proposal.')
    cost,fees=p.price(i['quantity'],px)
    p.check(cost==D(str(i['cost'])),'Cost changed')
    return i['quantity'],px,fees

def decide(db,key,n,action):
    p.check(action in ('reject','approve'),'Invalid decision')
    with db.transaction():
        db.execute("SET LOCAL lock_timeout='3s'")
        db.execute('SELECT pg_advisory_xact_lock(38041,1)')
        data,c=candidate(db,key)
        ref='review/'+key
        p.check(not db.execute('SELECT 1 FROM saifi_control.journal WHERE ref=%s',(ref,)).fetchone(),'Already decided')
        if action=='reject':
            record(db,ref,'declined',dict(run=data['ref'],ticker=c['idea']['ticker'],actor='Local investor'))
            return 'Declined. No position or cash change.'
        at=clock()
        reason=block(data,c,at)
        p.check(not reason,reason)
        book,risk,(spent,active,cash),counts=snapshot(db)
        p.check(data['book']==book and data['counts']==counts and data['risk']['version']==p.VERSION,
                'The book changed. Refresh research.')
        i=resize(c,n)
        p.check(not r._overlap(book,i['series']),'Duplicate protection')
        p.check(n<=p.compare(i,spent,active,cash[i['sleeve']])['Conservative']['qty'],'Budget changed')
        record(db,ref,'approved',dict(i,actor='Local investor',run=data['ref'],policy=p.VERSION,
               expires=(at+timedelta(seconds=60)).isoformat(),decision_at=at.isoformat()))
        proof=r.capture(dict(product='BINARY',ticker=i['ticker']))
        receipt=r.commit_paper(db,book,i,proof,at,r.DATABASE,r.exposures,validate,review_ref=ref)
        p.check(verified(db)['bookings']==counts['bookings']+3,'Expected two funding entries and one trade')
        record(db,'receipt/'+key,'reconciled',receipt)
        return f"Booked paper fill #{receipt['booking_id']}. Funding and ledger reconciled."

def attribution(db):
    # Only an actual single-lot final payout closes an investor-approved trade.
    return db.execute("""SELECT j.ref,b.booking_id,f.ticker,f.quantity*f.price+f.fee, s.booking_id,
        s.quantity*s.price-s.fee-(f.quantity*f.price+f.fee)
        FROM saifi_control.journal j JOIN paper_book.booking b USING(booking_id)
        JOIN paper_book.binary_fill f USING(booking_id)
        LEFT JOIN LATERAL (SELECT x.* FROM paper_book.binary_fill x
           JOIN paper_book.booking y USING(booking_id) WHERE y.account_id=b.account_id AND y.sleeve_id=b.sleeve_id
           AND x.instrument_id=f.instrument_id AND x.outcome=f.outcome AND x.quantity=f.quantity
           AND y.booking_id>b.booking_id AND x.action='SELL' AND x.price_source='FINAL_PAYOUT'
           ORDER BY y.booking_id LIMIT 1) s ON true
        WHERE j.kind='paper fill' AND j.ref LIKE 'posted/review/%' ORDER BY b.booking_id DESC""").fetchall()
