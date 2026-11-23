"""Independent v5 reconciliation, continuity, report and preservation checks."""
from __future__ import annotations

from collections import Counter
import csv
from datetime import datetime, timezone
from importlib.metadata import version
import json
import math
import statistics
import xml.etree.ElementTree as ET

from norway.analysis.maintenance_states_inputs import OUTPUT, ROOT, PILOT, V2, V3, V4, read_json, save, file_hash, git
from norway.analysis.maintenance_states_report import figures, metric_rows, coverage_rows, examples, selected_monthly
from norway.analysis.maintenance_throughput_report import html_table
from norway.analysis.maintenance_throughput import normal_throughput, error_statistics
from norway.analysis.verify_maintenance_coverage import verify_snapshot
from norway.analysis.verify_maintenance_reconciliation import ReportParser, close


def verify_inventory(result):
    assert len(result["assets"]) == len({row["asset"] for row in result["assets"]}) == 22
    active = [row for row in result["assets"] if row["notice_count"]]
    assert len(active) == 10 and sum(row["notice_count"] for row in active) == 24
    assert Counter(row["classification"] for row in active) == {"Physical estimate": 1, "Conditional physical estimate": 5, "Not assessed": 4}
    expected = {row["event_id"] for row in read_json(V2 / "results.json")["inventory"]}
    assert {row["event_id"] for row in result["notice_ledger"]} == expected
    for row in result["assets"]:
        assert row["reason"] and row["capacity_definition"] and row["dependencies"]
        assert row["additive_national_effect"] is None
        if row["classification"] == "Not assessed":
            assert row["snapshot_physical_loss_mcm_d"] is None
    for row in result["notice_ledger"]:
        assert row["unit"] == "mcm/d" and row["denominator_calendar_days"] == 30
        assert len(row["source_ids"]) == 3 and row["published_at"] and row["snapshot_cutoff"]
        assert row["start_utc"] < row["end_exclusive_utc"]
        if row["classification"] == "Not assessed":
            assert row["standalone_notice_physical_loss_mcm_d"] is row["joint_asset_attribution_mcm_d"] is None
    assert result["national_additive_total"] is None
    oseberg = next(row for row in result["assets"] if row["asset"] == "Oseberg")
    assert oseberg["selected_research_method"] == "p90_12m_min10"
    references = [row for row in result["operating_references"] if row["asset"] == "Oseberg"]
    assert next(row for row in references if row["candidate"] == "p90_12m")["normal_throughput_mcm_d"] is None
    for minimum in (9, 10, 11):
        row = next(row for row in references if row["candidate"] == f"p90_12m_min{minimum}")
        assert row["valid_month_count"] == 11 and row["excluded_reference_months"] == ["2026-05"]
    assert sum(row["is_signed_negative"] for row in result["signed_notice_ledger"]) == 31
    assert sum(not row["signed_identity_valid"] for row in result["signed_notice_ledger"]) == 18
    resolved = [row for row in result["signed_notice_ledger"] if row["resolved_joint_application"]]
    assert len(resolved) == 1 and resolved[0]["event_id"] == "2024-360"
    release = result["capacity_release_examples"][0]
    close(release["monthly_joint_loss_before_mcm_d"] - release["monthly_joint_loss_after_mcm_d"], release["monthly_joint_production_change_mcm_d"])
    close(statistics.mean(day["loss_mcm_d"] for day in release["daily_before"]), release["monthly_joint_loss_before_mcm_d"])
    close(statistics.mean(day["loss_mcm_d"] for day in release["daily_after"]), release["monthly_joint_loss_after_mcm_d"])
    for row in result["capacity_release_examples"]:
        assert row["production_change_mcm_d"] <= row["loss_before_mcm_d"]
        assert row["production_after_mcm_d"] <= min(row["normal_throughput_mcm_d"], row["available_after_mcm_d"])
        assert row["available_after_mcm_d"] <= row["technical_after_mcm_d"]


def verify_history(result):
    evaluation = result["evaluation"]
    for row in evaluation["comparisons"]:
        assert row["target"] < "2026" and row["reference"] < row["target"]
        close(row["prediction_mcm_d"] - row["observed_target_mcm_d"], row["error_mcm_d"])
        close(row["observed_reference_mcm_d"] + row["change_mcm_d"], row["prediction_mcm_d"])
    for row in evaluation["metrics"]:
        own = [case for case in evaluation["comparisons"] if case["cohort"] == row["cohort"] and case["method"] == row["method"] and
               (row["asset"] == "Common covered cohort" or case["asset"] == row["asset"])]
        assert error_statistics([case["error_mcm_d"] for case in own]) == {key: row[key] for key in ("cases", "MAE", "RMSE", "bias")}
        assert dict(Counter(case["asset"] for case in own)) == row["contributing_fields"]
        fixed_cases = {(case["asset"], case["target"]) for case in evaluation["comparisons"] if case["cohort"] == row["cohort"] and case["method"] == "fixed80" and
                       (row["asset"] == "Common covered cohort" or case["asset"] == row["asset"])}
        assert {(case["asset"], case["target"]) for case in own} == fixed_cases
    for row in evaluation["monthly_effects"]:
        reference = row["normal_reference"]
        assert all(month < row["target"] < "2026" for month in reference["reference_months"])
        assert reference["normal_throughput_mcm_d"] <= row["technical_capacity_mcm_d"] + 1e-9
        if row["cohort"] == "strict":
            assert len(reference["reference_months"]) == len(reference["reference_rates_mcm_d"])
        else:
            assert reference.get("valid_month_count", 12) >= 10
    for row in evaluation["subgroup_metrics"]:
        own = [case for case in evaluation["comparisons"] if case["cohort"] == row["cohort"] and case["method"] == row["method"] and case["capacity_change_type"] == row["capacity_change_type"]]
        assert error_statistics([case["error_mcm_d"] for case in own]) == {key: row[key] for key in ("cases", "MAE", "RMSE", "bias")}
    expected = {"Visund": 2, "Oseberg": 4, "Troll": 7, "Common covered cohort": 13}
    assert {row["asset"]: row["cases"] for row in evaluation["metrics"] if row["cohort"] == "strict" and row["method"] == "fixed80"} == expected


def verify_continuity(result):
    from norway.analysis.maintenance_throughput_research import evaluate, load_events
    from norway.analysis.maintenance_coverage_research import historical_comparison
    from norway.analysis.maintenance_impact_reconciliation import frames, physical
    from norway.site_impacts import triplets

    v3, v4 = read_json(V3 / "results.json"), read_json(V4 / "results.json")
    events, anomalies, _ = load_events()
    assert evaluate(v3["monthly_field_rates_pre2026"], events, anomalies) == v3["evaluation"]
    assert historical_comparison(v3, v4["historical_rates_pre2026"], events) == v4["evaluation"]
    for row in v4["monthly_effects"]:
        current = next(item for item in result["monthly_effects"] if item["asset"] == row["asset"] and item["method"] == row["method"])
        for key in ("monthly_loss_mcm_d", "monthly_unavailable_capacity_mcm_d", "delta_known_mcm_d", "K_elapsed_mcm_d", "K_remaining_mcm_d"):
            close(current[key], row[key])
    assert result["network"] == v4["network"]
    capture = read_json(PILOT / "current-event-records.json")
    current, _ = triplets(capture["records"], capture["cutoff"])
    parent = read_json(PILOT / "results.json")
    current = [event for event in current if event["event_id"] in {row["event_id"] for row in parent["inventory"]}]
    intervals, ceilings = frames(current, "2026-11")
    central = physical(intervals, ceilings, parent["throughput_assumptions"], attribution=True)
    assert central == read_json(V2 / "results.json")["central"]


def verify_report(result):
    html = (OUTPUT / "report.html").read_text(encoding="utf-8")
    review = (OUTPUT / "review.md").read_text(encoding="utf-8")
    parser = ReportParser()
    parser.feed(html)
    assert not parser.stack
    for link in parser.links:
        if not link.startswith(("http", "#", "mailto:")):
            assert (OUTPUT / link.split("#")[0]).is_file(), link
    saved = read_json(OUTPUT / "charts.json")
    rebuilt = {name: json.loads(figure.to_json()) for name, figure in figures(result).items()}
    assert saved == rebuilt
    selected = selected_monthly(result)
    assert saved["monthly-loss"]["data"][0]["y"] == [.8 * row["monthly_unavailable_capacity_mcm_d"] for row in selected]
    assert saved["monthly-loss"]["data"][1]["y"] == [row["monthly_loss_mcm_d"] for row in selected]
    assert saved["monthly-loss"]["data"][1]["x"] == [row["asset"] for row in selected]
    for trace, (cohort, method) in zip(saved["historical-errors"]["data"],
                                     [(cohort, method) for cohort in ("strict", "research_incomplete_min10")
                                      for method in ("persistence", "fixed80", "max_6m", "p90_6m", "max_12m", "p90_12m")]):
        expected = [next(row["MAE"] for row in result["evaluation"]["metrics"] if row["cohort"] == cohort and row["method"] == method and row["asset"] == asset)
                    for asset in trace["x"]]
        assert trace["y"] == expected
    assert saved["capacity-releases"]["data"][1]["y"] == [row["production_change_mcm_d"] for row in result["capacity_release_examples"]]
    for name, figure in figures(result).items():
        assert name in parser.ids
        assert figure.to_json().replace("</", "<\\/") in html
        assert len(figure.data) > 0
        if name == "daily-mechanism":
            assert len(figure.layout.updatemenus[0].buttons) == len(selected_monthly(result))
            assert all(len(button.args[0]["visible"]) == len(figure.data) for button in figure.layout.updatemenus[0].buttons)
    tables = read_json(OUTPUT / "report-tables.json")
    assert tables["coverage"] == coverage_rows(result, True)
    assert tables["metrics"] == metric_rows(result)
    assert html_table(['Node','Notices','Classification','Monthly loss mcm/d','Reason'], tables["coverage"]) in html
    assert html_table(['Node','6m max','6m P90','12m max','Strict 12m P90','Research min10'], tables["references"]) in html
    assert html_table(['Node','Excel input','Embedded deduction','Physical loss','Embedded minus physical','Schedule delta change'], tables["workbook"]) in html
    for word in ("non-binding", "conditional", "revised-history", "2026", "regression", "negative", "fixed80", "incomplete", "not assessed"):
        assert word.lower() in html.lower() and word.lower() in review.lower(), word
    assert "Plotly.newPlot" in html and "plotly.js" in html
    assert "cdn.plot.ly" not in " ".join(parser.links)
    for source in result["scope_evidence"]:
        assert source["url"] in review
    return len(rebuilt)


def verify_exports(result):
    expected = {
        "asset-coverage": result["assets"], "operating-references": result["operating_references"],
        "daily-effects": result["daily_effects"], "monthly-effects": result["monthly_effects"],
        "notice-ledger": result["notice_ledger"], "signed-notices": result["signed_notice_ledger"],
        "production-exclusions": result["production_exclusions"], "network-monthly": result["network"]["monthly"],
        "network-daily": result["network"]["daily"], "workbook-accounting": result["workbook_accounting"]["monthly"],
    }
    for filename, key in (("historical-comparisons", "comparisons"), ("historical-metrics", "metrics"),
                          ("historical-eligibility", "eligibility"), ("historical-exclusions", "base_exclusions"),
                          ("historical-influence", "leave_one_pair_out"), ("historical-monthly-effects", "monthly_effects"),
                          ("historical-subgroups", "subgroup_metrics")):
        expected[filename] = result["evaluation"][key]
    for filename, rows in expected.items():
        with (OUTPUT / (filename + ".csv")).open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream)
            keys, actual = reader.fieldnames, list(reader)
        serialised = []
        for row in rows:
            serialised.append({key: json.dumps(row[key], ensure_ascii=False) if isinstance(row.get(key), (dict, list)) else
                               "" if row.get(key) is None else str(row[key]) for key in keys})
        assert actual == serialised, filename
    return len(expected)


def run():
    result = read_json(OUTPUT / "results.json")
    verify_inventory(result)
    # Reuse the v4 identities with its legacy name for rejected raw records.
    # V5 normalises the one matched release separately; no raw negative notice
    # is admitted as an absolute outage.
    verify_snapshot({**result, "historical_anomalies_excluded": result["signed_notice_ledger"]})
    verify_history(result)
    verify_continuity(result)
    table_count = verify_exports(result)
    # Create the review-linked receipt before checking relative links.
    save("verification.json", {"status": "In progress; not a verification pass"})
    chart_count = verify_report(result)
    before = read_json(OUTPUT / "safety-before.json")
    changed = [name for name, digest in before["files"].items() if not (ROOT / name).is_file() or file_hash(ROOT / name) != digest]
    assert not changed, changed
    assert git("rev-parse", "HEAD") == before["head"]
    code = [ROOT / "norway/analysis" / name for name in ("maintenance_throughput.py", "maintenance_states_inputs.py", "maintenance_states_research.py", "maintenance_states_report.py", "verify_maintenance_states.py")]
    code.append(ROOT / "norway/tests/test_maintenance_states.py")
    for path in code:
        source = path.read_text(encoding="utf-8")
        compile(source, str(path), "exec")
        assert all(line == line.rstrip() for line in source.splitlines()), path
    git("diff", "--check", "--", "docs/norwegian-review.md", *[path.relative_to(ROOT).as_posix() for path in code])
    xml = ET.parse(OUTPUT / "tests.xml").getroot()
    tests = {key: sum(int(suite.get(key, 0)) for suite in xml.iter("testsuite")) for key in ("tests", "failures", "errors", "skipped")}
    assert tests["tests"] >= 60 and tests["failures"] == tests["errors"] == tests["skipped"] == 0
    save("safety-after.json", {"checked_at": datetime.now(timezone.utc).isoformat(), "changed_files": changed,
                               "protected_files_unchanged": len(before["files"]), "head_unchanged": True,
                               "core_before": before["authorised_core_extension"], "core_after_sha256": file_hash(code[0])})
    save("verification.json", {"status": "Passed", "verified_at": datetime.now(timezone.utc).isoformat(), "tests": tests,
                               "protected_files_unchanged": len(before["files"]), "csv_tables_checked": table_count, "interactive_charts_checked": chart_count,
                               "checks": ["All 22 nodes and 24 positive notices classified; unsupported loss remains null",
                                          "Daily/monthly/notice/workbook/network and signed MTD identities reconcile",
                                          "Signed source units, matched release parent, partial test duration and unresolved ceiling cases explicit",
                                          "Prior-only references, identical eligible cohorts, metrics and contributors recomputed",
                                          "Entire v2 central, v3 evaluate and v4 historical/network results reproduced without rewriting old runs",
                                          "CSV/HTML tables/interactive plot data and controls/offline assets/relative links verified directly",
                                          "213 protected files including prior runs, operational inputs, workbook and Git index unchanged; HEAD unchanged"],
                               "browser_rendered": False, "dependencies_installed": False, "operational_integration": False,
                               "limits": ["Final visual acceptance belongs to user", "Unverified source publication lags; revised-history evaluation",
                                          "Incomplete-window estimator and conditional scopes remain proposals", "Existing timedelta deprecation warnings in protected adapters"],
                               "environment": {name: version(name) for name in ("pandas", "numpy", "plotly", "pytest")}})
    inputs = [OUTPUT / name for name in ("production-historical-pre2026.json", "production-refresh-descriptive.json", "production-definition-discovery.json", "group-gross-descriptive.json", "troll-events-pre2026.json", "evaluation-protocol.json")]
    inputs += [PILOT / name for name in ("workbook.json", "current-event-records.json", "workbook-maintenance-paths.json", "current-model-profiles.json", "historical-event-records.json")]
    inputs += [V2 / "results.json", V3 / "results.json", V3 / "additional-event-records.json", V4 / "results.json"]
    save("manifest.json", {"generated_at": datetime.now(timezone.utc).isoformat(), "branch": git("branch", "--show-current"), "head": git("rev-parse", "HEAD"),
                           "code": {path.relative_to(ROOT).as_posix(): file_hash(path) for path in code},
                           "inputs": {path.relative_to(ROOT).as_posix(): file_hash(path) for path in inputs},
                           "checkpoint_sha256": file_hash(ROOT / "docs/norwegian-review.md"),
                           "outputs": {path.name: file_hash(path) for path in OUTPUT.iterdir() if path.is_file() and path.name != "manifest.json"}})
    print(json.dumps({"tests": tests, "tables_checked": table_count, "charts_checked": chart_count, "protected_files": len(before["files"]), "output": str(OUTPUT)}, indent=2))


if __name__ == "__main__":
    run()
