"""Cash balances and contributing activity in each account's settlement currency."""
from datetime import date, timedelta
from pathlib import Path
from .views import e, page

SCRIPT = Path(__file__).with_suffix(".js").read_text()


from .names import display_name


def render(data, offline=False):
    balances = data["balances"]
    items = {r["account_id"]:r for r in balances}
    cutoff = data["end_date"]
    body = ('<h1>Cash Ledger</h1><p>Reconcile booked cash by fund, account and settlement currency. '
            'Opening balance plus the selected period’s activity equals closing balance. '
            'Totals use each account’s settlement currency. Transfers between included accounts offset in the currency total. '
            'Posted collateral can reduce buying power within an account.</p><div class="grid-tools" id="cash-filters">')
    for field, title in (("portfolio","Fund"),("account","Account"),("currency","Currency")):
        choices = sorted({r[field] for r in balances})
        body += f'<label>{title}<select data-filter="{field}"><option value="">All</option>'
        body += ''.join(f'<option value="{e(v)}">{e(display_name(v) if field == "portfolio" else v)}</option>' for v in choices)+'</select></label>'
    earliest = data.get("start_date") or ""
    default_start = max(earliest,(date.fromisoformat(cutoff)-timedelta(days=59)).isoformat())
    body += (f'<label>From<input id="cash-from" type="date" min="{earliest}" max="{cutoff}" value="{default_start}"></label>'
             f'<label>Through<input id="cash-to" type="date" max="{cutoff}" value="{cutoff}"></label></div>'
             '<p id="cash-status" role="status"></p><h2>Account Balances</h2><div class="scroll"><table>'
             '<thead><tr><th>Fund</th><th>Account</th><th>Currency</th><th>Opening balance</th><th>Period movement</th><th>Closing balance</th></tr></thead>'
             '<tbody id="cash-balances">')
    for r in balances:
        body += (f'<tr data-account-id="{r["account_id"]}" data-initial="{r["opening"]:f}" data-currency="{e(r["currency"])}" data-portfolio="{e(r["portfolio"])}" data-account="{e(r["account"])}">'
                 f'<td>{e(display_name(r["portfolio"]))}</td><td>{e(r["account"])}</td><td>{e(r["currency"])}</td>'
                 f'<td class="num">{r["opening"]:,.2f}</td><td class="num">{r["movement"]:,.2f}</td><td class="num">{r["closing"]:,.2f}</td></tr>')
    body += ('</tbody><tfoot id="cash-balance-totals"></tfoot></table></div><h2>Cash Activity</h2><div class="scroll"><table>'
             '<thead><tr><th>Effective date</th><th>Fund / account</th><th>Sleeve</th><th>Activity</th><th>Currency</th>'
             '<th>Cash movement</th><th>Balance after entry</th><th>Booking</th></tr></thead><tbody id="cash-entries">')
    for r in data["activity"]:
        a = items[r["account_id"]]
        body += (f'<tr data-account-id="{a["account_id"]}" data-date="{r["date"]}" data-balance="{r["balance"]:f}">'
                 f'<td>{r["date"]}</td><td>{e(display_name(a["portfolio"]))}<br><small>{e(a["account"])}</small></td><td>{e(r["sleeve"] or "—")}</td>'
                 f'<td>{e(r["kind"].replace("_"," ").title())}</td><td>{e(a["currency"])}</td><td class="num">{r["amount"]:,.2f}</td>'
                 f'<td class="num">{r["balance"]:,.2f}</td><td><details><summary>#{r["booking_id"]}</summary>{e(r["source"])} · {e(r["external_id"])}</details></td></tr>')
    return page("Cash Ledger",body+'</tbody><tfoot id="cash-movement-totals"></tfoot></table></div><script>'+SCRIPT+'</script>',offline)
