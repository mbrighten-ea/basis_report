"""V5 read-only captures, pinned inputs and preservation receipts."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import subprocess

from norway.analysis.maintenance_coverage_inputs import OUTPUT as V4
from norway.analysis.maintenance_throughput_inputs import ROOT, PILOT, V2, OUTPUT as V3, read_json, file_hash, fetch_records

OUTPUT = ROOT / "outputs/norway_review/maintenance-states_20261117-v5"


def git(*arguments):
    return subprocess.check_output(["git", "-c", "safe.directory=" + ROOT.as_posix(), *arguments], cwd=ROOT, text=True).strip()


def save(name, value):
    OUTPUT.mkdir(exist_ok=True)
    (OUTPUT / name).write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")


def protect():
    if (OUTPUT / "safety-before.json").exists():
        return
    paths = {ROOT / path for path in read_json(V4 / "safety-before.json")["files"]}
    paths.update(path for folder in (PILOT, V2, V3, V4) for path in folder.iterdir() if path.is_file())
    paths.update((ROOT / "norway/analysis").glob("maintenance_*coverage*.py"))
    paths.update((ROOT / "norway/analysis").glob("verify_maintenance_coverage.py"))
    paths.update((ROOT / "norway/tests").glob("test_maintenance_coverage.py"))
    core = ROOT / "norway/analysis/maintenance_throughput.py"
    paths.discard(core)
    save("safety-before.json", {"captured_at": datetime.now(timezone.utc).isoformat(), "head": git("rev-parse", "HEAD"),
                              "branch": git("branch", "--show-current"), "status": git("status", "--short", "--branch"),
                              "files": {str(path.relative_to(ROOT)): file_hash(path) for path in sorted(paths)},
                              "authorised_core_extension": {"path": str(core.relative_to(ROOT)), "before_sha256": file_hash(core)},
                              "checkpoint_before_sha256": file_hash(ROOT / "docs/norwegian-review.md")})


def collect():
    """Exact discovered field identities; historical/scenario captures separated."""
    from norway import sources

    connection = sources.connection()
    catalogue = read_json(V3 / "field-catalogue.json")["records"]
    needed = {"VISUND", "TROLL", "OSEBERG", "OSEBERG SØR", "OSEBERG ØST", "TUNE", "ÅSGARD", "MIKKEL", "MORVIN",
              "TRESTAKK", "HALTEN ØST", "KRISTIN", "TYRIHANS", "MARIA", "NJORD", "HYME", "BAUGE", "FENJA", "DVALIN", "ORMEN LANGE", "AASTA HANSTEEN"}
    selected = [row for row in catalogue if row["fields"].get("source_obj", {}).get("discovery_field_name") in needed]
    assert {row["fields"]["source_obj"]["discovery_field_name"] for row in selected} == needed
    for filename, start, end, purpose in (
        ("production-historical-pre2026.json", "2021-01-01", "2025-12-31T23:59:59", "Revised pre-2026 only; existing v3/v4 overlapping observations retain precedence"),
        ("production-refresh-descriptive.json", "2025-01-01", "2026-10-31T23:59:59", "Descriptive current operating references only; no 2026 fitting/scoring"),
    ):
        if (OUTPUT / filename).exists():
            continue
        records, queries = [], []
        for identity in selected:
            query = 'sid="' + identity["sid"] + '"'
            captured = fetch_records(connection, query, start=start, end=end, series_limit=2)
            records.extend(captured["records"])
            queries.append(query)
        save(filename, {"date_from": start, "date_to": end, "purpose": purpose, "asof": None,
                        "retrieved_at": datetime.now(timezone.utc).isoformat(), "queries": queries, "records": records})
        print(filename, len(records), flush=True)
    discovery_path = OUTPUT / "production-definition-discovery.json"
    if not discovery_path.exists():
        captures = []
        for field in ("Njord", "Kristin", "Asgard"):
            for definition in ("gross", "injection"):
                query = f"sid:NPD {field} {definition}"
                capture = fetch_records(connection, query, start="2021-01-01", end="2025-12-31", series_limit=100, points=0)
                captures.append(capture)
        save(discovery_path.name, {"captures": captures, "scope": "Bounded targeted definition discovery only; broad query reached 600-series limit and was discarded"})
        print(discovery_path.name, sum(len(row["records"]) for row in captures), flush=True)
    if not (OUTPUT / "group-gross-descriptive.json").exists():
        captures = []
        for field in ("ÅSGARD", "MIKKEL", "MORVIN", "TRESTAKK", "HALTEN ØST", "KRISTIN", "TYRIHANS", "MARIA", "NJORD", "HYME", "BAUGE", "FENJA"):
            query = 'sid:NPD source_obj.aspect=gas-gross source_obj.discovery_field_name="' + field + '"'
            captures.append(fetch_records(connection, query, start="2025-01-01", end="2026-08-31T23:59:59", series_limit=5))
        save("group-gross-descriptive.json", {"captures": captures, "purpose": "Gross/marketed definition diagnostic only, not field-node inlet equivalence or historical scoring"})
    if not (OUTPUT / "troll-events-pre2026.json").exists():
        query = (r'sid:gassco\past_events meta.dates_max>=2023-01-01 meta.dates_min<=2025-12-31 '
                 'source_obj.affected_asset_or_unit="Troll" NOT source_obj.event_status="Dismissed" @asof:2025-12-31T23:59:59')
        capture = fetch_records(connection, query, start="2023-01-01", end="2025-12-31T23:59:59", series_limit=1500)
        capture["cutoff"] = "2025-12-31T23:59:59"
        save("troll-events-pre2026.json", capture)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--collect", action="store_true")
    args = parser.parse_args()
    protect()
    if args.collect:
        collect()
