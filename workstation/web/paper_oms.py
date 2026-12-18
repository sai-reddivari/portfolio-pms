"""Self-contained MES practice account. The paper portfolio ledger stays isolated."""
from pathlib import Path

from .shell import href, page


def render(offline=False):
    root = Path(__file__).parent

    def asset(suffix):
        return (root / f"paper_oms{suffix}").read_text(encoding="utf-8")

    body = asset(".html").replace("{{recovery}}", href("/order-recovery", offline))
    return page("Paper OMS", "<style>" + asset(".css") + "</style>" + body
                + "<script>" + asset(".js") + "\n" + asset("_ui.js") + "</script>", offline)
