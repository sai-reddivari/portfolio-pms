"""Synthetic Order Recovery fixtures. Neither the ledger nor a broker is connected.

Each row represents one cut of a simulated desk feed. The source supplies both
the change and an independent position / open quantity check. Sequence numbers
belong to this simulator, not to a live exchange. Prices are integer MES ticks.
"""

from copy import deepcopy
from datetime import datetime, UTC
from zoneinfo import ZoneInfo

ROUTE = "SIM-MES-01"
ACCOUNT = "PAPER-1042"
CONTRACT = "CME:MES:2027-03"
SESSION = "2026-12-16"
CHICAGO = ZoneInfo("America/Chicago")


class ReconciliationError(ValueError):
    """Quarantine inconsistent input rather than publish a confirmed view."""


def _step(ref, when, title, detail, position, working="", **change):
    instant = datetime.fromisoformat(f"{SESSION}T15:{when}").replace(tzinfo=CHICAGO)
    return dict(id=ref, time=instant.strftime("%H:%M:%S.%f")[:-3],
                event_at=instant.astimezone(UTC).isoformat(timespec="milliseconds"),
                title=title, detail=detail, account=ACCOUNT, contract=CONTRACT,
                session=SESSION, route=ROUTE, source="SIM-DESK",
                order_id=change.get("order", ""), payload=change,
                check=dict(position=position, working={
                    x.split(":")[0]: int(x.split(":")[1]) if ":" in x else 1
                    for x in working.split()}))


def _fill(execution, signed, ticks):
    return dict(execution=execution, signed=signed, ticks=ticks)


def scenarios():
    first = _step("P0", "11:30", "Opening balance confirmed",
                  "The account starts flat with no open MES orders.", 0)
    enter = [
        first,
        _step("EA", "11:35", "Entry A buys one", "One MES filled at 6,000.00.", 1,
              order="A", **_fill("EA", 1, 24000)),
        _step("WA", "11:35.100", "Bracket A is working",
              "The server activated a sell stop and a sell target.", 1, "A1 A2", activate="A"),
    ]
    handoff = enter + [
        _step("EB", "12:05", "Entry B sells one",
              "A separate sale at 6,000.50 offsets the position and leaves both A orders working.",
              0, "A1 A2", order="B", **_fill("EB", -1, 24002)),
        _step("WB", "12:05.100", "Bracket B is working",
              "Two buy orders are now active alongside the two sell orders.",
              0, "A1 A2 B1 B2", activate="B"),
        _step("H1", "12:08", "Desktop handoff",
              "The position is flat, but either bracket can reopen it.", 0, "A1 A2 B1 B2"),
    ]
    pending = handoff + [
        _step("C1", "12:09.100", "A1 cancellation requested",
              "The request covers only the sell stop and still needs confirmation.",
              0, "A1 A2 B1 B2", order="A1", request=["A1"]),
        _step("C2", "12:09.180", "Cancellation pending",
              "The route received the request, but A1 can still fill.",
              0, "A1 A2 B1 B2", order="A1", pending="A1"),
    ]
    offline = pending + [
        _step("D1", "12:10", "Phone disconnected",
              "The desk still receives order updates while the phone is offline.",
              0, "A1 A2 B1 B2", phone="offline"),
        _step("E1", "12:11.020", "Sell stop A1 filled",
              "One sold at 5,997.25 while cancellation was pending, and the server requested cancellation of A2.",
              -1, "A2 B1 B2", order="A1", **_fill("E1", -1, 23989)),
        _step("R1", "12:11.040", "A1 cancellation rejected",
              "The stop had already filled, so there was nothing left to cancel.",
              -1, "A2 B1 B2", order="A1", rejected="A1"),
        _step("C3", "12:11.090", "A2 cancellation confirmed",
              "The paired target is canceled and both independent buy orders remain working.",
              -1, "B1 B2", order="A2", cancel=["A2"]),
        _step("P1", "12:11.150", "Desk confirms short one",
              "The position and two working buy orders match the desk records.", -1, "B1 B2"),
    ]
    race = offline + [
        _step("H2", "12:15", "Phone reconnected",
              "The sell stop filled before cancellation completed, leaving you short one MES.",
              -1, "B1 B2", phone="online"),
    ]
    gap = offline + [
        _step("G1", "12:15", "Route updates incomplete",
              "The phone is back, but the desk cannot confirm new activity until the route catches up.",
              -1, "B1 B2", phone="recovering", issue="Route order feed missing after 15:12:11.150 CT."),
        _step("H2", "12:18", "Route evidence restored",
              "The recovered order feed and position snapshot agree on short one and two open buys.",
              -1, "B1 B2", phone="online", resync=True),
    ]
    cancel = pending + [
        _step("C3", "12:09.450", "A1 cancellation confirmed",
              "Only the sell stop was canceled, leaving A2 and both B orders active.",
              0, "A2 B1 B2", order="A1", cancel=["A1"]),
    ]
    buy = handoff + [
        _step("E1", "12:09.020", "Buy stop B1 filled",
              "One bought at 6,003.25 and the paired target B2 may still fill until canceled.",
              1, "A1 A2 B2", order="B1", **_fill("E1", 1, 24013)),
        _step("C1", "12:09.090", "B2 cancellation confirmed",
              "The two sell orders in bracket A remain working.", 1, "A1 A2",
              order="B2", cancel=["B2"]),
        _step("P1", "12:09.150", "Desk confirms long one",
              "Both the position and the remaining exits reconcile.", 1, "A1 A2"),
    ]
    close = enter + [
        _step("C1", "12:05", "Close requested",
              "The route requests cancellation of both exits before selling the long position.",
              1, "A1 A2", request=["A1", "A2"], issue="Close pending. Awaiting order confirmations."),
        _step("C2", "12:05.100", "Both exits canceled",
              "The position remains long one until the closing sale fills.",
              1, cancel=["A1", "A2"], issue="Close pending. Awaiting the closing fill."),
        _step("EC", "12:05.250", "Closing sale filled",
              "One sold at 6,000.50 with no new bracket attached.",
              0, order="Close", **_fill("EC", -1, 24002), issue="Awaiting final position confirmation."),
        _step("P1", "12:05.300", "Close confirmed",
              "The account is flat with no open MES orders.", 0, resync=True),
    ]
    partial = [
        first,
        _step("O1", "11:35", "Buy five accepted",
              "The route accepted a five-contract limit order at 6,000.00.",
              0, "O1:5", order="O1", activate="O1"),
        _step("E1", "11:35.125", "Three contracts filled",
              "Three bought at 6,000.00 and two remain working.",
              3, "O1:2", order="O1", **_fill("E1", 3, 24000)),
        _step("C1", "11:36", "Cancellation requested",
              "The request applies to the two remaining contracts.",
              3, "O1:2", order="O1", request=["O1"]),
        _step("E2", "11:36.040", "One more contract filled",
              "The fourth contract filled at 6,000.00 before cancellation was confirmed.",
              4, "O1", order="O1", **_fill("E2", 1, 24000)),
        _step("C2", "11:36.080", "Last contract canceled",
              "The route canceled the one contract still open.",
              4, order="O1", cancel=["O1"]),
        _step("P1", "11:36.120", "Long four confirmed",
              "The two fills total four contracts, and the final contract was canceled.",
              4),
    ]
    return {key: [event | {"seq": i} for i, event in enumerate(events, 1)]
            for key, events in dict(race=race, gap=gap, cancel=cancel, buy=buy,
                                    close=close, partial=partial).items()}


def _activate(orders, key, time):
    terms = {"A": [("A1", "Sell", "Stop", 23990, "A2"), ("A2", "Sell", "Target", 24020, "A1")],
             "B": [("B1", "Buy", "Stop", 24012, "B2"), ("B2", "Buy", "Target", 23982, "B1")],
             "O1": [("O1", "Buy", "Limit", 24000, "")]}
    for order_id, side, kind, ticks, sibling in terms[key]:
        if order_id in orders:
            raise ReconciliationError("Order already active")
        size = 1 if sibling else 5
        orders[order_id] = dict(id=order_id, side=side, kind=kind, price=ticks / 4, ticks=ticks,
                                quantity=size, filled=0, canceled=0, remaining=size,
                                state="Working", updated=time, sibling=sibling,
                                parent=f"Entry {key}" if sibling else "", manager="Server")


def _change(orders, change, time):
    if "activate" in change:
        _activate(orders, change["activate"], time)
    for key in change.get("request", []):
        orders[key].update(state="Cancel requested", updated=time)
    if "pending" in change:
        orders[change["pending"]].update(state="Cancel pending", updated=time)
    if "rejected" in change:
        order = orders[change["rejected"]]
        order.update(state="Working" if order["remaining"] else order["state"],
                     cancel_result="Rejected", updated=time)
    for key in change.get("cancel", []):
        order = orders[key]
        if not order["remaining"]:
            raise ReconciliationError("Nothing left to cancel")
        order.update(state="Canceled", updated=time, canceled=order["remaining"], remaining=0)
    if "execution" in change and change["order"] in orders:
        order = orders[change["order"]]
        size = abs(change["signed"])
        if size > order["remaining"] or (change["signed"] > 0) != (order["side"] == "Buy"):
            raise ReconciliationError("Fill size or side conflicts with order")
        left = order["remaining"] - size
        state = order["state"] if order["state"].startswith("Cancel") else "Partial fill"
        order.update(remaining=left, filled=order["filled"] + size,
                     state=state if left else "Filled", updated=time)
        if not left and order["sibling"]:
            mate = orders[order["sibling"]]
            if mate["remaining"]:
                mate.update(state="Cancel pending", updated=time)


def _ordered(events):
    """One sequence per simulator route. Split different books before replay."""
    messages, by_seq = {}, {}
    scope = None
    for event in events:
        identity = (event["source"], event["id"])
        book = (event["account"], event["contract"], event["route"])
        scope = scope or book
        if book != scope:
            raise ReconciliationError("Mixed books in one replay")
        immutable = {k: v for k, v in event.items() if k != "received_at"}
        if identity in messages:
            if messages[identity] != immutable:
                raise ReconciliationError("Conflicting delivery")
            continue
        messages[identity] = immutable
        seq = event["seq"]
        if seq in by_seq:
            raise ReconciliationError("Conflicting sequence")
        by_seq[seq] = event
    if not by_seq or 1 not in by_seq or by_seq[1]["id"] != "P0":
        raise ReconciliationError("Missing opening snapshot")
    for expected, seq in enumerate(sorted(by_seq), 1):
        if seq != expected:
            raise ReconciliationError(f"Missing route event {expected}")
        yield by_seq[seq]


def replay(events):
    """Reconstruct one synthetic route. No mutation of source events or real books.

    A correction replaces an entry in the execution map. Changes to an exit
    additionally require authoritative order restatement, outside this demo.
    """
    frames, orders, fills, evidence = [], {}, {}, {}
    phone, issue = "online", ""
    for event in _ordered(events):
        change = event["payload"]
        ref = change.get("execution")
        if event["seq"] == 1:
            opening = event["check"]["position"]
        if ref:
            key = (event["session"], ref)
            qty = change["signed"]
            ticks = change["ticks"]
            revision = change.get("revision", 0)
            if type(qty) is not int or type(ticks) is not int or ticks <= 0 or (not qty and not revision):
                raise ReconciliationError("Invalid contract quantity or price")
            facts = (revision, change["order"], qty, ticks)
            evidence.setdefault(key, []).append(event["source"] + "/" + event["id"])
            if key not in fills and revision == 0:
                _change(orders, change, event["time"])
            elif key in fills and fills[key] == facts:
                pass  # Same economic fill reported by a second source.
            elif (key in fills and revision == fills[key][0] + 1
                  and change["order"] == fills[key][1] and change["order"] not in orders):
                # A zero replacement quantity denotes a bust.
                pass
            else:
                raise ReconciliationError("Conflicting or unsupported execution revision")
            fills[key] = facts
        else:
            _change(orders, change, event["time"])
        position = opening + sum(value[2] for value in fills.values())
        working = {k: o["remaining"] for k, o in orders.items() if o["remaining"]}
        phone = change.get("phone", phone)
        if change.get("resync"):
            issue = ""
        issue = change.get("issue", issue)
        if event["check"] != dict(position=position, working=working):
            issue = "Position or working orders disagree with the route snapshot."
        frame = dict(event, position=position, phone=phone, verified=not issue, issue=issue,
                     orders=list(orders.values()), references=evidence.get(key, []) if ref else [])
        frames.append(deepcopy(frame))
    return frames


def report():
    return dict(scenarios={name: replay(events) for name, events in scenarios().items()},
                account=ACCOUNT, route=ROUTE, contract=CONTRACT, session=SESSION,
                multiplier=5, tick=0.25, mode="Synthetic paper replay")
