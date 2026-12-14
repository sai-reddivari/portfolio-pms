"""Display data for the frozen CQF model and the delayed-entry comparison policy."""
import csv
import json
from functools import lru_cache
from pathlib import Path

RESEARCH = Path(__file__).resolve().parents[1] / "research"
BUNDLE = RESEARCH / "usdjpy_machinelearning_research"
REPOSITORY = "https://github.com/sai-reddivari/usdjpy-upside-forecasting-ml"
STUDY_REVISION = "ac9ee72c187ed7aba4ace97ed2c1f9fc2bbdab1f"
REPORTS = f"{REPOSITORY}/blob/{STUDY_REVISION}/reports"

FAMILIES = (
    ("USD/JPY & other FX", "Price momentum, relative dollar strength and volatility.",
     "ret_5d abs_ret_1d vol_20 dist_ma60 tokyo_reference_to_ny_close usd_basket_5d yen_relative_5d vol_z"),
    ("Rates & the yield curve", "US–Japan yield differences and changes in the Japanese curve.",
     "gap2y gap2y_chg_1d gap2y_chg_5d jp_slope_chg_5d gapchg_x_vixchg"),
    ("Japanese equities", "TOPIX direction and sector performance relative to TOPIX.",
     "banks_rel_5d banks_rel_20d elec_rel_5d topix_5d"),
    ("US equities & volatility", "VIX, the broad equity market, technology and semiconductor spreads.",
     "vix vix_chg_1d vix_chg_5d spy_1d spy_5d qqq_minus_spy_5d qqq_minus_spy_20d smh_minus_qqq_5d"),
    ("Commodities", "Lagged oil and gold ETF returns.","wti_5d_lagged gld_5d"),
    ("Yen positioning", "Leveraged futures positioning, report age and short-yen stress.",
     "cftc_net cftc_net_chg_4reports cftc_release_age_days pos_z short_yen_stress"),
    ("Scheduled events", "Weekends and scheduled US or Japanese policy and data releases.",
     "weekend_in_window event_in_window"),
)


@lru_cache(maxsize=1)
def model_research():
    """Load the identified model's fitted fields only; retain their original input order."""
    with (BUNDLE / "usdjpy_features.csv").open(newline="") as handle:
        fields = {r["field"]: {"name":r["field"], "order":int(r["model_order"]),
                               "source":r["upstream_series"], "formula":r["formula"]}
                  for r in csv.DictReader(handle)
                  if r["model_id"]=="nw_catboost" and r["row_kind"]=="fitted input"}
    configured = [key for _,_,keys in FAMILIES for key in keys.split()]
    if set(configured)!=fields.keys() or len(configured)!=len(fields) or {r["order"] for r in fields.values()}!=set(range(1,35)):
        raise ValueError("USD/JPY feature catalog differs from the 34 fitted CatBoost inputs")
    families = [dict(name=name, summary=summary, features=sorted((fields[k] for k in keys.split()),key=lambda r:r["order"]))
                for name,summary,keys in FAMILIES]
    with (RESEARCH / "usdjpy_replay_summary.json").open() as handle:
        replay = json.load(handle)
    cases = replay["cases"]
    control = cases["all_scores_long"]
    return dict(model="nw_catboost",feature_count=len(fields),families=families,
                repository=REPOSITORY,report_url=REPORTS+"/usdjpy_research.pdf",
                appendix_url=REPORTS+"/usdjpy_technical_appendix.pdf",
                worked=dict(decision="2026-09-30",outcome="2026-10-01",score=.35995185998657403,
                            hurdle_bp=33.70958,realized_bp=42.56806),
                threshold=float(replay["threshold"]),scored=cases["signal"]["scored"],
                scores_reproduced=replay["model_reproduction"]["predictions_verified"],
                auc={"CatBoost":.593,"XGBoost":.615,"XGBoost using own-price inputs":.552},
                cash_benchmark={"trades":0,"net_jpy":"0"},
                long_benchmark={"trades":control["trades"],"net_jpy":control["net_jpy"]})

