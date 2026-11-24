"""Read retained inputs and capture a bounded set of extra Shooju evidence."""

import argparse
import gzip
import json
from pathlib import Path

from norway.analysis.maintenance_throughput_inputs import ROOT, fetch_records, read_json

BASE = ROOT / "outputs/norway_review"
PRODUCTION = BASE / "maintenance-states_20261117-v5/production-historical-pre2026.json"
FLOW_CATALOGUE = BASE / "maintenance-universe_20261117-v8/gassco-flow-catalogue.json"
ARCHIVE = (
    BASE / "maintenance-impact_20261116/historical-event-records.json",
    BASE / "maintenance-throughput_20261116-v3/additional-event-records.json",
    BASE / "maintenance-states_20261117-v5/troll-events-pre2026.json",
)
OUTCOME_CUTOFF = "2025-12-31T23:59:59"
ORIGINS = {"2024-05": "2024-04-30T21:59:59", "2025-11": "2025-10-31T22:59:59"}
NATIONAL = r"NPD\monthly_total\Gas - saleable"


def read_capture(path):
    with gzip.open(path, "rt", encoding="utf-8") as stream:
        return json.load(stream)


def collect(*, dismissals_only=False):
    from norway.sources import connection

    conn = connection()
    captures = {}

    def query(key, sjql, start, end, limit, *, points=-1):
        try:
            capture = fetch_records(conn, sjql, start=start, end=end, series_limit=limit, points=points)
            capture["status"] = "returned" if capture["records"] else "empty"
        except (ConnectionError, TimeoutError, ValueError, OSError) as error:
            capture = {"status": type(error).__name__, "records": []}
        capture.update(query=sjql, start=start, end=end, series_limit=limit)
        captures[key] = capture
        print(key, capture["status"], len(capture["records"]), flush=True)

    def events(key, asset, start, end, origin):
        base = rf'sid:gassco\past_events meta.dates_max>={start[:10]} meta.dates_min<={end[:10]}'
        query(key, f'{base} source_obj.affected_asset_or_unit="{asset}" @asof:{origin}', start, end, 700)

    if dismissals_only:
        # The retained archives filtered these out, so an older active revision
        # can otherwise be mistaken for the state after cancellation.
        query("retained archive dismissals",
              'sid:gassco\\past_events meta.dates_max>=2023-12-31 meta.dates_min<=2025-12-31 '
              'source_obj.affected_asset_or_unit=(Visund,"Ormen Lange",Nyhamna,Oseberg,Troll) '
              f'source_obj.event_status="Dismissed" @asof:{OUTCOME_CUTOFF}',
              "2023-12-31", OUTCOME_CUTOFF, 700)
        return captures

    # Targeted additions supply the missing upstream and downstream schedules.
    for asset in ("Dvalin", "Aasta Hansteen", "Kollsnes"):
        for year in (2024, 2025):
            events(f"{asset}/{year}", asset, f"{year-1}-12-31", f"{year}-12-31T23:59:59", OUTCOME_CUTOFF)

    catalogued = read_json(PRODUCTION)["records"]
    sids = {record["fields"]["source_obj"]["discovery_field_name"]: record["sid"] for record in catalogued}
    for month, origin in ORIGINS.items():
        year = month[:4]
        month_end = "2024-06-01" if month == "2024-05" else "2025-12-01"
        month_start = "2024-04-30" if month == "2024-05" else "2025-10-31"
        assets = '("Visund","Troll","Nyhamna","Ormen Lange","Dvalin","Aasta Hansteen","Kollsnes")'
        sjql = (rf'sid:gassco\past_events meta.dates_max>={month_start} meta.dates_min<={month_end} '
                f'source_obj.affected_asset_or_unit={assets} @asof:{origin}')
        query(f"origin notices/{month}", sjql, month_start, month_end, 350)
        for field in ("TROLL", "VISUND", "ORMEN LANGE"):
            query(f"origin production/{month}/{field}", f'sid="{sids[field]}" @asof:{origin}',
                  f"{int(year)-2}-01-01", month_start, 4)

    query("national marketed gas", f'sid="{NATIONAL}"', "2024-01-01", "2025-12-31", 4)
    for asset in ("Nyhamna", "Kollsnes"):
        query(f"throughput catalogue/{asset}", f"{asset} throughput", "2024-01-01", "2025-12-31", 35, points=0)
    return captures


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="New gzip JSON evidence file")
    parser.add_argument("--dismissals-only", action="store_true")
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Choose a new capture path")
    captures = collect(dismissals_only=args.dismissals_only)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(args.output, "xt", encoding="utf-8") as stream:
        json.dump(captures, stream, ensure_ascii=False, allow_nan=False)


if __name__ == "__main__":
    main()
