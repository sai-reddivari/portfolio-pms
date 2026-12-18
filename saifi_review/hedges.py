"""Add two self-contained, offline calculators to a verified static release."""
from pathlib import Path
import re
from decimal import Decimal

BASE = Path(__file__).parent


def source(name):
    return (BASE / ('hedges' + name)).read_text(encoding='utf-8')


def once(page, old, new):
    if page.count(old) != 1:
        raise ValueError(f'Unexpected source layout near {old[:45]}')
    return page.replace(old, new, 1)


def enhance(filename, html):
    if filename not in ('retail.html', 'hedge-research.html'):
        return html
    html = once(html, '</head>', '<style>' + source('.css') + '</style></head>')
    if filename == 'retail.html':
        html = once(html, '<option value="nd-field">', '<option value="nd-field" selected>')
        html = once(html, '<p class="related-context">', source('_budget.html') + '<p class="related-context">')
        html = once(html, '  function render(reset) {',
                    source('_budget.js') + '\n  function render(reset) {')
        html = once(html, 'if (reset) qtyInput.value = idea.default_units;',
                    'if (reset) qtyInput.value = idea.default_units;\n    updateBudget(idea, reset);')
        html = once(html, 'if (o.market_status!=="active")', 'if (!o.venue_active || o.market_status!=="active")')
        html = once(html, 'select.value=button.dataset.related; render(true); select.focus();',
                    'select.value=button.dataset.related; render(true); select.focus({preventScroll:true}); '
                    'panel.closest("section").scrollIntoView();')
        return html

    # Use the release's dated stresses. Check the booked economics and speaker's
    # example still describe this snapshot before generating the interactive.
    sim = html.index('<h2>Combined Portfolio Stress</h2>')
    end = html.index('<details><summary>Original Ticket Sizing Scenarios', sim)
    old_loss = re.search(r'Original reviewed stress<strong>−\$([\d,.]+)', html)[1]
    new_stress = re.search(r'data-underlying="(-?[\d.]+)"', html)[1]
    if not all(v in html for v in [
        'YES · KXFED-27JAN-T4.50</td><td>1000</td><td>$0.04</td><td>$42.69',
        'NO · KXGDP-27JAN28-T1.0</td><td>500</td><td>$0.09</td><td>$47.87',
        'Stress measured on 2026-12-09', 'holdings through 2026-12-16',
    ]):
        raise ValueError('Check overlay tickets and dates before refreshing size presets')
    panel = source('_stress.html').replace('ORIGINAL_CENTS', str(int(-100*Decimal(old_loss.replace(',', '')))))
    panel = panel.replace('RECENT_CENTS', str(int(100*Decimal(new_stress))))
    start = html.index('<h1>Event Contract Hedge Research</h1>')
    exposures = html.index('<h2>Review Current Exposures</h2>')
    detail = html[exposures:sim].replace('Proposed trade', 'Paper trade').replace('Review Current Exposures','What drives the December 16 loss?')
    return (html[:start] + panel + '<script>' + source('_stress.js') + '</script>' + detail
            + html[end:].replace('Original Ticket Sizing Scenarios', 'Original scenarios · booked sizes on December 9 holdings'))
