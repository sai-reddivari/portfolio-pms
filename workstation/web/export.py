"""Export a self-contained, read-only snapshot of the paper portfolios."""
from pathlib import Path
from os import replace
from tempfile import NamedTemporaryFile
from zipfile import ZIP_DEFLATED, ZipFile

from ..reports import decision_support, factor_risk, usdjpy, portfolio_comparison
from ..reports.retail_dashboard import report as retail_report
from . import factor_risk as factor_view, usdjpy as fx_view
from . import portfolio_comparison as performance_view
from .decision_support import algorithm_html, hedge_html
from .institutional import institutional_html
from ..reports.reference import securities
from .reference import securities_html
from . import technical_guide, guide, cash, book, fx_research, trade_lab, paper_oms
from .benchmark import registry_html
from ..reports.cash import report as cash_report
from ..reports.benchmark_registry import benchmarks
from ..reports.positions import report as position_report
from ..reports.trades import report as trade_report
from .routes import institutional_report, saix_report
from .views import retail_html, saix_html


def export_demo(db, path):
    from .order_recovery import render as recovery
    path=Path(path)
    full=saix_report(db,"full-replication")
    cash_first=saix_report(db,"cash-first")
    algorithms=decision_support.algorithms(db)
    reports={
        "order-recovery.html":recovery(offline=True),
        "paper-oms.html":paper_oms.render(offline=True),
        "technical-guide.html":technical_guide.render(offline=True),
        "securities.html":securities_html(securities(db),offline=True),
        "index.html":guide.render(offline=True),
        "trade-lab.html":trade_lab.render(offline=True),
        "cash.html":cash.render(cash_report(db),offline=True),
        "positions.html":book.render(position_report(db),{},offline=True),
        "trades.html":book.render(trade_report(db),{},trades=True,offline=True),
        "benchmarks.html":registry_html(benchmarks(db),offline=True),
        "retail.html":retail_html(retail_report(db),offline=True),
        "institutional.html":institutional_html(institutional_report(db),offline=True),
        "saix-full-replication.html":saix_html(full,offline=True,comparison=cash_first),
        "saix-cash-first.html":saix_html(cash_first,offline=True,comparison=full),
        "factor-risk.html":factor_view.render(factor_risk.report(db),offline=True),
        "usdjpy.html":fx_view.render(usdjpy.report(db),offline=True),
        "trading-algorithms.html":algorithm_html(algorithms,offline=True),
        "saix-rebalancing-policy.html":algorithm_html(algorithms,offline=True,portfolio="saix"),
        "usdjpy-execution-policy.html":algorithm_html(algorithms,offline=True,portfolio="usdjpy"),
        "hedge-research.html":hedge_html(decision_support.hedge_review(db),offline=True),
    }
    reports.update(fx_research.offline_pages())
    for portfolio in ("saix","institutional"):
        data=portfolio_comparison.report(db,portfolio)
        reports[f"performance-{portfolio}.html"]=performance_view.render(data,offline=True)
    with NamedTemporaryFile(dir=path.parent,suffix=".partial",delete=False) as temp:
        stage=Path(temp.name)
    try:
        with ZipFile(stage,"w",compression=ZIP_DEFLATED) as archive:
            for filename,report in reports.items():
                archive.writestr(filename,report)
            archive.write(Path(__file__).with_name("technical-guide.pdf"), "technical-guide.pdf")
            papers=Path(__file__).parents[1]/"research"/"usdjpy_machinelearning_research"
            for filename,member in (("usdjpy_research.pdf","research-report.pdf"),
                                    ("usdjpy_technical_appendix.pdf","technical-appendix.pdf")):
                archive.write(papers/filename,member)
        replace(stage,path)
    finally:
        stage.unlink(missing_ok=True)
