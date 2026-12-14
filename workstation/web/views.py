"""Render portfolio reports as HTML."""
from decimal import Decimal
from html import escape

from .shell import STYLE, page


def e(value):
    return escape(str(value))


def usd(value):
    if value is None:
        return "Pending"
    amount=Decimal(value)
    return f"{'−' if amount<0 else ''}${abs(amount):,.2f}"


def table(columns, rows, *, footer=None):
    """Render optional report-defined totals in the same column order as the data."""
    head = "".join(f'<th scope="col">{e(c)}</th>' for c in columns)
    body = "".join("<tr>" + "".join(f"<td>{e(v)}</td>" for v in r) + "</tr>" for r in rows)
    foot = ""
    if footer is not None:
        if len(footer) != len(columns):
            raise ValueError("Table footer must match the report columns")
        label, *amounts = footer
        cells = "".join(f"<td>{e(v)}</td>" for v in amounts)
        foot = f'<tfoot><tr><th scope="row">{e(label)}</th>{cells}</tr></tfoot>'
    return f'<div class="scroll"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody>{foot}</table></div>'


def metric(label, value):
    return f'<div class="metric">{e(label)}<strong>{e(value)}</strong></div>'


def retail_html(r, offline=False):
    from .retail_view import render
    return render(r,offline)


def saix_html(r, offline=False, comparison=None):
    from .saix_portfolio import render
    return render(r, offline=offline, comparison=comparison)
