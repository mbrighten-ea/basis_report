"""Independent v4 numerical/report/continuity and preservation checks, no browser."""
from __future__ import annotations

from collections import defaultdict
import csv
from datetime import datetime, timezone
from importlib.metadata import version
import json
import math
import statistics
import subprocess
import xml.etree.ElementTree as ET

from norway.analysis.maintenance_coverage_inputs import OUTPUT, PILOT, V2, V3, ROOT, read_json, file_hash, save
from norway.analysis.maintenance_coverage_report import LABELS, figures, reference_rows, metric_rows
from norway.analysis.maintenance_coverage_research import CANDIDATES, period_accounting
from norway.analysis.maintenance_throughput import error_statistics, normal_throughput
from norway.analysis.verify_maintenance_reconciliation import ReportParser, close
from norway.analysis.maintenance_throughput_report import html_table


def verify_inventory(result):
    assets = result["assets"]
    assert len(assets) == len({row["asset"] for row in assets}) == 22
    assert sum(row["notice_count"] for row in assets) == 24
    assert sum(row["notice_count"] > 0 for row in assets) == 10
    assert all(row["reason"] and row["capacity_definition"] and row["dependencies"] for row in assets)
    assert result["coverage"]["assets_by_classification"] == {"Physical estimate": 1, "Conditional physical estimate": 3, "Not assessed": 18}
    expected = {row["event_id"] for row in read_json(V2 / "results.json")["inventory"]}
    actual = {row["event_id"] for row in result["notice_ledger"]}
    assert expected == actual
    for row in result["notice_ledger"]:
        assert row["unit"] == "mcm/d" and row["denominator_calendar_days"] == 30
        assert len(row["source_ids"]) == 3 and row["published_at"] and row["snapshot_cutoff"]
        assert row["start_utc"] < row["end_exclusive_utc"]
        if row["classification"] == "Not assessed":
            assert row["standalone_notice_physical_loss_mcm_d"] is None
            assert row["joint_asset_attribution_mcm_d"] is None
    assert result["national_additive_total"] is result["network"]["additive_national_total"] is None
    assert all(row["additive_national_effect"] is None for row in assets)


def verify_snapshot(result):
    daily = defaultdict(list)
    for row in result["daily_effects"]:
        daily[(row["asset"], row["method"])].append(row)
        if row["method"] == "capacity_only":
            assert row["physical_loss_mcm_d"] is None
            continue
        close(row["production_without_maintenance_mcm_d"] - row["production_with_maintenance_mcm_d"], row["physical_loss_mcm_d"])
        assert 0 <= row["production_with_maintenance_mcm_d"] <= min(row["available_capacity_mcm_d"], row["normal_throughput_mcm_d"]) + 1e-9
        assert 0 <= row["physical_loss_mcm_d"] <= row["unavailable_capacity_mcm_d"] + 1e-9
        assert 0 <= row["binding_fraction"] <= row["restricted_fraction"] + 1e-9 <= 1 + 1e-8
    for row in result["monthly_effects"]:
        own = daily[(row["asset"], row["method"])]
        assert len(own) == len({day["date"] for day in own}) == row["denominator_calendar_days"] == 30
        close(row["monthly_loss_mcm_d"], statistics.mean(day["physical_loss_mcm_d"] for day in own))
        close(row["monthly_unavailable_capacity_mcm_d"], statistics.mean(day["unavailable_capacity_mcm_d"] for day in own))
        close(sum(row["notice_allocation_monthly_mcm_d"].values()), row["monthly_loss_mcm_d"])
        close(row["non_binding_day_equivalents"] + row["binding_day_equivalents"], row["restricted_day_equivalents"])
        expected = period_accounting({day["date"]: day["physical_loss_mcm_d"] for day in own})
        for key, value in expected.items():
            assert row[key] == value
        ledger = [notice for notice in result["notice_ledger"] if notice["asset"] == row["asset"] and notice["method"] == row["method"]]
        close(sum(notice["joint_asset_attribution_mcm_d"] for notice in ledger), row["monthly_loss_mcm_d"])
        assert sum(notice["standalone_notice_physical_loss_mcm_d"] for notice in ledger) + 1e-9 >= row["monthly_loss_mcm_d"]
    for row in result["workbook_accounting"]["monthly"]:
        close(row["deduction_only_workbook_minus_physical_mcm_d"], row["embedded_deduction_mcm_d"] - row["physical_loss_mcm_d"])
        close(row["delta_change_relative_to_embedded_profile_mcm_d"], row["physical_delta_known_mcm_d"] - row["workbook_profile_delta_known_mcm_d"])
        profile = {day["date"]: day["embedded_maintenance_deduction_mcm_d"] for day in result["workbook_accounting"]["daily"] if day["asset"] == row["asset"]}
        assert len(profile) == 30
        close(statistics.mean(profile.values()), row["embedded_deduction_mcm_d"])
        close(period_accounting(profile)["delta_known_mcm_d"], row["workbook_profile_delta_known_mcm_d"])
    for row in result["network"]["monthly"]:
        own = [day for day in result["network"]["daily"] if day["method"] == row["method"]]
        assert len(own) == len({day["date"] for day in own}) == 30
        close(statistics.mean(day["joint_subset_loss_mcm_d"] for day in own), row["joint_subset_loss_mcm_d"])
        close(statistics.mean(day["incremental_plant_loss_mcm_d"] for day in own), row["incremental_plant_loss_after_fields_mcm_d"])
        close(sum(row["joint_notice_allocation_mcm_d"].values()), row["joint_subset_loss_mcm_d"])
        upstream = [effect["monthly_loss_mcm_d"] for effect in result["monthly_effects"] if effect["asset"] in ("Dvalin", "Ormen Lange") and effect["method"] == row["method"]]
        close(sum(upstream) + row["incremental_plant_loss_after_fields_mcm_d"], row["joint_subset_loss_mcm_d"])
        ledger = [notice for notice in result["notice_ledger"] if notice["method"] == row["method"] and "joint_network_contribution_mcm_d" in notice]
        close(sum(notice["joint_network_contribution_mcm_d"] for notice in ledger), row["joint_subset_loss_mcm_d"])
        period = period_accounting({day["date"]: day["joint_subset_loss_mcm_d"] for day in own})
        close(period["delta_known_mcm_d"], row["delta_known_subset_mcm_d"])
    for interval in result["network"]["interval_diagnostics"]:
        close(interval["plant_extra_loss"], max(0, interval["feed_after_fields"] - interval["plant_available_marketed_equivalent"]))
    real_nonbinding = [row for row in result["network"]["interval_diagnostics"] if row["day"] == "2026-11-10" and row["method"] == "p90_12m"]
    close(sum(row["weight"] for row in real_nonbinding), 1)
    assert all(row["plant_available_marketed_equivalent"] == 60 and row["plant_extra_loss"] == 0 for row in real_nonbinding)
    assert all(not row["admitted_to_absolute_loss_engine"] for row in result["historical_anomalies_excluded"])


def verify_history(result):
    evaluation = result["evaluation"]
    old = read_json(V3 / "results.json")
    assert evaluation["v3_exclusions_unchanged"] == old["evaluation"]["exclusions"]
    assert all(month < "2026" for observations in result["historical_rates_pre2026"].values() for month in observations)
    for reference in evaluation["normal_references"]:
        months = reference["reference_months"]
        assert len(months) == len(set(months)) == reference["window_months"]
        assert max(months) < reference["target"] < "2026"
        proxy = normal_throughput(dict(zip(months, reference["reference_rates_mcm_d"])), reference["target"],
                                  reference["method"], window_months=reference["window_months"])
        close(proxy["normal_throughput_mcm_d"], reference["normal_throughput_mcm_d"])
    for asset, count in (("Visund", 2), ("Oseberg", 4)):
        cohorts = [{row["target"] for row in evaluation["comparisons"] if row["asset"] == asset and row["method"] == method} for method in LABELS]
        assert all(cohort == cohorts[0] for cohort in cohorts) and len(cohorts[0]) == count
    for row in evaluation["comparisons"]:
        assert row["target"] < "2026"
        close(row["predicted_target_mcm_d"], row["observed_reference_mcm_d"] + row["predicted_change_mcm_d"])
        close(row["error_mcm_d"], row["predicted_target_mcm_d"] - row["observed_target_mcm_d"])
    for metric in evaluation["metrics"] + evaluation["leave_one_pair_out"]:
        errors = [row["error_mcm_d"] for row in evaluation["comparisons"] if row["asset"] == metric["asset"] and row["method"] == metric["method"] and row["target"] != metric.get("removed_target")]
        expected = error_statistics(errors)
        for key, value in expected.items():
            close(metric[key], value)
    # Re-execute the old evaluator in memory: never call its output-writing run().
    from norway.analysis.maintenance_throughput_research import evaluate, load_events
    events, anomalies, _ = load_events()
    reproduced = evaluate(old["monthly_field_rates_pre2026"], events, anomalies)
    assert reproduced == old["evaluation"], "V3 evaluation changed"
    close(result["v2_central_contribution_unchanged"], read_json(V2 / "results.json")["central"]["delta_known"])


def csv_tables(result):
    evaluation = result["evaluation"]
    return {"asset-coverage": result["assets"], "operating-references": result["operating_references"],
            "seasonal-diagnostics": result["seasonal_diagnostics"], "daily-effects": result["daily_effects"],
            "monthly-effects": result["monthly_effects"], "notice-ledger": result["notice_ledger"],
            **{"network-" + name: result["network"][key] for name, key in (("monthly", "monthly"), ("daily", "daily"), ("intervals", "interval_diagnostics"), ("sensitivity", "inherited_scope_sensitivity"))},
            "workbook-comparison": result["workbook_accounting"]["monthly"], "workbook-dated-deductions": result["workbook_accounting"]["daily"],
            **{"historical-" + name: evaluation[key] for name, key in (("comparisons", "comparisons"), ("metrics", "metrics"), ("normal-references", "normal_references"), ("monthly-effects", "monthly_effects"), ("influence", "leave_one_pair_out"))},
            "candidate-eligibility": evaluation["candidate_eligibility"]}


def verify_exports_and_report(result):
    tables = csv_tables(result)
    for name, expected in tables.items():
        with (OUTPUT / (name + ".csv")).open(encoding="utf-8-sig", newline="") as stream:
            actual = list(csv.DictReader(stream))
        assert len(actual) == len(expected)
        for observed, target in zip(actual, expected):
            for key, value in target.items():
                if isinstance(value, (list, dict)):
                    assert json.loads(observed[key]) == value
                elif isinstance(value, bool):
                    assert observed[key] == str(value)
                elif isinstance(value, (float, int)):
                    close(float(observed[key]), value)
                else:
                    assert observed[key] == ("" if value is None else str(value))
    specs = read_json(OUTPUT / "figures.json")
    assert specs == figures(result)
    assert len(specs) == 5
    # Independent chart-to-source inspection, including missing references.
    assert specs["coverage"]["data"][0]["x"] == [1, 1]
    assert specs["coverage"]["data"][1]["x"] == [3, 6]
    for index, method in enumerate(CANDIDATES):
        trace = specs["operating-windows"]["data"][index]
        assert trace["y"] == [next(row["normal_throughput_mcm_d"] for row in result["operating_references"] if row["asset"] == asset and row["candidate"] == method) for asset in trace["x"]]
    for index, asset in enumerate(("Visund", "Ormen Lange", "Dvalin")):
        daily = [row for row in result["daily_effects"] if row["asset"] == asset and row["method"] == "p90_12m"]
        trace = specs["daily-loss"]["data"][3 * index + 1]
        assert trace["y"] == [row["physical_loss_mcm_d"] for row in daily]
        assert trace["x"] == [row["date"] for row in daily]
    for index, method in enumerate(LABELS):
        for column, asset in enumerate(("Visund", "Oseberg")):
            metric = next(row for row in result["evaluation"]["metrics"] if row["asset"] == asset and row["method"] == method)
            assert specs["historical-errors"]["data"][2 * index + column]["y"] == [metric["MAE"], metric["RMSE"]]
    html = (OUTPUT / "report.html").read_text(encoding="utf-8")
    review = (OUTPUT / "review.md").read_text(encoding="utf-8")
    parser = ReportParser()
    parser.feed(html)
    parser.close()
    assert not parser.stack and len(parser.ids) == len(set(parser.ids)) == 5
    assert set(parser.ids) == set(specs)
    embedded = html.split("const figures=", 1)[1].split(";for(const [id,f]", 1)[0].replace("<\\/", "</")
    assert json.loads(embedded) == specs
    assert "Plotly.newPlot" in html and "responsive:true" in html and "Plotly.Plots.resize" in html
    assert len(html) > 1_000_000  # Plotly is embedded; offline single-file report.
    for link in parser.links:
        assert not link.startswith(("http:", "https:", "//"))
        assert (OUTPUT / link).is_file() or link in ("verification.json", "manifest.json")
    assert html_table(["Asset/feed", "6m max", "6m P90", "12m max", "12m P90", "Prior November median"], reference_rows(result)) in html
    assert html_table(["Scope", "Method", "MAE", "RMSE", "Bias"], metric_rows(result)) in html
    for word in ("negative", "conditional", "revised-history", "Troll", "scope", "unassessed", "Dvalin", "Oseberg", "12-month P90"):
        assert word.lower() in html.lower() and word.lower() in review.lower()
    assert all(source["url"] in review for source in result["primary_sources"])
    return len(tables)


def preserve_inputs():
    before = read_json(OUTPUT / "safety-before.json")
    current = {name: file_hash(ROOT / name) if (ROOT / name).is_file() else None for name in before["files"]}
    changed = [name for name, value in current.items() if value != before["files"][name]]
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    receipt = {"captured_at": datetime.now(timezone.utc).isoformat(), "files": current, "changed_files": changed,
               "head": head, "head_unchanged": head == before["head"], "all_unchanged": not changed and head == before["head"],
               "authorised_core_extension": {**before["authorised_core_extension"], "after_sha256": file_hash(ROOT / before["authorised_core_extension"]["path"])}}
    save("safety-after.json", receipt)
    assert receipt["all_unchanged"], changed
    return head, len(current)


def run():
    result = read_json(OUTPUT / "results.json")
    verify_inventory(result)
    verify_snapshot(result)
    verify_history(result)
    table_count = verify_exports_and_report(result)
    suites = ET.parse(OUTPUT / "tests.xml").getroot()
    tests = {key: sum(int(suite.get(key, "0")) for suite in suites.iter("testsuite")) for key in ("tests", "failures", "errors", "skipped")}
    assert tests["tests"] >= 54 and tests["failures"] == tests["errors"] == tests["skipped"] == 0
    head, count = preserve_inputs()
    code = [ROOT / "norway/analysis" / name for name in ("maintenance_throughput.py", "maintenance_coverage_inputs.py", "maintenance_coverage_scopes.py", "maintenance_coverage_research.py", "maintenance_coverage_report.py", "verify_maintenance_coverage.py")]
    code.append(ROOT / "norway/tests/test_maintenance_coverage.py")
    subprocess.run(["git", "diff", "--check", "--", "docs/norwegian-review.md", *[str(path.relative_to(ROOT)) for path in code]], cwd=ROOT, check=True)
    save("verification.json", {
        "verified_at": datetime.now(timezone.utc).isoformat(), "tests": tests, "protected_files_unchanged": count,
        "checks": ["Complete 22-asset / 24-positive-notice inventory; explicit missing scope/source values",
                   "All daily/monthly capacity and loss constraints, notice attribution and signed MTD identities",
                   "Workbook dated maintenance-only profiles and deduction comparisons reconcile",
                   "Connected-subset upstream plus incremental plant accounting; no national additive total",
                   "Prior-only six/twelve-month windows, identical historical samples, metrics and influence recomputed",
                   "Entire v3 evaluate() output reproduced in memory exactly; v2 central contribution preserved",
                   f"All {table_count} CSV tables equal authoritative results; five interactive plot specifications and embedded HTML checked",
                   "HTML table values, units, scope qualifications, offline library and relative evidence links inspected directly",
                   "Earlier outputs, workbook, operational sources, protected files, HEAD and Git index hashes unchanged"],
        "browser_rendered": False, "dependencies_installed": False, "live_implementation": False,
        "limits": ["Final rendered visual inspection belongs to the user", "Scope classifications/default remain proposals for research review", "Revised history; origin-known publication lags and schedules unverified", "Existing timedelta deprecation warnings retained; interval code not changed"],
        "environment": {name: version(name) for name in ("pandas", "numpy", "plotly", "pytest")}})
    input_paths = [OUTPUT / name for name in ("earlier-production-pre2026.json", "earlier-production-pre2026-revised.json", "satellite-production-descriptive.json", "evaluation-protocol.json")]
    input_paths += [PILOT / name for name in ("workbook.json", "current-event-records.json", "monthly-field-actuals.json", "workbook-maintenance-paths.json", "current-model-profiles.json", "historical-event-records.json")]
    input_paths += [V3 / name for name in ("results.json", "additional-event-records.json", "field-catalogue.json")]
    input_paths += [V2 / "results.json"]
    save("manifest.json", {"generated_at": datetime.now(timezone.utc).isoformat(), "git_head": head,
                           "branch": subprocess.check_output(["git", "branch", "--show-current"], cwd=ROOT, text=True).strip(),
                           "code": {str(path.relative_to(ROOT)): file_hash(path) for path in code},
                           "inputs": {str(path.relative_to(ROOT)): file_hash(path) for path in input_paths},
                           "checkpoint": {"path": "docs/norwegian-review.md", "sha256": file_hash(ROOT / "docs/norwegian-review.md")},
                           "files": {path.name: file_hash(path) for path in sorted(OUTPUT.iterdir()) if path.is_file() and path.name != "manifest.json"}})
    print(json.dumps({"tests": tests, "tables_checked": table_count, "protected_files": count, "output": str(OUTPUT)}, indent=2))


if __name__ == "__main__":
    run()
