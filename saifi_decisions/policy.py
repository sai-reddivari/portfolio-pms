"""Reviewed Multi-Strategy paper policy. All amounts USD. No feed or execution dependencies."""
import csv
from decimal import Decimal as D, ROUND_CEILING
from pathlib import Path

VERSION = 'multi-1'
with Path(__file__).with_name('targets.csv').open() as f:
    MASTER = {r['symbol']:r for r in csv.DictReader(f)}
FI = 'US Fixed Income'
CAP = {'Global Macro':20, 'US Equities':20, FI:30}
TARGET = {r['sleeve']:int(100*D(r['sleeve_weight'])) for r in MASTER.values()}
BASKET = ('LQD','VCIT','VCSH')
PURPOSES = ('Protection','Tactical exposure','Standalone alpha')
POLICIES = {'Conservative':(50000,5000,25000),'Moderate':(100000,10000,50000),'Higher protection':(200000,20000,100000)}
SHOCK = {s:D('-.01') for s in MASTER}
SHOCK.update(TLT=D('-.02'),GLD=D(0),TIP=D('-.0075'),IGOV=D('-.0075'),EMB=D('-.0075'),
             HYG=D('-.015'),VCSH=D('-.0025'),FLOT=D('-.001'))
# Retain the core portfolio. No tactical or return-seeking overlay authority.
def check(ok, message):
    if not ok:
        raise ValueError(message)

def assess(sleeves):
    check(sleeves.keys()==CAP.keys(),'Missing or unknown sleeve')
    amounts,groups,positions = {},{},{}
    for sleeve,rows in sleeves.items():
        check(rows,'Empty sleeve')
        for sym,row in rows.items():
            ref=MASTER.get(sym)
            check(ref and ref['sleeve']==sleeve,'Unknown or misallocated holding')
            value,qty=D(str(row['value'])),D(row['qty'])
            check(value.is_finite() and qty.is_finite() and min(value,qty)>0,'Long positions with positive marks required')
            group=('Equities' if ref['subtype'] in ('COMMON_STOCK','EQUITY_ETF') else
                   'Gold' if sym=='GLD' else 'Corporate credit' if sym in (*BASKET,'HYG','FLOT')
                   else 'Government and municipal bonds')
            positions[sym]=dict(value=value,stress=value*SHOCK[sym],risk=ref['exposure_group'],group=group,sleeve=sleeve)
            groups[group]=groups.get(group,D(0))+value
            amounts[sleeve]=amounts.get(sleeve,D(0))+value
    core=sum(amounts.values())
    limits=[]
    def test(name,amount,base,low,high):
        pct=amount*100/base
        limits.append(dict(name=name,weight=pct,low=low,high=high,
          excess=max(D(0),amount-base*high/100,base*low/100-amount)))
    for sleeve,total in amounts.items():
        test(sleeve,total,core,TARGET[sleeve]-3,TARGET[sleeve]+3)
        sym=max(sleeves[sleeve],key=lambda k: positions[k]['value'])
        test(f'{sleeve} · largest holding ({sym})',positions[sym]['value'],total,0,CAP[sleeve])
    test('LQD + VCIT + VCSH',sum(positions[s]['value'] for s in BASKET if s in positions),amounts[FI],0,65)
    return dict(version=VERSION,core=core,amounts=amounts,groups=groups,positions=positions,limits=limits)

def stress(data,gold=False):
    return {s:sum(r['value']*(D('-.02') if gold and name=='GLD' else SHOCK[name])
                for name,r in data['positions'].items() if r['sleeve']==s).quantize(D('.01'))
            for s in data['amounts']}

def price(n,px):
    check(type(n) is int and n>0 and 0<px<1,'Invalid quantity or price')
    fee=(D('.07')*n*px*(1-px)).quantize(D('.01'),rounding=ROUND_CEILING)
    return n*px+fee,fee

def compare(idea,spent,outstanding,cash):
    px,loss,depth=(D(str(idea[k])) for k in ('price','target_loss','depth'))
    check(0<px<1 and depth>0 and loss>0 and min(spent,outstanding,cash)>=0,'Invalid research inputs')
    results={'No new hedge':dict(qty=0,cost=0,pays=0,miss=0,fee=0)}
    for label,(annual,each,open_max) in POLICIES.items():
        budget=min(annual-spent,each,open_max-outstanding,cash)
        lo,hi=0,int(depth)
        while lo<hi:
            n=(lo+hi+1)//2
            debit,_=price(n,px)
            if debit<=budget and n-debit<=loss:
                lo=n
            else:
                hi=n-1
        cost,fee=price(lo,px) if lo else (D(0),D(0))
        results[label]=dict(qty=lo,cost=cost,fee=fee,pays=lo-cost,miss=-cost)
    return results
