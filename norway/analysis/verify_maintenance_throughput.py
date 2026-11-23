"""Verify v3 arithmetic, report specifications and preservation without a browser."""
from __future__ import annotations

import calendar
from collections import defaultdict
import csv
from datetime import datetime, timezone
from importlib.metadata import version
import json
import math
import statistics
import subprocess
import xml.etree.ElementTree as ET

from norway.analysis.maintenance_throughput_inputs import OUTPUT, PILOT, ROOT, V2, file_hash, read_json, write_json
from norway.analysis.maintenance_throughput_report import METHOD_LABELS, html_table, number, selected_examples
from norway.analysis.verify_maintenance_reconciliation import ReportParser, close


def verify_numerics(result):
    evaluation = result["evaluation"]
    pairs = evaluation["comparisons"]
    assert len(pairs) == 18
    assert not any(row["asset"] == "Åsgard" for row in pairs)
    assert result["national_aggregate"] is None
    for asset in result["scope_assumptions"]:
        own = [row for row in pairs if row["asset"] == asset]
        exclusions = [row for row in evaluation["exclusions"] if row["asset"] == asset]
        assert len(own) + len(exclusions) == 24
        assert len({row["target"] for row in own + exclusions}) == 24
    for proxy in evaluation["normal_proxies"]:
        months = proxy["reference_months"]
        assert len(months) == len(set(months)) == 6
        assert max(months) < proxy["target"] < "2026"
        rates = sorted(proxy["reference_rates_mcm_d"])
        expected = rates[-1] if proxy["method"] == "rolling_max" else (rates[-2] + rates[-1]) / 2
        close(proxy["normal_throughput_mcm_d"], expected)
    for row in pairs:
        assert row["nominal_origin"] == row["target"] + "-01"
        for method in METHOD_LABELS:
            close(row[method + "_prediction_mcm_d"], row["reference_observed_mcm_d"] + row[method + "_change_mcm_d"])
            close(row[method + "_error_mcm_d"], row[method + "_prediction_mcm_d"] - row["target_observed_mcm_d"])
        close(row["fixed80_change_mcm_d"], 0.8 * row["capacity_change_mcm_d"])
        close(row["persistence_change_mcm_d"], 0)
        for method in ("rolling_max", "p90"):
            close(row[method + "_change_mcm_d"], row[method + "_reference_loss_mcm_d"] - row[method + "_target_loss_mcm_d"])
    for metric in evaluation["metrics"]:
        own = [row for row in pairs if row["asset"] == metric["asset"]]
        if metric["subset"] == "nonzero capacity change":
            own = [row for row in own if abs(row["capacity_change_mcm_d"]) > 1e-9]
        elif metric["subset"] == "shutdown-heavy":
            own = [row for row in own if row["shutdown_heavy"]]
        elif metric["subset"] == "other eligible":
            own = [row for row in own if not row["shutdown_heavy"]]
        assert metric["cases"] == len(own)
        errors = [row[metric["method"] + "_error_mcm_d"] for row in own]
        if errors:
            close(metric["MAE"], statistics.mean(map(abs, errors)))
            close(metric["RMSE"], math.sqrt(statistics.mean(error * error for error in errors)))
            close(metric["bias"], statistics.mean(errors))
        else:
            assert metric["MAE"] is metric["RMSE"] is metric["bias"] is None
    for metric in evaluation["leave_one_pair_out"]:
        errors = [row[metric["method"] + "_error_mcm_d"] for row in pairs if row["asset"] == metric["asset"] and row["target"] != metric["removed_target"]]
        close(metric["MAE"], statistics.mean(map(abs, errors)))
        close(metric["RMSE"], math.sqrt(statistics.mean(error * error for error in errors)))
        close(metric["bias"], statistics.mean(errors))
    daily_groups = defaultdict(list)
    for row in evaluation["daily_effects"]:
        daily_groups[(row["asset"], row["target_origin"], row["method"], row["effect_month"])].append(row)
    assert len(evaluation["monthly_effects"]) == 4 * len(pairs)
    for month in evaluation["monthly_effects"]:
        daily = daily_groups[(month["asset"], month["target_origin"], month["method"], month["month"])]
        day_count = calendar.monthrange(int(month["month"][:4]), int(month["month"][5:]))[1]
        assert len(daily) == len({row["date"] for row in daily}) == day_count == month["denominator_calendar_days"]
        close(month["monthly_loss_mcm_d"], statistics.mean(row["loss_mcm_d"] for row in daily))
        close(month["monthly_unavailable_capacity_mcm_d"], statistics.mean(row["unavailable_capacity_mcm_d"] for row in daily))
        close(sum(month["notice_allocation_monthly_mcm_d"].values()), month["monthly_loss_mcm_d"])
        close(month["binding_day_equivalents"], sum(row["binding_fraction"] for row in daily))
        close(month["restricted_day_equivalents"] - month["binding_day_equivalents"], month["non_binding_day_equivalents"])
        for row in daily:
            assert -1e-9 <= row["loss_mcm_d"] <= row["unavailable_capacity_mcm_d"] + 1e-9
            assert 0 <= row["binding_fraction"] <= row["restricted_fraction"] + 1e-9 <= 1 + 1e-8
    for row in evaluation["interval_examples"]:
        close(row["maintenance_loss_mcm_d"], max(0, min(row["normal_throughput_mcm_d"], row["technical_capacity_mcm_d"]) - min(row["normal_throughput_mcm_d"], row["available_capacity_mcm_d"])))
        assert 0 < row["fraction_of_day"] <= 1
    old = read_json(V2 / "results.json")
    old_rows = old["evaluation"]["comparisons"]
    new_rows = [row for row in pairs if row["asset"] == "Visund"]
    assert {row["target"] for row in old_rows} == {row["target"] for row in new_rows}
    for row in new_rows:
        previous = next(item for item in old_rows if item["target"] == row["target"])
        close(row["rolling_max_error_mcm_d"], previous["throughput_error"])
    close(result["v2_continuity"]["central_selected_delta_unchanged"], old["central"]["delta_known"])
    assert all(month < "2026" for observations in result["monthly_field_rates_pre2026"].values() for month in observations)
    assert len(result["excluded_production_observations"]) == 1
    assert not any(row["admitted_to_absolute_loss_engine"] for row in result["source_quality"]["anomalies"])


def verify_tables(result):
    names = ("comparisons", "exclusions", "metrics", "normal_proxies", "interval_examples", "daily_effects", "monthly_effects", "leave_one_pair_out")
    for name in (*names, "source_anomalies"):
        expected = result["source_quality"]["anomalies"] if name == "source_anomalies" else result["evaluation"][name]
        with (OUTPUT / (name.replace("_", "-") + ".csv")).open(encoding="utf-8-sig", newline="") as stream:
            actual = list(csv.DictReader(stream))
        assert len(actual) == len(expected)
        for actual_row, expected_row in zip(actual, expected):
            for key, value in expected_row.items():
                if isinstance(value, (list, dict)):
                    assert json.loads(actual_row[key]) == value
                elif isinstance(value, bool):
                    assert actual_row[key] == str(value)
                elif isinstance(value, (int, float)):
                    close(float(actual_row[key]), value)
                else:
                    assert actual_row[key] == ("" if value is None else str(value))


def verify_report(result):
    specs = read_json(OUTPUT / "figures.json")
    pairs = result["evaluation"]["comparisons"]
    for index, method in enumerate(METHOD_LABELS):
        for col, metric in enumerate(("MAE", "RMSE")):
            trace = specs["error-metrics"]["data"][2 * index + col]
            expected = [next(row[metric] for row in result["evaluation"]["metrics"] if row["asset"] == asset and row["method"] == method and row["subset"] == "all eligible") for asset in ("Visund", "Oseberg")]
            assert trace["y"] == expected
            assert trace["x"] == ["Visund", "Oseberg group"]
        for row_number, asset in enumerate(("Visund", "Oseberg")):
            own = [row for row in pairs if row["asset"] == asset]
            trace = specs["pair-errors"]["data"][2 * index + row_number]
            assert trace["x"] == [row["target"] for row in own]
            assert trace["y"] == [row[method + "_error_mcm_d"] for row in own]
    normal_keys = ("target_observed_mcm_d", "rolling_max_normal_mcm_d", "p90_normal_mcm_d", "technical_capacity_mcm_d")
    for row_number, asset in enumerate(("Visund", "Oseberg")):
        own = [row for row in pairs if row["asset"] == asset]
        for col, key in enumerate(normal_keys):
            trace = specs["normal-throughput"]["data"][4 * row_number + col]
            assert trace["x"] == [row["target"] for row in own]
            assert trace["y"] == [row[key] for row in own]
    for trace, key in zip(specs["binding-examples"]["data"], ("normal_throughput_mcm_d", "available_capacity_mcm_d", "production_with_maintenance_mcm_d")):
        assert trace["y"] == [row[key] for row in selected_examples(result)]
    html = (OUTPUT / "report.html").read_text(encoding="utf-8")
    review = (OUTPUT / "review.md").read_text(encoding="utf-8")
    parser = ReportParser()
    parser.feed(html)
    parser.close()
    assert not parser.stack and len(parser.ids) == len(set(parser.ids)) == 4
    assert set(parser.ids) == set(specs)
    embedded = html.split("const figures=", 1)[1].split(";for(const [id,f]", 1)[0].replace("<\\/", "</")
    assert json.loads(embedded) == specs
    for link in parser.links:
        assert not link.startswith(("http:", "https:", "//")), link
        assert (OUTPUT / link).is_file() or link in ("verification.json", "manifest.json"), link
    assert (OUTPUT / "plotly.min.js").stat().st_size > 1_000_000
    assert "Plotly.newPlot" in html and "responsive:true" in html and "Plotly.Plots.resize" in html
    metrics = [row for row in result["evaluation"]["metrics"] if row["subset"] == "all eligible" and row["cases"]]
    rows = [[row["asset"], METHOD_LABELS[row["method"]], number(row["MAE"]), number(row["RMSE"]), number(row["bias"])] for row in metrics]
    assert html_table(["Field/scope", "Method", "MAE", "RMSE", "Bias"], rows) in html
    for text in ("fixed 80% performs better", "not assessed", "conditional", "retrospective", "Troll", "1.28%", "2.67%"):
        assert text.lower() in html.lower() and text.split()[0].lower() in review.lower()
    for row in metrics:
        assert number(row["MAE"]) in review
    assert all(source["url"] in review for source in result["primary_sources"]["sources"])


def protection_receipt():
    before = read_json(OUTPUT / "safety-before.json")
    current = {path: file_hash(ROOT / path) if (ROOT / path).is_file() else None for path in before["files"]}
    changed = [path for path, digest in current.items() if digest != before["files"][path]]
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    receipt = {"captured_at": datetime.now(timezone.utc).isoformat(), "head": head, "head_unchanged": head == before["head"],
               "changed_files": changed, "files": current, "all_unchanged": not changed and head == before["head"]}
    write_json("safety-after.json", receipt)
    assert receipt["all_unchanged"], changed
    return head, len(current)


def run():
    result = read_json(OUTPUT / "results.json")
    verify_numerics(result)
    verify_tables(result)
    verify_report(result)
    suites = ET.parse(OUTPUT / "tests.xml").getroot()
    tests = {key: sum(int(suite.get(key, "0")) for suite in suites.iter("testsuite")) for key in ("tests", "failures", "errors", "skipped")}
    assert tests["tests"] >= 36 and tests["failures"] == tests["errors"] == tests["skipped"] == 0
    head, protected_count = protection_receipt()
    code_paths = [ROOT / "norway/analysis" / name for name in (
        "maintenance_throughput.py", "maintenance_throughput_inputs.py", "maintenance_throughput_research.py",
        "maintenance_throughput_report.py", "verify_maintenance_throughput.py")]
    code_paths.append(ROOT / "norway/tests/test_maintenance_throughput.py")
    subprocess.run(["git", "diff", "--check", "--", "docs/norwegian-review.md", *[str(path.relative_to(ROOT)) for path in code_paths]], cwd=ROOT, check=True)
    write_json("verification.json", {
        "verified_at": datetime.now(timezone.utc).isoformat(), "tests": tests, "protected_files_unchanged": protected_count,
        "checks": ["All pair predictions/errors, subsets and leave-one-out statistics independently recomputed",
                   "Prior-only six-month candidates and pre-2026 evaluation; v2 Visund errors and central contribution unchanged",
                   "Dense daily/monthly denominators and tied-notice allocations reconcile; all nine CSVs match results",
                   "All four chart trace specifications and exact embedded JSON, HTML tables/structure, local assets and links checked directly",
                   "Original/v2 outputs, workbook/live code, requirements, HEAD and Git index hashes unchanged"],
        "browser_rendered": False, "dependencies_installed": False, "live_implementation": False,
        "source_collection": "Bounded read-only collection earlier in this run; calculation/report/verification replay offline",
        "limits": ["User performs final rendered visual acceptance", "Conditional revised-history comparison; no origin-known validation or causal isolation", "No national or Åsgard physical estimate"],
        "environment": {name: version(name) for name in ("pandas", "numpy", "plotly", "pytest")},
    })
    inputs = [OUTPUT / name for name in ("additional-event-records.json", "field-catalogue.json", "pre2026-field-records.json")]
    inputs += [PILOT / name for name in ("historical-event-records.json", "monthly-field-actuals.json", "workbook.json")]
    inputs += [V2 / "results.json"]
    write_json("manifest.json", {
        "generated_at": datetime.now(timezone.utc).isoformat(), "git_head": head,
        "branch": subprocess.check_output(["git", "branch", "--show-current"], cwd=ROOT, text=True).strip(),
        "code": {str(path.relative_to(ROOT)): file_hash(path) for path in code_paths},
        "inputs": {str(path.relative_to(ROOT)): file_hash(path) for path in inputs},
        "checkpoint": {"path": "docs/norwegian-review.md", "sha256": file_hash(ROOT / "docs/norwegian-review.md")},
        "files": {path.name: file_hash(path) for path in sorted(OUTPUT.iterdir()) if path.is_file() and path.name != "manifest.json"},
    })
    print(json.dumps({"tests": tests, "preserved_files": protected_count, "output": str(OUTPUT.relative_to(ROOT))}, indent=2))


if __name__ == "__main__":
    run()
