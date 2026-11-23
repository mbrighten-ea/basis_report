"""Browser-free shadow verification: independent accounting and export checks."""
from __future__ import annotations

import csv
import hashlib
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import statistics
import xml.etree.ElementTree as ET

import pandas as pd

from norway.analysis.maintenance_shadow_inputs import ROOT, V5, read_json, save_json, file_hash, git
from norway.analysis.maintenance_shadow import calculate_snapshot
from norway.analysis.maintenance_shadow_report import figures, node_rows, workbook_rows
from norway.analysis.maintenance_throughput_report import html_table, markdown_table
from norway.analysis.verify_maintenance_reconciliation import ReportParser


def close(actual, expected):
    assert actual is not None and math.isclose(actual, expected, abs_tol=1e-9, rel_tol=1e-9), (actual, expected)


def verify_accounting(result):
    """Check saved daily quantities and denominators without calling the engine."""
    days = pd.Period(result["month"]).days_in_month
    names = [row["asset"] for row in result["nodes"]]
    assert len(names) == len(set(names)) == 22
    assert result["national_additive_loss_mcm_d"] is None
    local_date = pd.Timestamp(result["as_of"]).tz_convert("Europe/Oslo").date().isoformat()
    for node in result["nodes"]:
        own = [row for row in result["daily_effects"] if row["asset"] == node["asset"]]
        assert len(own) == len({row["date"] for row in own}) == days
        assert node["calendar_days"] == days
        known = node["physical_loss_mcm_d"] is not None
        assert known == all(row["physical_loss_mcm_d"] is not None for row in own)
        if node["fixed80_loss_mcm_d"] is not None:
            close(node["fixed80_loss_mcm_d"], statistics.mean(row["fixed80_loss_mcm_d"] for row in own))
        if not known:
            assert node["delta_known_mcm_d"] is None
            assert node["assessment_reason"]
            continue
        losses = [row["physical_loss_mcm_d"] for row in own]
        close(node["physical_loss_mcm_d"], statistics.mean(losses))
        close(node["merged_unavailable_capacity_mcm_d"], statistics.mean(row["unavailable_capacity_mcm_d"] for row in own))
        for row in own:
            normal, ceiling, available = [row[key] for key in ("normal_throughput_mcm_d", "technical_capacity_mcm_d", "available_capacity_mcm_d")]
            without, with_maintenance, loss = [row[key] for key in ("production_without_maintenance_mcm_d", "production_with_maintenance_mcm_d", "physical_loss_mcm_d")]
            assert 0 <= available <= ceiling + 1e-9
            assert 0 <= with_maintenance <= min(normal, ceiling) + 1e-9
            close(without, min(normal, ceiling))
            close(loss, without - with_maintenance)
            assert -1e-9 <= loss <= without + 1e-9
            close(row["fixed80_loss_mcm_d"], .8 * row["unavailable_capacity_mcm_d"])
            assert 0 <= row["binding_fraction"] <= row["restricted_fraction"] + 1e-9 <= 1 + 2e-9
        elapsed = [row["physical_loss_mcm_d"] for row in own if row["date"] < local_date]
        remaining = [row["physical_loss_mcm_d"] for row in own if row["date"] >= local_date]
        assert node["elapsed_days"] == len(elapsed) and node["remaining_days"] == len(remaining)
        if elapsed and remaining:
            close(node["K_elapsed_mcm_d"], -statistics.mean(elapsed))
            close(node["K_remaining_mcm_d"], -statistics.mean(remaining))
            close(node["delta_known_mcm_d"], len(remaining) / days * (statistics.mean(elapsed) - statistics.mean(remaining)))
        else:
            assert node["delta_known_mcm_d"] is None
        notices = [row for row in result["notice_ledger"] if row["asset"] == node["asset"]]
        if node["asset"] != "Nyhamna":
            close(math.fsum(row["joint_asset_attribution_mcm_d"] or 0 for row in notices), node["physical_loss_mcm_d"])
        if node["workbook_embedded_deduction_mcm_d"] is not None:
            assert node["asset"] in ("Dvalin", "Visund", "Ormen Lange")
            close(node["workbook_minus_physical_mcm_d"], node["workbook_embedded_deduction_mcm_d"] - node["physical_loss_mcm_d"])
    network = result["network"]
    if network["status"] == "Conditional physical estimate":
        close(network["joint_subset_loss_mcm_d"], statistics.mean(row["joint_subset_loss_mcm_d"] for row in network["daily"]))
        close(network["incremental_plant_loss_mcm_d"], statistics.mean(row["incremental_plant_loss_mcm_d"] for row in network["daily"]))
        close(sum(network["notice_allocation_monthly_mcm_d"].values()), network["joint_subset_loss_mcm_d"])
        for row in network["daily"]:
            upstream = sum(day["physical_loss_mcm_d"] for day in result["daily_effects"] if day["date"] == row["date"] and day["asset"] in ("Ormen Lange", "Dvalin"))
            close(row["joint_subset_loss_mcm_d"], upstream + row["incremental_plant_loss_mcm_d"])
            assert row["incremental_plant_loss_mcm_d"] >= -1e-9
    positive = [row for row in result["notice_ledger"] if row["positive_restriction"]]
    assert len(positive) == result["coverage"]["positive_notices"]
    assert len({(row["event_id"], row["asset"]) for row in result["notice_ledger"]}) == len(result["notice_ledger"])
    for row in result["notice_ledger"]:
        assert row["source_ids"] and row["published_at"] and row["source_retrieved_at"]
        if row["asset"] in result["unresolved_capacity_notice_ids"]:
            node = next(node for node in result["nodes"] if node["asset"] == row["asset"])
            assert node["physical_loss_mcm_d"] is None


def verify_exports(folder, result):
    exports = {"node-summary": result["nodes"], "daily-effects": result["daily_effects"],
               "production-source-outcomes": result["production_source_outcomes"],
               "notice-ledger": result["notice_ledger"], "operating-references": list(result["operating_references"].values()),
               "production-exclusions": result["production_exclusions"], "network-daily": result["network"]["daily"]}
    for name, rows in exports.items():
        with (folder / (name + ".csv")).open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream)
            keys, actual = reader.fieldnames or [], list(reader)
        expected = [{key: json.dumps(row[key], ensure_ascii=False) if isinstance(row.get(key), (dict, list)) else
                     "" if row.get(key) is None else str(row[key]) for key in keys} for row in rows]
        assert actual == expected, name
    assert read_json(folder / "coverage.json") == result["coverage"]
    assert read_json(folder / "assumptions.json") == result["assumptions"]
    return len(exports)


def verify_report(folder, result):
    html = (folder / "report.html").read_text(encoding="utf-8")
    review = (folder / "review.md").read_text(encoding="utf-8")
    parser = ReportParser()
    parser.feed(html)
    assert not parser.stack
    for link in parser.links:
        assert not link.startswith(("http:", "https:", "//")), link
        if not link.startswith("#"):
            assert (folder / link).is_file(), link
    charts = read_json(folder / "charts.json")
    assert charts == {name: json.loads(figure.to_json()) for name, figure in figures(result).items()}
    active = [row for row in result["nodes"] if row["active"] is True]
    assessed = [row for row in active if row["physical_loss_mcm_d"] is not None]
    for trace, node in zip(charts["daily-timeline"]["data"], assessed):
        own = [row for row in result["daily_effects"] if row["asset"] == node["asset"]]
        assert trace["x"] == [row["date"] for row in own]
        assert trace["y"] == [row["physical_loss_mcm_d"] for row in own]
        assert trace["line"]["dash"] == ("solid" if node["scope_classification"] == "Physical estimate" else "dash")
    comparator = charts["physical-fixed80"]["data"]
    assert comparator[0]["x"] == comparator[1]["x"] == [row["asset"] for row in active]
    assert comparator[0]["y"] == [row["fixed80_loss_mcm_d"] for row in active]
    assert comparator[1]["y"] == [row["physical_loss_mcm_d"] for row in active]
    mechanism = charts["binding-mechanism"]
    if assessed:
        buttons = mechanism["layout"]["updatemenus"][0]["buttons"]
        assert len(buttons) == len(assessed)
        for button in buttons:
            assert len(button["args"][0]["visible"]) == len(mechanism["data"])
            assert sum(button["args"][0]["visible"]) == 5
    for name, figure in figures(result).items():
        assert name in parser.ids
        assert figure.to_json().replace("</", "<\\/") in html
    tables = read_json(folder / "report-tables.json")
    assert tables["nodes"] == node_rows(result) and tables["workbook"] == workbook_rows(result)
    headers = ["Node", "Assessment", "Physical loss", "Fixed80", "Signed change", "Reference month", "Reference age days", "Reason / assumption"]
    assert html_table(headers, tables["nodes"]) in html
    assert markdown_table(headers, tables["nodes"]) in review
    source_headers = ["Field", "Retrieval outcome", "Latest observation", "Missing completed months", "Source retrieved", "Analysis as-of", "Publication vintage"]
    source_rows = [[row["field"], row["retrieval_outcome"], row["latest_observation_month"], ", ".join(row["missing_completed_months"] or []),
                    row["retrieved_at"], row["analysis_as_of"], row["publication_vintage"] or "Unverified"] for row in result["production_source_outcomes"]]
    assert html_table(source_headers, source_rows) in html
    assert markdown_table(source_headers, source_rows) in review
    outcome = result["production_refresh_summary"]
    for phrase in (f"{outcome['successful_retrievals']} successful retrievals", f"{outcome['failed_with_fallback']} failures with dated fallback"):
        assert phrase in html and phrase in review
    for word in ("non-binding", "conditional", "not assessed", "Oseberg", "strict", "source", "national", "elapsed", "fixed80"):
        assert word.lower() in html.lower() and word.lower() in review.lower(), word
    assert "Plotly.newPlot" in html and "plotly.js" in html
    # Plotly's bundled Unicode-sanitising regular expression intentionally
    # contains U+FFFD; check visible report text, not vendor JavaScript literals.
    assert "\ufffd" not in html.split("</main>")[0] and "\ufffd" not in review
    return len(charts)


def verify_run(folder):
    folder = Path(folder)
    result, snapshot = read_json(folder / "results.json"), read_json(folder / "raw-snapshot.json")
    assert result["reproduction"]["raw_snapshot_sha256"] == file_hash(folder / "raw-snapshot.json")
    calculated = {key: value for key, value in result.items() if key != "reproduction"}
    assert calculate_snapshot(snapshot) == calculated, "Saved capture failed deterministic offline replay"
    sources = result["production_source_outcomes"]
    assert result["production_refresh_summary"]["sources"] == len(snapshot["production"])
    assert result["production_refresh_summary"]["failed_with_fallback"] == sum(source["fallback"] for source in snapshot["production"])
    assert result["production_refresh_summary"]["successful_retrievals"] == sum(row["retrieval_outcome"] in ("success", "legacy_recorded_success") for row in sources)
    for source, row in zip(snapshot["production"], sources):
        assert row["retrieved_at"] == source["retrieved_at"] and row["analysis_as_of"] == snapshot["as_of"]
        assert row["latest_observation_month"] == max(stamp[:7] for record in source["records"] for stamp in record["points"])
        attempt = source.get("source_attempt")
        if attempt and attempt["outcome"] == "success":
            assert not source["fallback"]
            digest = hashlib.sha256(json.dumps(source["records"], sort_keys=True, ensure_ascii=False, allow_nan=False).encode()).hexdigest()
            assert digest == attempt["response"]["records_sha256"]
        elif attempt:
            assert source["fallback"] and source["retrieved_at"] == attempt["fallback_retrieved_at"]
    dornum = [row for row in result["notice_ledger"] if row["event_id"] == "2026-136"]
    if dornum:
        assert all(row["capacity_scope"] == "Route/exit capacity" and row["standalone_physical_loss_mcm_d"] is None for row in dornum)
        assert "2026-136" in result["coverage"]["separate_route_exit_notice_ids"]
        assert "2026-136" not in result["coverage"]["unmapped_notice_ids"]
    # Independently account for the most recent raw notices, including rejected
    # triplets and zero/signed records. No source notice disappears behind a
    # successful physical estimate at the same node.
    raw_latest = {}
    start = pd.Timestamp(snapshot["month"] + "-01", tz="Europe/Oslo").tz_convert("UTC")
    end = (start.tz_convert("Europe/Oslo") + pd.DateOffset(months=1)).tz_convert("UTC")
    for record in snapshot["events"]["records"]:
        meta = record["fields"]["source_obj"]
        if pd.Timestamp(meta["publication_date_time"]) > pd.Timestamp(snapshot["as_of"]):
            continue
        key = (meta["event_id"], meta["affected_asset_or_unit"])
        revision = int(meta["revision"])
        if key not in raw_latest or revision > raw_latest[key][0]:
            raw_latest[key] = (revision, meta, [])
        if revision == raw_latest[key][0]:
            raw_latest[key][2].extend(pd.to_datetime(list(record["points"]), utc=True))
    expected = {(key[0], key[1], revision) for key, (revision, meta, stamps) in raw_latest.items()
                if meta.get("event_status") != "Dismissed" and
                (not stamps or (max(stamps) + pd.Timedelta(hours=1) > start and min(stamps) < end))}
    actual = {(row["event_id"], row["source_metadata"]["affected_asset_or_unit"], row["revision"]) for row in result["notice_ledger"]}
    assert expected == actual, (expected - actual, actual - expected)
    verify_accounting(result)
    csv_count = verify_exports(folder, result)
    continuity = "Not a pinned-v5 run; offline replay checked"
    if snapshot["mode"] == "pinned_v5_replay":
        old = {row["asset"]: row for row in read_json(V5 / "results.json")["assets"]}
        for node in result["nodes"]:
            expected = old[node["asset"]]["snapshot_physical_loss_mcm_d"]
            if expected is not None:
                close(node["physical_loss_mcm_d"], expected)
        assert result["coverage"]["positive_notices"] == 24
        assert result["coverage"]["covered_positive_notices"] == 16
        continuity = "All six selected v5 snapshot losses and coverage reproduced"
    save_json(folder / "verification.json", {"status": "Checks in progress"})
    chart_count = verify_report(folder, result)
    if (folder / "refresh-reconciliation.json").is_file():
        from norway.analysis.maintenance_refresh_evidence import reconcile
        assert reconcile(folder) == read_json(folder / "refresh-reconciliation.json")
    before = read_json(folder / "safety-before.json")
    changed = [name for name, digest in before["files"].items() if not (ROOT / name).is_file() or file_hash(ROOT / name) != digest]
    assert not changed, changed
    assert before["head"] == git("rev-parse", "HEAD")
    assert before["branch"] == git("branch", "--show-current")
    save_json(folder / "safety-after.json", {"checked_at": datetime.now(timezone.utc).isoformat(),
              "protected_files_unchanged": len(before["files"]), "changed_files": changed, "head_unchanged": True,
              "branch_unchanged": True, "index_unchanged": True,
              "git_status_unchanged": before["status"] == git("status", "--short", "--branch")})
    receipt = {"status": "Passed", "verified_at": datetime.now(timezone.utc).isoformat(),
               "csv_tables_checked": csv_count, "interactive_charts_checked": chart_count,
               "protected_files_unchanged": len(before["files"]), "continuity": continuity,
               "checks": ["Captured raw inputs reproduce results offline without retrieval", "22 nodes; unknown losses remain null",
                          "Daily/monthly, signed elapsed/remaining, notice attribution and network subset reconcile independently",
                          "CSV, JSON, HTML tables and interactive chart data/controls agree; offline assets and links exist",
                          "Earlier runs, core, operational inputs, workbook, HEAD, branch and index unchanged"],
               "browser_rendered": False, "historical_fitting_or_scoring": False, "operational_integration": False,
               "limits": ["Publication vintages unverified", "Conditional scope and lagged references remain analyst decisions",
                          "Final rendered visual acceptance belongs to user"], "tests_evidence": "See tests.xml when supplied; this receipt does not imply an unexecuted test run"}
    test_files = list(folder.glob("*tests.xml"))
    if test_files:
        suites = [suite for path in test_files for suite in ET.parse(path).getroot().iter("testsuite")]
        tests = {key: sum(int(suite.get(key, 0)) for suite in suites) for key in ("tests", "failures", "errors", "skipped")}
        assert tests["tests"] > 0 and tests["failures"] == tests["errors"] == tests["skipped"] == 0
        receipt.update({"tests": tests, "tests_evidence": [path.name for path in test_files]})
    save_json(folder / "verification.json", receipt)
    code_names = ["maintenance_shadow.py", "maintenance_shadow_inputs.py", "maintenance_shadow_report.py", "verify_maintenance_shadow.py", "maintenance_throughput.py", "maintenance_refresh_evidence.py"]
    code = [ROOT / "norway/analysis" / name for name in code_names] + [ROOT / "norway/tests" / name for name in ("test_maintenance_shadow.py", "test_maintenance_refresh.py")]
    save_json(folder / "manifest.json", {"head": before["head"], "branch": before["branch"],
              "code": {path.relative_to(ROOT).as_posix(): file_hash(path) for path in code if path.exists()},
              "checkpoint_sha256": file_hash(ROOT / "docs/norwegian-review.md"),
              "outputs": {path.name: file_hash(path) for path in folder.iterdir() if path.is_file() and path.name != "manifest.json"}})
    return receipt
