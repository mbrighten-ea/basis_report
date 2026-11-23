"""Pinned research inputs and optional bounded read-only collection for v3.

Nothing is written to the operational source cache. Replay needs no connection.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
PILOT = ROOT / "outputs/norway_review/maintenance-impact_20261116"
V2 = ROOT / "outputs/norway_review/maintenance-impact-reconciliation_20261116-v2"
OUTPUT = ROOT / "outputs/norway_review/maintenance-throughput_20261116-v3"
HISTORICAL_CUTOFF = "2025-12-31T23:59:59"


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def write_json(name, value):
    OUTPUT.mkdir(exist_ok=True)
    (OUTPUT / name).write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")


def file_hash(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def preserve_inputs():
    """Take the initial receipt once, including both earlier runs and live code."""
    OUTPUT.mkdir(exist_ok=True)
    if (OUTPUT / "safety-before.json").exists():
        return
    original_paths = read_json(V2 / "safety-before.json")["files"]
    protected = {ROOT / path for path in original_paths}
    protected.update(V2.iterdir())
    protected.update((ROOT / "norway").glob("*.py"))
    protected.update((ROOT / "norway/analysis").glob("maintenance*reconciliation*.py"))
    protected.update((ROOT / "norway/tests").glob("test_maintenance_impact*.py"))
    protected.add(ROOT / "norway/field_knowledge.json")
    protected.add(ROOT / "requirements.txt")
    write_json("safety-before.json", {
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "head": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
        "files": {str(path.relative_to(ROOT)): file_hash(path) for path in sorted(protected) if path.is_file()},
    })


def fetch_records(connection, query, *, start, end, series_limit, points=-1):
    import shooju

    rows = list(connection.scroll(
        query, fields=["*"], df=start, dt=end, max_points=points,
        max_series=series_limit, serializer=shooju.pd_series,
    ))
    if len(rows) >= series_limit:
        raise ValueError("Bounded source catalogue reached its truncation limit")
    records = []
    for row in rows:
        records.append({
            "sid": row["series_id"].split("@")[0],
            "fields": row.get("fields", {}),
            "points": {str(stamp): float(value) for stamp, value in row.get("points", {}).items()},
        })
    return {"query": query, "retrieved_at": datetime.now(timezone.utc).isoformat(), "records": records}


def collect():
    from norway import sources

    preserve_inputs()
    connection = sources.connection()
    # Copy the exact stored asset spellings; the pinned Åsgard value has a
    # known encoding defect. No series identifier is constructed.
    inventory = read_json(PILOT / "results.json")["inventory"]
    assets = sorted({row["asset"] for row in inventory if row["asset"] == "Oseberg" or row["asset"].endswith("sgard")})
    asset_values = ",".join(json.dumps(asset, ensure_ascii=False) for asset in assets)
    query = (
        r"sid:gassco\past_events meta.dates_max>=2023-01-01 meta.dates_min<=2025-12-31 "
        + "source_obj.affected_asset_or_unit=(" + asset_values + ") "
        + 'NOT source_obj.event_status="Dismissed" @asof:' + HISTORICAL_CUTOFF
    )
    history_path = OUTPUT / "additional-event-records.json"
    if not history_path.exists():
        capture = fetch_records(connection, query, start="2023-01-01", end=HISTORICAL_CUTOFF, series_limit=2200)
        capture["cutoff"] = HISTORICAL_CUTOFF
        write_json(history_path.name, capture)
        print("Captured additional historical capacity records:", len(capture["records"]), flush=True)

    # Metadata discovery is bounded to the established NPD marketed-gas family.
    # No held-out values are requested, even for this identity-only catalogue.
    catalogue_path = OUTPUT / "field-catalogue.json"
    if not catalogue_path.exists():
        capture = fetch_records(
            connection, r"sid:NPD\monthly_by_field\marketed_production energy_product=natural_gas unit=bcm",
            start="2023-01-01", end=HISTORICAL_CUTOFF, series_limit=250, points=0,
        )
        write_json(catalogue_path.name, capture)
        print("Captured field identity catalogue:", len(capture["records"]), flush=True)

    names = {"ÅSGARD", "ASGARD", "MIKKEL", "MORVIN", "TRESTAKK", "HALTEN ØST", "HALTEN EAST",
             "OSEBERG", "OSEBERG SØR", "OSEBERG ØST", "TUNE", "VISUND"}
    catalogue = read_json(catalogue_path)["records"]
    selected = [row for row in catalogue if row["fields"].get("source_obj", {}).get("discovery_field_name") in names]
    field_path = OUTPUT / "pre2026-field-records.json"
    if not field_path.exists():
        records = []
        queries = []
        for identity in selected:
            query = 'sid="' + identity["sid"] + '"'
            capture = fetch_records(connection, query, start="2023-01-01", end=HISTORICAL_CUTOFF, series_limit=2)
            records.extend(capture["records"])
            queries.append(query)
        write_json(field_path.name, {"queries": queries, "retrieved_at": datetime.now(timezone.utc).isoformat(), "records": records})
        print("Captured pre-2026 fields:", [r["fields"]["source_obj"]["discovery_field_name"] for r in records], flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--collect", action="store_true", help="Read bounded additional historical sources once")
    arguments = parser.parse_args()
    if arguments.collect:
        collect()
    else:
        preserve_inputs()
