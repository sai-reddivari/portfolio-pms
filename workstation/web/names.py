"""Portfolio display labels keyed by the names carried in booked records."""
SAIX = "SAIX Index Tracker"
INSTITUTIONAL = "Multi-Strategy Allocation Fund"
RETAIL = "Event Contracts and Perps Trading Book"
FX = "USD/JPY Upside Strategy"

LABELS = {
    "SAIX ETF Portfolio": SAIX,
    "Institutional Multi-Strategy": INSTITUTIONAL,
    "Prediction Markets Retail Trading": RETAIL,
    "USD/JPY Portfolio": FX,
}


def display_name(name):
    return LABELS.get(name, name)
