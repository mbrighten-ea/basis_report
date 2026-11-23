"""Pinned v4 inputs, protection receipt and optional bounded source collection."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import subprocess

from norway.analysis.maintenance_throughput_inputs import ROOT, PILOT, V2, OUTPUT as V3, read_json, file_hash, fetch_records

OUTPUT = ROOT / "outputs/norway_review/maintenance-coverage_20261117-v4"
SNAPSHOT_CUTOFF = "2026-11-16T11:35:22"


def save(name, value):
    OUTPUT.mkdir(exist_ok=True)
    (OUTPUT / name).write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")


def protect():
    """Record protection before extending the shared experimental core."""
    if (OUTPUT / "safety-before.json").exists():
        return
    protected = {ROOT / path for path in read_json(V3 / "safety-before.json")["files"]}
    for folder in (PILOT, V2, V3):
        protected.update(path for path in folder.iterdir() if path.is_file())
    protected.update((ROOT / "norway/analysis").glob("*throughput*.py"))
    protected.update((ROOT / "norway/tests").glob("*throughput*.py"))
    core = ROOT / "norway/analysis/maintenance_throughput.py"
    protected.discard(core)  # Authorised backward-compatible candidate extension.
    save("safety-before.json", {
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "head": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
        "files": {str(path.relative_to(ROOT)): file_hash(path) for path in sorted(protected)},
        "authorised_core_extension": {"path": str(core.relative_to(ROOT)), "before_sha256": file_hash(core)},
        "checkpoint_before_sha256": file_hash(ROOT / "docs/norwegian-review.md"),
    })


def collect():
    """Request exact discovered identities; split scoring and descriptive data."""
    from norway import sources

    protect()
    catalogue = read_json(V3 / "field-catalogue.json")["records"]
    names = {"VISUND", "OSEBERG", "OSEBERG SØR", "OSEBERG ØST", "TUNE", "ORMEN LANGE", "DVALIN", "AASTA HANSTEEN"}
    identities = {row["fields"].get("source_obj", {}).get("discovery_field_name"): row for row in catalogue}
    assert names <= identities.keys()
    connection = None
    for filename, selected, start, end, asof in (
        ("earlier-production-pre2026-revised.json", names, "2021-01-01", "2025-12-31T23:59:59", None),
        ("satellite-production-descriptive.json", {"OSEBERG SØR", "OSEBERG ØST", "TUNE"}, "2026-01-01", "2026-08-31T23:59:59", SNAPSHOT_CUTOFF),
    ):
        if (OUTPUT / filename).exists():
            continue
        if connection is None:
            connection = sources.connection()
        records, queries = [], []
        for name in sorted(selected):
            query = 'sid="' + identities[name]["sid"] + '"'
            if asof:
                query += " @asof:" + asof
            capture = fetch_records(connection, query, start=start, end=end, series_limit=2)
            records.extend(capture["records"])
            queries.append(query)
        save(filename, {"queries": queries, "date_from": start, "date_to": end, "asof": asof,
                        "purpose": "Descriptive only; never fitting/scoring" if "descriptive" in filename else "Pre-2026 operating/seasonal references; existing pinned observations take priority",
                        "retrieved_at": datetime.now(timezone.utc).isoformat(), "records": records})
        print(filename, len(records), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--collect", action="store_true")
    arguments = parser.parse_args()
    protect()
    if arguments.collect:
        collect()
