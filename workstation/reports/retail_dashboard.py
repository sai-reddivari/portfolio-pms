"""Assemble the retail portfolio header, per-product detail, and shared position metrics."""
from .apy import annotate_retail
from .retail import valued_retail
from .related_contracts import report as related_report


def report(db):
    book=annotate_retail(db,valued_retail(db))
    book["related_contracts"]=related_report(db,book)
    return book

