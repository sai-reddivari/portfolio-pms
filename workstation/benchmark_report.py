"""Benchmark interface for the original PMS application."""
from .reports.benchmark import get_report, publish
from .web.benchmark import BASE, STYLES, render_report
