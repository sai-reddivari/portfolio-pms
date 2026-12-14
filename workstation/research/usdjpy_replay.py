"""Reproduce an out-of-sample signal diagnostic from a private USD/JPY submission.

Dated probability scores are retrospective. Paper fills reference the next Tokyo fix and
New York close. No broker, prediction or order endpoints are called. Inputs are read-only.
"""
import argparse
import csv
import hashlib
import json
from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta
from decimal import Decimal as D
from pathlib import Path
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
TOKYO = ZoneInfo("Asia/Tokyo")
SEED = D(1_500_000)
SIZE = D(1_000)
FEE = D(10)
PRIMARY_SPREAD = D(".04")
SOURCE = {
    "scores": ("data_review/data/results/reserved_year/predictions/nw_catboost.csv","885e1822bcf34b0ffc2fe31b69906246d59a3276156c4bee8f13b51187eb7cea"),
    "manifest": ("data_review/data/results/reserved_year/frozen/frozen_manifest.json","21204e651700664726a98621e9e7470772afbd44192313d3c690192dba74bdbb"),
    "model": ("data_review/data/results/reserved_year/frozen/nw_catboost.joblib","fbc6a19d885978ea28134f3cc90b3714c15b51d96ae04abf2a6a43cd7f1999d5"),
    "fx_sessions": ("data_review/data/aligned/reserved/usdjpy_5pm_et_label_reserved.csv","ea6cd29547307894062818e8970758203cd848d9fdfe7afd9fbe083e1f9680db"),
    "tokyo": ("data_review/data/aligned/reserved/jpy_sources_reserved.csv","7008a24b1373de018c8fee27bfbff726c28c730b6a8a8948a523f1b6aca443cc"),
}


def read_csv(path):
    with path.open(newline="") as handle:
        return list(csv.DictReader(handle))


def index_unique(rows,key):
    by={r[key]:r for r in rows}
    if len(rows)!=len(by):
        raise ValueError(f"Duplicate source key {key}")
    return by


def sources(root):
    paths={}
    for name,(rel,expected) in SOURCE.items():
        p=root/rel
        if hashlib.sha256(p.read_bytes()).hexdigest()!=expected:
            raise ValueError(f"Input hash differs from the original submission: {rel}")
        paths[name]=p
    meta=json.loads(paths["manifest"].read_text())["models"]["nw_catboost"]
    threshold=D(str(meta["threshold_choice"]["threshold"]))
    pred=index_unique(read_csv(paths["scores"]),"decision_date")
    labels=index_unique(read_csv(paths["fx_sessions"]),"decision_date")
    fixes=index_unique([r for r in read_csv(paths["tokyo"]) if r["series_id"]=="jpy.boj_usdjpy_17_mid"],"observation_date")
    valid={k:v for k,v in labels.items() if min(pred)<=k<=max(pred) and v["next_date"]}
    if set(pred)-valid.keys() or any(pred[k]["y"]!=valid[k]["positive_return"] for k in pred):
        raise ValueError("Prediction/label key mismatch")
    return threshold,pred,valid,fixes


def replay(threshold,pred,sessions,fixes,spread,*,allow_reentry=False,all_long=False):
    cash=peak=SEED
    worst_dd=D(0)
    transitions=Counter()
    pnl_by_quarter=defaultdict(lambda: D(0))
    booked=[]
    audit=[]
    last_exit=None
    for day,r in sorted(sessions.items()):
        f=pred.get(day)
        target=r["next_date"]
        decision=datetime.combine(date.fromisoformat(day),time(17,5),ET)
        entry=datetime.combine(date.fromisoformat(target),time(17),TOKYO)
        exit_at=datetime.combine(date.fromisoformat(target),time(17),ET)
        # A date-only observation uses a precommitted fixing, even if the source publishes later.
        if not decision < entry < exit_at:
            raise ValueError("Invalid ordering of decision, Tokyo fixing and NY close")
        if f is None:
            reason="NO_ELIGIBLE_FORECAST"
        elif day==last_exit and not allow_reentry:
            reason="EXIT_SESSION_COOLDOWN"
        elif not all_long and D(f["p"])<threshold:
            reason="BELOW_THRESHOLD"
        elif target not in fixes:
            reason="NO_TOKYO_FIX"
        else:
            fix=fixes[target]
            if datetime.fromisoformat(fix["observation_time"])!=entry:
                raise ValueError("Unexpected Tokyo observation clock")
            entry_mid=D(fix["value"])
            exit_mid=D(r["next_close_px"])
            if target in sessions and exit_mid!=D(sessions[target]["close"]):
                raise ValueError("Inconsistent NY closing price for "+target)
            ask=entry_mid+spread/2
            bid=exit_mid-spread/2
            if SIZE*ask+FEE>cash:
                raise ValueError("Insufficient JPY in fixed-size strategy")
            gross=SIZE*(exit_mid-entry_mid)
            net=SIZE*(bid-ask)-2*FEE
            cash+=net
            pnl_by_quarter[f["quarter"]]+=net
            peak=max(cash,peak)
            worst_dd=min(worst_dd,(cash/peak-1)*100)
            last_exit=target
            booked.append(dict(decision=day,score=f["p"],target_session=target,decision_at=decision.isoformat(),
                entered_at=entry.isoformat(),exited_at=exit_at.isoformat(),tokyo_published=fix["available_time"],
                units_usd=str(SIZE),entry_reference_jpy_per_usd=str(entry_mid),simulated_ask=str(ask),
                exit_reference_jpy_per_usd=str(exit_mid),simulated_bid=str(bid),gross_jpy=gross,
                fees_jpy=2*FEE,spread_cost_jpy=SIZE*spread,net_jpy=net,
                net_usd_at_exit=net/exit_mid,ending_jpy=cash,quarter=f["quarter"]))
            reason="REFERENCE_ROUND_TRIP"
        transitions[reason]+=1
        audit.append(dict(decision=day,status=reason))
    first=min(sessions); last=max(sessions)
    final_fx=D(sessions[last]["next_close_px"])
    gross=sum((t["gross_jpy"] for t in booked),D(0))
    end_account_usd=cash/final_fx
    return {
        "decisions":len(sessions),"scored":len(pred),"trades":len(booked),"signals_at_or_above_threshold":sum(D(f["p"])>=threshold for f in pred.values()),
        "first_entry":booked[0]["target_session"] if booked else None,"last_exit":last_exit,
        "decision_status":dict(sorted(transitions.items())),"starting_jpy":SEED,"ending_jpy":cash,"gross_jpy":gross,
        "commission_jpy":len(booked)*2*FEE,"spread_jpy":SIZE*spread*len(booked),"net_jpy":cash-SEED,
        "net_pct_initial_jpy":(cash/SEED-1)*100,"max_closed_day_drawdown_pct":worst_dd,
        "positive_net_round_trips":sum(t["net_jpy"]>0 for t in booked),"negative_net_round_trips":sum(t["net_jpy"]<0 for t in booked),
        "realized_usd_translated_at_each_exit":sum((t["net_usd_at_exit"] for t in booked),D(0)),
        "starting_jpy_cash_in_usd":SEED/D(sessions[first]["close"]),"ending_account_in_usd":end_account_usd,
        "ending_jpy_cash_comparator_in_usd":SEED/final_fx,"relative_pnl_in_usd_at_final_fx":(cash-SEED)/final_fx,
        "net_pnl_by_decision_quarter_jpy":dict(sorted(pnl_by_quarter.items())),
        "hours_exposed":sum((datetime.fromisoformat(t["exited_at"])-datetime.fromisoformat(t["entered_at"])).total_seconds()/3600 for t in booked),
    },{"decisions":audit,"trades":booked}


def encode(value):
    if isinstance(value,D):
        return format(value.quantize(D(".000001")),"f")
    raise TypeError(type(value).__name__)


def verify_model(root,features_path,pred):
    """Optionally rescore all primary cases in the original CatBoost environment."""
    from catboost import CatBoostClassifier
    base=root/"data_review/data/results/reserved_year"
    info=json.loads((base/"frozen/frozen_manifest.json").read_text())["models"]["nw_catboost"]
    native=base/"frozen/nw_catboost.cbm"
    if hashlib.sha256(native.read_bytes()).hexdigest()!=info["files"]["native"]["sha256"]:
        raise ValueError("Unexpected native model artifact")
    expected="ab1f421e6cf1bd1e17caf98670bdfc575e35ee26ea9c6f6449ed53aa75d9fb7c"
    if hashlib.sha256(features_path.read_bytes()).hexdigest()!=expected:
        raise ValueError("Unexpected private feature snapshot")
    features=index_unique(read_csv(features_path),"decision_date")
    model=CatBoostClassifier()
    model.load_model(str(native))
    names=info["features"]
    if model.feature_names_!=names or model.tree_count_!=18 or len(names)!=34:
        raise ValueError("Frozen model shape differs from the submission")
    rows=[[float(features[day][k]) for k in names] for day in pred]
    estimates=model.predict_proba(rows)
    diff=max(abs(float(f["p"])-estimate[1]) for f,estimate in zip(pred.values(),estimates))
    if diff>1e-12:
        raise ValueError(f"Saved predictions disagree with the model by {diff}")
    return {"predictions_verified":len(rows),"max_absolute_error":float(diff),"ordered_inputs":len(names),
            "trees":model.tree_count_,"feature_sha256":expected}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--research-root",type=Path,required=True)
    p.add_argument("--summary",type=Path,help="Write aggregate metrics to this path")
    p.add_argument("--private-audit",type=Path,help="Optional decision/fill trace. Keep local to the licensed project")
    p.add_argument("--verify-model-on",type=Path,help="Optional original private full feature CSV; requires CatBoost")
    args=p.parse_args()
    threshold,pred,labels,fixes=sources(args.research_root)
    result={"version":1,"study":"Reserved primary cohort; delayed Tokyo fixing reference-price simulation",
            "first_decision":min(labels),"last_decision":max(labels),"last_observed_exit_endpoint":max(v["next_date"] for v in labels.values()),
            "threshold":str(threshold),"base_full_spread_jpy_per_usd":str(PRIMARY_SPREAD),"fee_jpy_per_side":str(FEE),
            "funded_size_usd":str(SIZE),"source_sha256":{x:sha for x,(path,sha) in SOURCE.items()},"cases":{}}
    if args.verify_model_on:
        result["model_reproduction"]=verify_model(args.research_root,args.verify_model_on,pred)
    for key,cooldown,all_long,spread in [
        ("signal",True,False,PRIMARY_SPREAD),("signal_allow_reentry",False,False,PRIMARY_SPREAD),
        ("all_scores_long",True,True,PRIMARY_SPREAD),("all_scores_long_allow_reentry",False,True,PRIMARY_SPREAD),
        ("signal_zero_spread",True,False,D(0)),("signal_two_pip_spread",True,False,D(".02")),
        ("signal_ten_pip_spread",True,False,D(".10"))]:
        summary,audit=replay(threshold,pred,labels,fixes,spread,allow_reentry=not cooldown,all_long=all_long)
        result["cases"][key]=summary
        if key=="signal" and args.private_audit:
            args.private_audit.write_text(json.dumps(audit,indent=2,default=encode)+"\n")
    text=json.dumps(result,indent=2,default=encode)+"\n"
    if args.summary:
        args.summary.write_text(text)
    else:
        print(text,end="")


if __name__=="__main__":
    main()
