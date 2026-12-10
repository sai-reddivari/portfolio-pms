"""Package the offline portfolio reports."""
from zipfile import ZIP_DEFLATED, ZipFile

from ..reports.retail import valued_retail
from ..strategies.saix import run_replay
from .views import retail_html, saix_html


def export_demo(db, path):
    """Package the three read-only reports together without a Python or Postgres runtime."""
    reports = {"index.html": retail_html(valued_retail(db),offline=True)}
    for policy in ("full-replication","cash-first"):
        reports[f"saix-{policy}.html"] = saix_html(run_replay(policy=policy),offline=True)
    navigation = '<a href="index.html">Retail portfolio</a><a href="saix-full-replication.html">SAIX replay</a>'
    with ZipFile(path,"w",compression=ZIP_DEFLATED) as archive:
        for filename, report in reports.items():
            archive.writestr(filename,report.replace("<nav>Paper portfolios</nav>", f"<nav>{navigation}</nav>"))
