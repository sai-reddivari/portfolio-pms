"""Configurable holdings and trade tables over the shared portfolio reports."""
from collections import defaultdict
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlencode
from .views import e, page, usd

IDENTITY = (("portfolio","Portfolio"),("account","Account"),("strategy","Strategy"),("sub_strategy","Sub-strategy"),
            ("symbol","Ticker"),("instrument_subtype","Subtype"),("instrument_type","Instrument type"))
POS = IDENTITY + (("name","Security"),("quantity","Quantity"),("price","Mark"),("price_date","Mark date"),
    ("price_source","Mark source"),("basis","Cost basis"),("market_value","Market value"),("weight","Fund weight"),
    ("daily_pnl","Daily P&L"),("mtd_pnl","MTD P&L"),("itd_pnl","ITD P&L"),("realized_pnl","Realized P&L"),
    ("unrealized_pnl","Unrealized P&L"),("accrued_dividend","Accrued dividend"),("paid_dividend","Paid dividend ITD"),
    ("accrued_interest","Accrued interest"),("paid_interest","Paid interest ITD"),
    ("exposure","Exposure"),("exposure_units","Exposure units"),("apy","Program APY"))
TRADES = (("date","Trade date"),) + IDENTITY + (("action","Action"),("outcome","Outcome"),("quantity","Quantity"),
    ("price","Fill price"),("fee","Fee"),("principal","Principal cash"),("price_source","Price source"),("booking_id","Booking ID"))
MONEY = {"basis","market_value","daily_pnl","mtd_pnl","itd_pnl","realized_pnl","unrealized_pnl","fee","principal",
         "accrued_dividend","paid_dividend","accrued_interest","paid_interest"}
NUMERIC = MONEY | {"exposure","apy","quantity","price","weight","booking_id"}
POSITION_KEYS = {"portfolio_id","account_id","strategy_id","sleeve_id","instrument_id",
                 "portfolio","account","strategy","sleeve","ticker","instrument_type","instrument_subtype"}
SCRIPT = Path(__file__).with_name("book_grid.js").read_text()


from .names import display_name


def fmt(value,key,currency="USD"):
    if value is None: return "—"
    if key == "portfolio": return display_name(value)
    if key in MONEY:
        if currency=="JPY":
            amount=Decimal(str(value))
            return f"{'−' if amount<0 else ''}¥{abs(amount):,.2f}"
        return usd(value)
    if key in ("weight","apy"): return f"{Decimal(str(value)):.2%}"
    if key in NUMERIC:
        digits=f"{Decimal(str(value)):,f}"
        return digits.rstrip("0").rstrip(".") if "." in digits else digits
    return str(value)


def filters(params,trades,choices):
    labels = [("portfolio","Portfolio"),("account","Account"),("strategy","Strategy"),("sleeve","Sleeve"),
              ("ticker","Ticker"),("instrument_type","Instrument type"),("instrument_subtype","Subtype")]
    labels += [("start_date","Start date"),("end_date","End date")] if trades else [("date","As of")]
    fields = []
    for key,label in labels:
        kind = "date" if key in ("date","start_date","end_date") else "search"
        if key in choices:
            options=['<option value="">All</option>']
            for name in choices[key]:
                selected=" selected" if str(params.get(key,"")).casefold()==str(name).casefold() else ""
                options.append(f'<option value="{e(name)}"{selected}>{e(display_name(name) if key == "portfolio" else name)}</option>')
            fields.append(f'<label>{label}<select name="{key}">'+''.join(options)+'</select></label>')
            continue
        fields.append(f'<label>{label}<input type="{kind}" name="{key}" value="{e(params.get(key,""))}"></label>')
    for k in sorted(POSITION_KEYS):
        if k.endswith("_id") and k in params: fields.append(f'<input type="hidden" name="{k}" value="{e(params[k])}">')
    if not trades:
        checked = " checked" if str(params.get("include_closed","")).lower() in ("1","true","yes") else ""
        fields.append(f'<label><span><input type="checkbox" name="include_closed" value="1"{checked}> Include closed</span></label>')
    target = "/trades" if trades else "/positions"
    return '<form action="'+target+'">' + "".join(fields) + f'<button>Apply</button><a href="{target}">Reset</a></form>'


def position_trades(row,day):
    keys=("portfolio_id","account_id","sleeve_id","instrument_id")
    if any(row.get(k) is None for k in keys): return "—"
    query={k:row[k] for k in keys}
    query.update(start_date="1900-01-01",end_date=str(day))
    return f'<a href="/trades?{e(urlencode(query))}">View trades</a>'


def aggregate_rows(rows, trades):
    """Add only compatible quantities and monetary fields for this result set."""
    currency = rows[0]["currency"] if trades else "USD"
    requested = {"fee", "principal"} if trades else MONEY - {"fee", "principal"}
    if not trades and len({r.get("portfolio_id") for r in rows}) == 1:
        requested.add("weight")
    same_instrument = len({r.get("instrument_id") for r in rows}) == 1
    if same_instrument and (not trades or len({(r.get("action"), r.get("outcome")) for r in rows}) == 1):
        requested.add("quantity")
    units = {r.get("exposure_units") for r in rows}
    if not trades and (units == {"USD"} or same_instrument and len(units) == 1):
        requested.add("exposure")
    # Perpetual entry notional and cash-security cost basis describe different things.
    if len({"PERPETUAL" in r.get("instrument_subtype", "") for r in rows}) > 1:
        requested.discard("basis")
    sums = {}
    for key in requested:
        if key in ("accrued_interest", "paid_interest"):
            relevant = [r for r in rows if r.get(key) is not None or r.get("interest_status") not in ("N/A", None)]
        elif key in ("accrued_dividend", "paid_dividend"):
            relevant = [r for r in rows if r.get(key) is not None or r.get("instrument_type") in ("EQUITY", "FIXED_INCOME")]
        else:
            relevant = rows
        if not relevant:
            continue
        values = [r.get(key) for r in relevant]
        sums[key] = ("Pending" if any(v is None for v in values) else
                     fmt(sum((Decimal(str(v)) for v in values), Decimal(0)), key, currency))
    return sums


def total_rows(rows, cols, label, extra, trades):
    sums = aggregate_rows(rows, trades)
    caption = f'<tr class="total-label"><th scope="row" colspan="{len(cols)+extra}">{e(label)} · {len(rows)} rows</th></tr>'
    cells = "".join(f'<td data-key="{key}" class="num">{e(sums.get(key, ""))}</td>' for key, _ in cols)
    return caption + '<tr class="amount-total">' + cells + ("<td></td>" if extra else "") + "</tr>"


def grid(rows,*,trades=False,portfolio=False,as_of="",offline=False):
    cols = TRADES if trades else POS
    setting = "trade" if trades else ("holdings" if portfolio else "position")
    hide = {"price_source"} if trades else {"instrument_type","name","price_source","basis","price","exposure","exposure_units","apy"}
    if portfolio: hide.update(("portfolio","account","price_date"))
    controls,head=[],[]
    for key,label in cols:
        checked = " checked" if key not in hide else ""
        controls.append(f'<label><input type="checkbox" data-column="{key}"{checked}> {e(label)}</label>')
        head.append(f'<th data-key="{key}" data-numeric="{int(key in NUMERIC)}" scope="col"><button type="button">{e(label)}</button></th>')
    grouping = '' if trades else ('<label>Group by<select class="groupby"><option value="">None</option>'
        '<option value="instrument_subtype">Instrument subtype</option><option value="strategy">Strategy</option>'
        '<option value="sleeve">Sleeve</option><option value="instrument_subtype,sleeve">Subtype and sleeve</option></select></label>')
    lines=[]
    for row in rows:
        cells=[]
        for key,label in cols:
            v=row.get(key)
            val=e(fmt(v,key,row.get("currency","USD") if trades else "USD"))
            if trades and key=="price" and row.get("price_units"):
                val+=f'<br><small>{e(row["price_units"])}</small>'
            if key=="instrument_subtype" and v: val=e(str(v).replace("_"," ").title().replace("Etf","ETF").replace("Fx ","FX "))
            if key in ("accrued_interest","paid_interest") and v is None: val=e(row.get("interest_status") or "N/A")
            if key=="symbol" and row.get("price_date") and str(row["price_date"])[:10]<str(as_of)[:10]:
                val+=f'<br><small>Mark {e(str(row["price_date"])[:10])}</small>'
            css=' class="num"' if key in NUMERIC else ''
            cells.append(f'<td data-key="{key}" data-value="{e(v if v is not None else "")}"{css}>{val}</td>')
        if not trades and not offline: cells.append("<td>"+position_trades(row,as_of)+"</td>")
        lines.append('<tr data-sleeve="'+e(row.get("sleeve",""))+'">'+"".join(cells)+'</tr>')
    if not trades and not offline: head.append('<th>Booked trades</th>')
    if not lines: return '<p>No matching '+('trades' if trades else 'positions')+'.</p>'
    extra = int(not trades and not offline)
    partitions = defaultdict(list)
    for row in rows:
        partitions[row["currency"] if trades else "USD"].append(row)
    foot = "".join(total_rows(members, cols, "Filtered total · " + ccy, extra, trades)
                   for ccy, members in sorted(partitions.items()))
    templates = []
    if not trades:
        for grouping_keys in (("instrument_subtype",), ("strategy",), ("sleeve",), ("instrument_subtype", "sleeve")):
            groups = defaultdict(list)
            for row in rows:
                name = " / ".join(str(row.get(key) or "Unassigned") for key in grouping_keys)
                groups[name].append(row)
            for name, members in groups.items():
                summary = total_rows(members, cols, "Subtotal · " + name, extra, False)
                templates.append(f'<template data-grouping="{",".join(grouping_keys)}" data-label="{e(name)}"><table><tbody>{summary}</tbody></table></template>')
    return (f'<section class="book-grid" data-setting="{setting}"><div class="grid-tools">{grouping}'
        '<details><summary>Columns</summary><div class="columns">'+"".join(controls)+'</div></details></div>'
        '<div class="scroll"><table class="grid"><thead><tr>'+"".join(head)+'</tr></thead><tbody>'
        +"".join(lines)+'</tbody><tfoot>'+foot+'</tfoot></table></div>'+''.join(templates)+'</section><script>'+SCRIPT+'</script>')


def render(data,params,*,trades=False,offline=False):
    title="Trade history" if trades else "Positions"
    defaults=dict(params)
    for k in (("start_date","end_date") if trades else ("date",)):
        defaults.setdefault(k,data.get(k if trades else "as_of",""))
    out=f'<h1>{title}</h1>'
    if offline:
        dates=f'{e(data["start_date"])} through {e(data["end_date"])}' if trades else e(data["as_of"])
        out+=f'<p>Portfolio snapshot · {dates}</p>'
    else:
        out+=filters(defaults,trades,data.get("filters",{}))
    if not trades: out+='<p class="muted">USD reporting · MTD is month to date · ITD is since inception</p>'
    out+=grid(data["trades" if trades else "positions"],trades=trades,as_of=data.get("as_of",""),offline=offline)
    return page(title,out,offline)
