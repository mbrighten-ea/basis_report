"""Generate an immutable NWE basis study from the archive or a frozen snapshot."""
import argparse
import csv
from datetime import date
import hashlib
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from .catalog import MARKETS, PUBLICATIONS, BBL, GERMAN, IUK, BALANCES
from .calculations import analyse, difference
from .inputs import supplied_inputs
from .report import write_reports
from .sources import collect, delivery_months, normalize, utcnow

ROOT = Path(__file__).resolve().parents[2]


def save(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False, default=str) + "\n",
                    encoding="utf8")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_run(root, snapshot, markets, periods, inputs=None):
    months = delivery_months(periods)
    if (snapshot["schema"] != 1 or not set(markets) <= set(snapshot["markets"]) or
            not set(months) <= set(delivery_months(snapshot["periods"]))):
        raise ValueError("Frozen snapshot does not cover the requested markets or months")
    obs, sources = normalize(snapshot, markets, months)
    payload = inputs or {"records":[]}
    flows, quotes = supplied_inputs(payload, snapshot["cutoff"], months, periods, markets)
    result = analyse(snapshot, obs, markets, periods, flows)
    for p in list(result["prices"]):
        key = p["market"], p["period"]
        if p["kind"] == "archive" and key in quotes:
            quote=quotes[key]
            result["prices"].append(dict(p, kind="supplied", quote=quote["value"], reference=quote["session"],
                                         source=quote["source"], gap=difference(p["forecast"],quote["value"])))
    stamp = utcnow()
    name = "fundamentals_" + snapshot["cutoff"][:10] + "_" + stamp.replace(":","").replace("-","")
    root.mkdir(parents=True, exist_ok=True)
    target = root/name
    with TemporaryDirectory(dir=root,prefix=".preparing-") as scratch:
        folder = Path(scratch)/name
        folder.mkdir()
        save(folder/"snapshot.json", snapshot)
        save(folder/"inputs.json", payload)
        save(folder/"sources.json", sources)
        save(folder/"metrics.json", result)
        references = [dict(published=dt,title=title,url=url,quote_date=reference,tenor="2027Q1",
                           benchmarks={h:v for h,v in values.items() if h in markets},
                           verification="transcribed from EA publication",retrieved_date="2026-11-23",
                           authors="Daniela Miccoli, Michael Cullen, Matt Drinkwater, " +
                                   ("Martell Brighten, " if dt.startswith("2026-11") else "") + "Erisa Pasko")
                      for dt,title,url,reference,values in PUBLICATIONS if dt <= snapshot["cutoff"]]
        save(folder/"references.json", dict(publications=references,
             operator_sources=[{"url":url,"retrieved_date":"2026-11-23","status":"operator publication inspected"}
                               for url in (BBL,GERMAN,IUK)],
             assumptions={"flat_UK_import_profile":"illustrative, unverified at daily frequency",
                          "gas_energy_kWh_per_m3":10.8,"lng_sensitivity":"10% less national sendout; other inputs fixed",
                          "LNG_contract_firmness":"EA October assumption; independently unverified"},
             weights={m:BALANCES[m] for m in markets}))
        with (folder/"observations.csv").open("w",encoding="utf8",newline="") as f:
            w=csv.writer(f)
            w.writerow(["series","date","unit","value","role","sid","archive_cutoff"])
            for key, values in obs.items():
                meta = sources[key]
                for day,v in sorted(values.items()):
                    if meta["window"] == "month":
                        role = "forecast" if day > snapshot["cutoff"][:10] else "historical balance input"
                    elif "Firm " in key:
                        role = "published capacity"
                    elif "Nomination" in key:
                        role = "nomination"
                    elif meta["window"] == "delivery":
                        role = "maintenance schedule"
                    else:
                        role = "reported observation"
                    w.writerow([key,day,meta["unit"],v,role,meta["sid"],snapshot["cutoff"]])
        write_reports(folder,snapshot,obs,result,markets,periods)
        code=Path(__file__).parent
        rev=subprocess.check_output(["git","-C",str(ROOT),"rev-parse","HEAD"],text=True).strip()
        save(folder/"manifest.json", dict(created_at=stamp,as_of=snapshot["cutoff"],markets=markets,
             periods=periods,revision=rev,code_sha256={p.name:digest(p) for p in sorted(code.glob("*.py"))},
             artifacts={p.name:digest(p) for p in sorted(folder.iterdir())}))
        folder.rename(target)
    return target


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--as-of",required=True,type=date.fromisoformat)
    parser.add_argument("--period",nargs="+",default=["2026-12","2027Q1"],help="YYYY-MM or YYYYQn, space separated")
    parser.add_argument("--markets",nargs="+",choices=MARKETS,default=list(MARKETS))
    parser.add_argument("--snapshot",type=Path,help="Replay a saved snapshot.json, including archived quotes")
    parser.add_argument("--inputs",type=Path,help="Optional licensed daily forecasts or outright settlement legs")
    args=parser.parse_args()
    markets=list(dict.fromkeys(args.markets))
    periods=list(dict.fromkeys(args.period))
    delivery_months(periods)
    raw=(json.loads(args.snapshot.read_text(encoding="utf8")) if args.snapshot
         else collect(args.as_of.isoformat(),markets,periods))
    if raw["cutoff"][:10] != args.as_of.isoformat():
        parser.error("Requested as-of differs from frozen snapshot")
    inputs=json.loads(args.inputs.read_text(encoding="utf8")) if args.inputs else None
    print(write_run(ROOT/"outputs"/"basis",raw,markets,periods,inputs))


if __name__ == "__main__":
    main()
