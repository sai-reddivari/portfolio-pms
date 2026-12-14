"""Explain booked and simulated rebalance orders against the reference basket."""
from collections import defaultdict
from decimal import Decimal
from .views import e,table,usd

D=lambda v: Decimal(str(v))


def rebalance_activity(report):
    snaps={s["date"]:s for s in report["snapshots"]}
    events={v["effective_at"][:10]:v["kind"] for v in report["capital_events"]}
    fills={f["order_id"]:f for f in report["fills"]}
    groups=defaultdict(list)
    for order in report["orders"]:
        groups[order["decision_date"],order["eligible_date"]].append(order)
    out="<h2>Rebalance activity</h2>"
    for (decision,session),orders in sorted(groups.items(),reverse=True):
        source=snaps.get(decision)
        end=snaps.get(session)
        old={p["symbol"]:p for p in source["positions"]} if source else {}
        new={p["symbol"]:p for p in end["positions"]} if end else {}
        fees=turnover=Decimal(0)
        side_counts={"bought":0,"sold":0}
        rows=[]
        for order in sorted(orders,key=lambda o:o["symbol"]):
            symbol=order["symbol"]
            f=fills.get(order["external_id"])
            if f:
                n=D(f["quantity"]); turnover+=abs(n)*D(f["price"]); fees+=D(f["fee"])
                side_counts["bought" if n>0 else "sold"]+=1
            prior=old.get(symbol)
            after=new.get(symbol)
            target=20*D(prior["close"])/D(source["benchmark_value"]) if prior else None
            rows.append((symbol,f'{target:.2%}' if target is not None else "—",
                         f'{D(prior["active_bp"]):+.2f}' if prior else "—",order["quantity"],
                         f["quantity"] if f else "Pending",usd(f["price"]) if f else "—",
                         usd(f["fee"]) if f else "—",f'{D(after["active_bp"]):+.2f}' if after else "—"))
        trigger=events.get(decision,orders[0]["reason"]).replace("_"," ").title()
        sides=", ".join(f"{n} {k}" for k,n in side_counts.items() if n) or "Awaiting fills"
        out+=f'<details><summary>{e(session)} · {e(trigger)} · {e(sides)} · {usd(turnover)} traded</summary>'
        out+=f'<p>Decision at {e(decision)} close · {usd(fees)} fees · ending cash {usd(end["cash"]) if end else "Pending"}.</p>'
        out+=table(["Ticker","Target at decision","Active bp at decision","Proposed shares","Filled shares","Fill price","Fee","Active bp at execution close"],rows,
                   footer=("Executed fees", "", "", "", "", "", usd(fees), ""))+"</details>"
    days={d for d,_ in groups}
    quiet=[s for s in report["snapshots"] if s["date"] not in days]
    return out+"<details><summary>Sessions with no new order ("+str(len(quiet))+")</summary>"+table(
        ["Session","Largest absolute active weight (bp)","Available cash"],((s["date"],f'{D(s["max_abs_active_bp"]):.2f}',usd(s["free_cash"])) for s in quiet))+"</details>"

