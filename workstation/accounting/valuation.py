"""Pure paper-book valuation primitives. All prices are in native quoted units."""
from decimal import Decimal


def position_value(quantity, basis, mark):
    """Return marked asset value and unrealized P&L on the remaining fee-inclusive basis."""
    if quantity==0:
        return Decimal(0), Decimal(0)
    if mark is None:
        return None,None
    value = quantity*mark
    return value,value-basis


def binary_mark(bid, ask, last, outcome="YES"):
    """Kalshi supplies YES quotes. Default to a valid midpoint, then the last trade."""
    if outcome not in ("YES","NO"):
        raise ValueError("Unknown binary outcome")
    if bid is not None and ask is not None and 0<=bid<=ask<=1:
        yes,method = (bid+ask)/2,"midpoint"
    elif last is not None and 0<=last<=1:
        yes,method = last,"last"
    else:
        return None,"missing"
    return (yes if outcome=="YES" else 1-yes),method


def perp_valuation(signed_quantity, entry_price, mark):
    """Quote currency per contract includes the multiplier. Collateral remains account cash."""
    if mark is None:
        return None,None
    return signed_quantity*mark,signed_quantity*(mark-entry_price)
