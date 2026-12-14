"""Portable paper ticket using an isolated browser book and illustrative quotes."""
from pathlib import Path

from .shell import page

SCRIPT = Path(__file__).with_name("trade_lab.js").read_text()


def render(offline=False):
    body = """<h1>Paper Trade Lab</h1>
<p>Start with $1,000 and trade a sample YES contract that pays $1 if the event occurs.
Buy 100 at 36¢, change the mark to 45¢, then sell half. Follow the transfer from unrealized to realized P&amp;L.</p>
<p class="muted">This practice account lasts until you reset or reload the page. Prices are illustrative, fees are zero and all amounts are USD.</p>
<form id="ticket" class="trade-form">
<label>Side<select id="side"><option>Buy</option><option>Sell</option></select></label>
<label>Contracts<input id="qty" type="number" required min="1" max="100000" step="1" value="100"></label>
<label>Fill price (¢)<input id="price" type="number" required min="1" max="99" step="1" value="36"></label>
<button>Book Paper Trade</button></form>
<div class="trade-form"><label>Valuation mark (¢)<input id="mark" type="number" min="0" max="100" step="1" value="35"></label>
<button id="reset" type="button">Reset Practice Account</button></div>
<p class="trade-lab-status" id="status" role="status"></p>
<h2>Account and Position</h2><div class="metrics" id="balances"></div>
<h2>Trade History</h2><div class="scroll"><table><thead><tr><th>Fill</th><th>Side</th><th>Contracts</th>
<th>Price</th><th>Cash movement</th><th>Realized P&amp;L on fill</th></tr></thead><tbody id="history"></tbody><tfoot><tr><th scope="row">Total</th><td></td><td></td><td></td><td id="cash-moved"></td><td id="realized-total"></td></tr></tfoot></table></div>
<noscript>Enable JavaScript to use the practice account.</noscript>"""
    return page("Paper Trade Lab", body + "<script>" + SCRIPT + "</script>", offline)
