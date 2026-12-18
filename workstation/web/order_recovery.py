"""One isolated, synthetic account. The local and offline views use the same replay."""
from pathlib import Path
import json

from ..reports.order_recovery import report


def render(offline=False):
    root = Path(__file__).parent
    data = json.dumps(report(), ensure_ascii=True, allow_nan=False, default=str).replace("<", r"\u003c")
    template = root.joinpath("order_recovery.html").read_text()
    return (template.replace("{{home}}", "index.html" if offline else "/")
            .replace("{{style}}", root.joinpath("order_recovery.css").read_text())
            .replace("{{script}}", root.joinpath("order_recovery.js").read_text())
            .replace("{{data}}", data))
