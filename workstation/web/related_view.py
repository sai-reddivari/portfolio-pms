"""Offline controls for a priced, read-only related-contract scenario."""
from html import escape
import json
from pathlib import Path

SCRIPT=Path(__file__).with_name("related_contracts.js").read_text()


def render(data):
    if not data["ideas"]:
        return '<p>No reviewed contract relationships apply to these holdings or proposed tickets.</p>'
    options="".join(f'<option value="{escape(i["id"])}">{escape(i["title"])}</option>' for i in data["ideas"])
    encoded=escape(json.dumps(data,separators=(",",":")),quote=True)
    return (f'<div class="related-contracts" data-scenarios="{encoded}"><div class="grid-tools">'
            '<label>Payoff comparison<select class="related-selection">'+options+'</select></label>'
            '<label>Units to switch or add<input class="related-qty" type="number" min="0" step="1"></label></div>'
            '<p class="related-context"></p><p class="related-why"></p>'
            '<p><strong>Cost of change</strong> <span class="related-cost"></span></p>'
            '<p class="related-warning" role="status"></p><div class="scroll"><table>'
            '<thead><tr><th>Event outcome</th><th>Original P&amp;L</th><th>With change</th><th>Difference</th></tr></thead>'
            '<tbody class="related-states"></tbody></table></div><p class="related-failure"></p>'
            '<details><summary>Contract Terms, Quotes and Gross Payouts</summary><p class="related-terms"></p>'
            '<ul class="related-quotes"></ul><div class="scroll"><table><thead><tr><th>Outcome</th><th>Original payout</th>'
            '<th>With change</th></tr></thead><tbody class="related-gross"></tbody></table></div><p class="related-links"></p>'
            '<small>Figures cover the selected open legs or hypothetical ticket. Open basis includes entry fees. '
            'Each changed leg uses one modeled taker fill, rounded up to the cent. Match-level fees and fills can differ. '
            'Interest and exceptional settlements are excluded.</small></details>'
            '<noscript>Enable JavaScript to calculate the payoff comparison.</noscript></div><script>'+SCRIPT+'</script>')

