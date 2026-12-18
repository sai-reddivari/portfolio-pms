"""HTTP reference-data screens. The database role used for these reports is read-only."""
from datetime import date
from urllib.parse import parse_qs, urlencode

from ..reports import reference
from .views import e, page, table

FIELDS={"close":"Close","open":"Open","high":"High","low":"Low","volume":"Volume","vwap":"VWAP",
        "adjusted_open":"Adjusted open","adjusted_high":"Adjusted high","adjusted_low":"Adjusted low",
        "adjusted_close":"Adjusted close","observed_mark":"Observed perp mark","bid":"YES bid","ask":"YES ask","last":"Last"}
BASE_FILTERS={"instrument_id","symbol","type","subtype","currency"}
ALLOWED={"/securities":BASE_FILTERS,"/prices":BASE_FILTERS|{"start","end","date","field","view"},
         "/pricing-rules":BASE_FILTERS|{"purpose"},"/corporate-actions":BASE_FILTERS|{"start","end","date","kind","action_id"}}


def link(path, label, **query):
    suffix = "?"+urlencode({k:v for k,v in query.items() if v is not None and v!=""}) if query else ""
    return f'<a href="{e(path+suffix)}">{e(label)}</a>'


def display(value):
    if value is None:
        return "—"
    if hasattr(value,"as_tuple"):
        return format(value.normalize(),"f")
    return str(value)


def grid(head, rows, totals=()):
    th="".join(f'<th scope="col">{e(x)}</th>' for x in head)
    tr="".join("<tr>"+"".join(f"<td>{cell}</td>" for cell in row)+"</tr>" for row in rows)
    foot = ""
    if totals:
        foot = "<tfoot>" + "".join("<tr>" + "".join(f"<td>{e(cell)}</td>" for cell in row) + "</tr>" for row in totals) + "</tfoot>"
    return '<div class="scroll"><table><thead><tr>'+th+"</tr></thead><tbody>"+tr+"</tbody>"+foot+"</table></div>"


def select(name, label, choices, selected):
    options=[]
    for value,title in choices:
        mark=" selected" if str(value)==str(selected or "") else ""
        options.append(f'<option value="{e(value)}"{mark}>{e(title)}</option>')
    return f'<label>{e(label)} <select name="{e(name)}">'+"".join(options)+"</select></label>"


def form(path, report, extra=""):
    opts=report["filters"]
    fields=[]
    for key,column,label in [("type","instrument_type","Type"),("subtype","instrument_subtype","Subtype"),
                             ("symbol","provider_symbol","Ticker"),("currency","quote_currency","Currency")]:
        if path=="/pricing-rules" and key=="symbol":
            continue
        vals=sorted({s[column] for s in report["universe"] if s[column]})
        curr=opts.get(key)
        if key=="symbol" and not curr and opts.get("instrument_id"):
            curr=next((s["provider_symbol"] for s in report["securities"]),"")
        fields.append(select(key,label,[("","All")]+[(v,v) for v in vals],curr))
    return f'<form method="get" action="{e(path)}">'+"".join(fields)+extra+'<button>Apply filters</button></form>'


def date_field(key,label,value):
    return f'<label>{e(label)} <input type="date" name="{e(key)}" value="{e(value or "")}"></label>'


def related(path,opts):
    return "<p>"+link(path+".json","JSON",**opts)+"</p>"


def securities_html(r, offline=False):
    if offline:
        fields = ("provider_symbol", "name", "instrument_type", "instrument_subtype", "exchange", "base_currency", "quote_currency")
        rows = ([e(display(security[key])) for key in fields] for security in r["securities"])
        body = f'<h1>Security Master</h1><p>{len(r["securities"])} instruments in this edition.</p>'
        body += grid(["Ticker", "Name", "Type", "Subtype", "Exchange", "Base", "Quote"], rows)
        return page("Security Master", body, offline=True)
    body="<h1>Security master</h1>"+form("/securities",r)+f'<p>{len(r["securities"])} instruments</p>'
    def rows():
        for s in r["securities"]:
            iid=s["instrument_id"]; q={"instrument_id":iid}
            yield [e(iid),e(s["provider_symbol"])]+[e(display(s[k])) for k in
                ("name","instrument_type","instrument_subtype","reference_source","exchange","base_currency","quote_currency","setup_method")]+[
                link("/prices","Pricing history",**q),link("/corporate-actions","View corporate actions",**q)]
    body+=grid(["ID","Ticker","Name","Type","Subtype","Source","Exchange","Base","Quote","Setup","Pricing history","View corporate actions"],rows())
    return page("Security master",body+related("/securities",r["filters"]))


def prices_html(r):
    opts=r["filters"]
    field=opts.get("field","close")
    view=opts.get("view","detail" if len(r["securities"])==1 else "matrix")
    extra=date_field("start","From",r["start"])+date_field("end","Through",r["end"])
    extra+=select("field","Series",FIELDS.items(),field)
    extra+=select("view","View",[("matrix","History matrix"),("detail","OHLC and quote details")],view)
    body="<h1>Daily price data</h1>"+form("/prices",r,extra)
    body+=f'<p>{len(r["securities"])} instruments · {r["start"]} to {r["end"]} · Dashes indicate missing observations, including nontrading dates.</p>'
    if view=="matrix":
        grouped={}
        for row in r["prices"]:
            grouped.setdefault(row["instrument_id"],{})[row["session"]]=row.get(field)
        def rows():
            for s in r["securities"]:
                iid=s["instrument_id"]
                yield [link("/prices",s["provider_symbol"],instrument_id=iid,start=r["start"],end=r["end"],view="detail"),
                       e(s["name"]),e(s["instrument_subtype"]),e(display(s["quote_currency"]))]+[e(display(grouped[iid].get(d))) for d in r["dates"]]
        body+=grid(["Ticker","Name","Subtype","Currency"]+[str(d) for d in r["dates"]],rows())
    else:
        keys=["session","symbol","name","coverage","provider","price_basis","currency","units","open","high","low","close","volume","vwap",
              "adjusted_provider","adjusted_open","adjusted_high","adjusted_low","adjusted_close","bid","ask","last","revision","observed_mark","observed_at","observed_basis"]
        body+=table([FIELDS.get(k,k.replace("_"," ").title()) for k in keys],
                    ([display(row.get(k)) for k in keys] for row in r["prices"]))
    return page("Daily price data",body+related("/prices",opts))


def rules_html(r):
    purpose=r["filters"].get("purpose")
    extra=select("purpose","Purpose",[("","All")]+[(x,x.replace("_"," ").title())
             for x in ("EOD_VALUATION","PAPER_FILL","RETURN_RESEARCH","INTRADAY_VALUATION")],purpose)
    body="<h1>Pricing rules</h1>"+form("/pricing-rules",r,extra)
    keys=["instrument_type","instrument_subtype","currency_scope","purpose","mark_field","price_basis","pricing_notes"]
    body+=table(["Type","Subtype","Currency scope","Purpose","Mark field","Price basis","Rule"],
                ([display(row[k]) for k in keys] for row in r["rules"]))
    if r["configured_fields"]:
        keys=["series_id","provider","vendor_id","field","fallback_field","price_basis","units","frequency","native_calendar","availability_rule","research_use"]
        body+='<details><summary>Research feed field mappings</summary>'+table([k.replace("_"," ").title() for k in keys],
                ([display(row[k]) for k in keys] for row in r["configured_fields"]))+"</details>"
    return page("Pricing rules",body+related("/pricing-rules",r["filters"]))


def actions_html(r):
    opts=r["filters"]
    extra=date_field("start","Ex-date from",opts.get("start"))+date_field("end","Ex-date through",opts.get("end") or opts.get("date"))
    extra+=select("kind","Action",[("","All"),("DIVIDEND","Dividend"),("SPLIT","Split")],opts.get("kind"))
    body="<h1>Corporate actions</h1>"+form("/corporate-actions",r,extra)
    body+=f'<p>{len(r["actions"])} events. Select a booked entitlement to see its portfolio, sleeve and payment.</p>'
    rows=[]
    totals_by_currency = {}
    for a in r["actions"]:
        ratio=f'{display(a["numerator"])} for {display(a["denominator"])}' if a["kind"]=="SPLIT" else display(a["dividend"])
        books=a["entitlements"]
        drill="—"
        if books and a["kind"] == "DIVIDEND" and a["currency"]:
            totals = totals_by_currency.setdefault(a["currency"], dict(accrued=0, paid=0, receivable=0))
            for field in totals:
                totals[field] += a[field]
        if books:
            detail=table(["Portfolio","Account","Sleeve","Entitled units","Accrued on","Accrued","Paid on","Paid"],
                         ([display(b[k]) for k in ("portfolio","account","sleeve","entitled_quantity","accrued_on","accrued","paid_on","paid")] for b in books))
            drill=f"<details><summary>{len(books)} booked</summary>"+detail+"</details>"
        rows.append([link("/securities",a["symbol"],instrument_id=a["instrument_id"]),e(a["kind"].title()),e(a["ex_date"]),
                     e(display(a["record_date"])),e(display(a["pay_date"])),e(ratio),e(display(a["currency"])),
                     e(display(a["accrued"])),e(display(a["paid"])),e(display(a["receivable"])),drill])
    totals = [["Dividend total", "", "", "", "", "", currency,
               *[display(amounts[k]) for k in ("accrued", "paid", "receivable")], ""]
              for currency, amounts in sorted(totals_by_currency.items())]
    body+=grid(["Ticker","Action","Ex-date","Record date","Payment date","Rate / ratio","Currency","Entitlement","Paid","Outstanding accrued","Books"],rows,totals)
    if not rows and r["coverage"]:
        body+="<p>Vendor history checked for this selection. No matching events.</p>"
    return page("Corporate actions",body+related("/corporate-actions",opts))


def dispatch(db,path,query,json_requested):
    path=path.removesuffix(".json")
    if path not in ALLOWED:
        return None
    raw=parse_qs(query,keep_blank_values=True)
    if set(raw)-ALLOWED[path] or any(len(v)!=1 for v in raw.values()):
        raise ValueError("Unexpected or repeated reference-data filter")
    opts={k:v[0] for k,v in raw.items() if v[0]}
    for k in ("start","end","date"):
        if k in opts:
            opts[k]=date.fromisoformat(opts[k]).isoformat()
    if "date" in opts and ("start" in opts or "end" in opts):
        raise ValueError("Choose either a single date or a date range")
    if opts.get("field","close") not in FIELDS or opts.get("view","matrix") not in {"matrix","detail"}:
        raise ValueError("Unknown history field or view")
    get,render={"/securities":(reference.securities,securities_html),"/prices":(reference.price_report,prices_html),
                "/pricing-rules":(reference.rules,rules_html),"/corporate-actions":(reference.actions,actions_html)}[path]
    data=get(db,options=opts)
    return data if json_requested else render(data)
