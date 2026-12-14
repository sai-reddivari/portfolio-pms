"""Reviewed binary-market relationships and dated inputs for the retail what-if tool."""
import json
from decimal import Decimal, ROUND_CEILING
from pathlib import Path

D = Decimal
FEB = "KXLUTNICKOUT-26SEP-27FEB01"
MAR = "KXLUTNICKOUT-26SEP-27MAR01"
BRACKET = "https://collegefootballplayoff.com/documents/download/2026/12/7/2027_StandardizedBracket_seeds_1206.pdf"
POLITICS = "https://kalshi.com/markets/kxlutnickout/howard-lutnick-out-as-commerce-secretary/kxlutnickout-26sep"
SEMIS = "https://kalshi.com/markets/kxncaafsf/kxncaafsf/kxncaafsf-27"
SNAPSHOT = Path(__file__).with_name("retail_related_quotes.json")
# The bracket was released December 6. Each seeded team has a quarterfinal bye.
TEAMS = (
    ("WAKE","Wake Forest","TEX","Texas","Boise State"),
    ("ND","Notre Dame","TENN","Tennessee","Iowa"),
)


def holdings(book, symbol):
    rows=[p for p in book["positions"] if p["ticker"]==symbol]
    if not rows or any(p["outcome"]!="YES" for p in rows):
        return None
    return {"units":sum(int(p["quantity"]) for p in rows),
            "basis":str(sum(D(str(p["cost_basis"])) for p in rows))}


def fee(units, price, multiplier):
    return (D(".07")*units*price*(1-price)*multiplier).quantize(D(".01"),rounding=ROUND_CEILING)


def preview_base(quote, budget):
    """Illustrative opening at the archived ask, limited by cash, fees and available units."""
    bid=quote["no_bid"]
    if not bid or not 0<D(bid[0])<1 or D(bid[1])<1:
        return None
    price=1-D(bid[0])
    multiplier=D(str(quote["fee_multiplier"]))
    units=min(int(D(bid[1])),int(D(budget)/price))
    while units>0:
        debit=units*price+fee(units,price,multiplier)
        if debit<=D(budget):
            return {"units":units,"basis":str(debit)}
        units-=1
    return None


def related(book, attempts=None):
    evidence=json.loads(SNAPSHOT.read_text())
    quotes=evidence["quotes"]
    attempts=attempts or {}
    ideas=[]
    early,late=holdings(book,FEB),holdings(book,MAR)
    if early and late:
        ideas.append(dict(id="departure",title="Lutnick departure window",context="Booked February and March YES exposure",
            anchors=[FEB,MAR],holdings=[early,late],max_units=early["units"],default_units=min(100,early["units"]),
            explanation="Switch part of the February YES holding to NO while retaining March YES. Both deadlines use the same departure condition and issuance time.",
            failure="A departure before February 1 pays both original YES legs. Switching the February leg gives up that early payout on each unit switched.",
            source=POLITICS,source_label="Departure contract terms",legs=[(FEB,"SELL YES"),(FEB,"BUY NO")],
            scenarios=[("Leaves before February 1",[1,1],-1),("Leaves during February",[0,1],1),
                       ("Still in office March 1 or leaves later",[0,0],1)]))
    for code,team,other_code,other,alternative in TEAMS:
        anchor="KXNCAAF-27-"+code
        own=holdings(book,anchor)
        if not own and any(f["ticker"]==anchor for f in book["fills"]):
            continue  # A closed or opposite holding must not become a new paper ticket.
        budget=evidence["proposed_budgets_usd"][anchor]
        if own:
            context=f'Booked · {own["units"]} {team} title YES'
        else:
            own=preview_base(quotes[anchor],budget)
            if not own:
                continue
            state=attempts.get(anchor,"Proposed")
            context=f'{state.title()} ticket preview · {own["units"]} hypothetical title YES on a ${budget} budget'
        base=dict(anchors=[anchor],holdings=[own],max_units=10000,default_units=min(10,own["units"]),
                  context=context,source=SEMIS,source_label="Semifinal contract terms",bracket=BRACKET)
        states=[f"{other} eliminates {team} in the quarterfinal",f"{alternative} eliminates {team} in the quarterfinal",
                f"{team} advances, then loses",f"{team} wins the championship"]
        for key,name,ticker,side,wins,failure in (
            ("field",f"{team} misses semifinals",code,"BUY NO",[1,1,0,0],
             f"If {team} advances and later loses, both the title YES and semifinal NO lose."),
            ("opponent",f"{other} reaches semifinals",other_code,"BUY YES",[1,0,0,0],
             f"If {alternative} wins the first round and eliminates {team}, both contracts lose.")):
            ideas.append(dict(base,id=code.lower()+"-"+key,title=name,
                explanation=f"{team} holds a bye and faces the winner of {other} versus {alternative}. The candidate settles on semifinal qualification.",
                failure=failure,legs=[("KXNCAAFSF-27-"+ticker,side)],
                scenarios=[(text,[int(i==3)],wins[i]) for i,text in enumerate(states)]))
    return {"ideas":ideas,"quotes":quotes,"bracket":BRACKET,"captured_from":evidence["source"]}


def report(db, book):
    attempts={}
    if db.execute("SELECT to_regclass('paper_book.paper_ticket_attempt')").fetchone()[0]:
        attempts=dict(db.execute("""SELECT DISTINCT ON (instrument_ticker) instrument_ticker,outcome
                     FROM paper_book.paper_ticket_attempt WHERE portfolio_id=%s
                     ORDER BY instrument_ticker,observed_at DESC,ticket_id DESC""",(book["portfolio_id"],)))
    return related(book,attempts)

