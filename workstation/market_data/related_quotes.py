"""Refresh the evidence behind the reviewed retail relationships using public GET requests.

Run `python -m workstation.market_data.related_quotes` to refresh the bundled snapshot.
An identity or rule change requires relationship review before replacing that snapshot.
"""
from argparse import ArgumentParser
import json
from pathlib import Path
from tempfile import NamedTemporaryFile

from ..reports.related_contracts import SNAPSHOT
from ..retail_tickets import capture


def refresh(path=SNAPSHOT):
    original=json.loads(path.read_text())
    quotes={}
    for ticker,prior in original["quotes"].items():
        observed=capture({"product":"BINARY","ticker":ticker})
        market=observed["market"]
        if market["rules_primary"]!=prior["rule"] or market["open_time"]!=prior["opens_at"]:
            raise ValueError(f"Settlement or issuance changed for {ticker}; review the relationship.")
        if observed["fee_type"] not in ("quadratic","quadratic_with_maker_fees") or observed["fee_multiplier"]!=1:
            raise ValueError(f"Review revised fee schedule for {ticker}.")
        quotes[ticker]=dict(title=market["title"],rule=market["rules_primary"],opens_at=market["open_time"],
            market_status=market["status"],observed_at=observed["observed_at"],yes_bid=observed["yes_bid"],
            no_bid=observed["no_bid"],fee_type=observed["fee_type"],fee_multiplier=observed["fee_multiplier"],
            venue_active=observed["exchange_status"]["trading_active"])
    # A partial response must never replace the complete export.
    updated={**original,"quotes":quotes}
    with NamedTemporaryFile("w",dir=path.parent,encoding="utf-8",delete=False) as tmp:
        stage=Path(tmp.name)
        try:
            json.dump(updated,tmp,indent=2)
            tmp.write("\n")
        except OSError:
            stage.unlink(missing_ok=True)
            raise
    try:
        stage.replace(path)
    finally:
        stage.unlink(missing_ok=True)
    return len(quotes)


if __name__=="__main__":
    parser=ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot",type=Path,default=SNAPSHOT)
    args=parser.parse_args()
    print(f"Captured {refresh(args.snapshot)} reviewed markets in {args.snapshot}")

