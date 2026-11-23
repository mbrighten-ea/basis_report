"""Independent v10 arithmetic, offline replay, report and preservation checks."""
import argparse
import csv
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import socket
import statistics
from unittest.mock import patch
import xml.etree.ElementTree as ET

from plotly.offline import get_plotlyjs

from report_outputs import temporary_directory
from norway import production, workbooks
from norway.analysis.maintenance_accounting_inputs import OUTPUT, V9, load_inputs
from norway.analysis.maintenance_accounting_research import calculate, tables as csv_tables
from norway.analysis.maintenance_accounting_report import (
    render, report_tables, figures, SUB_HEADERS, TIMING_HEADERS, SCOPE_HEADERS, SCENARIO_HEADERS,
)
from norway.analysis.maintenance_shadow_inputs import ROOT, read_json, save_json, file_hash, git
from norway.analysis.maintenance_throughput_report import markdown_table, html_table
from norway.analysis.maintenance_tiers_research import blocked_connection, csv_rows, write_csv
from norway.analysis.verify_maintenance_reconciliation import close, ReportParser
from norway.analysis.verify_maintenance_assumptions import verify_preservation


def verify_workbook(result):
    """Read the actual immutable XLSX, separately from its cached JSON parse."""
    book = workbooks.parse(ROOT / result["workbook_sources"]["production"]["workbook"])
    trace = result["workbook_trace"]
    captured = trace["aggregate_cells"] + trace["maintenance_source_cells"]
    captured += list(trace["troll_regression"]["helper_precedents"].values())
    for row in captured:
        sheet, address = row["cell"].rsplit("!", 1)
        assert workbooks.cell(book, sheet, address) == row["value"], row["cell"]
        assert workbooks.cell(book, sheet, address, True) == row["formula"], row["cell"]
    row = trace["row"]
    close(workbooks.cell(book, production.SHEET, f"HN{row}"), trace["forecast_mcm_d"])
    close(workbooks.cell(book, production.SHEET, f"HM{row}"), trace["forecast_mcm_d"] * 30 / 1000)
    for field in trace["field_deductions"]:
        for key, expected in (("net_cell", "net_forecast_mcm_d"), ("gross_cell", "gross_mcm_d"),
                              ("deduction_cell", "effective_deduction_mcm_d")):
            sheet, address = field[key].rsplit("!", 1)
            close(workbooks.cell(book, sheet, address), field[expected])
    # The three selected net formulas all use MAX(gross-deduction, 0).
    # Check their exact simple arithmetic independently of the formula evaluator.
    changes = []
    for field in result["substitutions"]:
        close(field["field_net_before_mcm_d"], max(0., field["gross_mcm_d"] - field["old_deduction_mcm_d"]))
        close(field["field_net_after_mcm_d"], max(0., field["gross_mcm_d"] - field["replacement_deduction_mcm_d"]))
        change = field["national_coefficient"] * (field["field_net_after_mcm_d"] - field["field_net_before_mcm_d"])
        close(change, field["forecast_change_mcm_d"])
        changes.append(change)
    close(sum(changes), result["substitution_subset"]["change_mcm_d"])
    close(trace["forecast_mcm_d"] + sum(changes), result["substitution_subset"]["hypothetical_forecast_mcm_d"])
    return len(captured)


def check_timing(profile, timing, cutoff):
    if any(value is None for value in profile.values()):
        assert timing["monthly_loss_mcm_d"] is timing["delta_known_mcm_d"] is None
        return
    observed = [value for day, value in profile.items() if day <= cutoff]
    future = [value for day, value in profile.items() if day > cutoff]
    days = len(profile)
    close(statistics.mean(profile.values()), timing["monthly_loss_mcm_d"])
    close(statistics.mean(observed), timing["observed_loss_rate_mcm_d"])
    close(statistics.mean(future), timing["remaining_loss_rate_mcm_d"])
    change = (len(future) * statistics.mean(observed) - sum(future)) / days
    close(change, timing["delta_known_mcm_d"])
    close(sum(future), timing["remaining_loss_volume_mcm"])
    close(sum(observed), timing["estimated_realised_loss_volume_mcm"])
    close(change, sum(timing["daily_remaining_change_mcm_d"].values()) / days)


def verify_accounting(result):
    previous = read_json(V9 / "results.json")
    cutoff = result["diagnostics_at_actual_cutoff"]["data_as_of"]
    observations = result["actuals_snapshot"]["observations"]
    assert [day["date"] for day in observations] == [f"2026-11-{day:02}" for day in range(1, 16)]
    actual_rate = statistics.mean(day["actual_mcm_d"] for day in observations)
    close(actual_rate, result["diagnostics_at_actual_cutoff"]["actual_mtd_mcm_d"])
    assert len(result["node_ledger"]) == 33 and len(result["notice_ledger"]) == 26
    assert {n["event_id"] for n in result["notice_ledger"]} == {n["event_id"] for n in previous["notice_ledger_v8_preserved"]}
    assert sum(n["positive_restriction"] for n in result["notice_ledger"]) == 25
    old_nodes = {n["node"]: n for n in previous["contract"]["nodes"]}
    selected_changes = []
    for node in result["node_ledger"]:
        assert not node["national_total_eligible"]
        expected = {d["date"]: d["physical_loss_mcm_d"] for d in old_nodes[node["node"]]["daily"]}
        if node["node"] == "Nyhamna":
            expected = {d["date"]: d["incremental_plant_loss_mcm_d"] for d in previous["contract"]["network"]["daily"]}
        assert node["daily_profile"] == expected
        assert set(expected) == {f"2026-11-{day:02}" for day in range(1, 31)}
        check_timing(expected, node["physical_timing_at_actual_cutoff"], cutoff)
        if node["selected_for_joint_mtd_subset"]:
            assert node["node"] in {"Dvalin", "Ormen Lange", "Visund"}
            selected_changes.append(node["physical_timing_at_actual_cutoff"]["delta_known_mcm_d"])
    subset = result["mtd_subset"]
    close(sum(selected_changes), subset["change_mcm_d"])
    close(actual_rate + sum(selected_changes), subset["monthly_before_future_unplanned_mcm_d"])
    close(subset["monthly_before_future_unplanned_mcm_d"] - result["workbook_trace"]["forecast_mcm_d"],
          subset["difference_from_workbook_before_future_unplanned_mcm_d"])
    bridge = result["mtd_alternative_existing_engine"]["bridge"]
    close(bridge["planned_maintenance_effect_mcm_d"], subset["change_mcm_d"])
    assert bridge["extra_unplanned_risk_full_month_change_mcm_d"] is bridge["unexplained_residual_mcm_d"] is None
    assert subset["complete_adjusted_forecast_mcm_d"] is subset["complete_adjustment_target_mcm_d"] is None
    assert result["decision"]["national_total_loss_mcm_d"] is None
    assert not subset["full_month_substitution_applied"]
    assert result["network_preserved"] == previous["contract"]["network"]
    assert all(day["incremental_plant_loss_mcm_d"] == 0 for day in result["network_preserved"]["daily"])
    assert result["routing_scenarios_preserved"] == previous["routing_scenarios"]
    scenarios = {row["scenario_id"]: row for row in previous["rich_scenarios"]}
    for row in result["rich_scenario_accounting"]:
        old = scenarios[row["scenario_id"]]
        assert row["daily_profile"] == {day["date"]: day["marketed_equivalent_loss_mcm_d"] for day in old["daily"]}
        assert row["monthly_assumed_loss_mcm_d"] == old["marketed_equivalent_loss_mcm_d"]
        check_timing(row["daily_profile"], row["timing"], cutoff)
        assert row["like_for_like_workbook_change_mcm_d"] is row["physical_loss_mcm_d"] is None
        assert not row["added_to_national_result"]
    assert result["frozen_current_dashboard"]["numeric_bridge_exact"]
    assert result["older_dashboard_replay"]["numeric_bridge_exact"]
    return {"node_profiles": len(old_nodes), "scenario_profiles": len(scenarios), "notices": len(result["notice_ledger"])}


def verify_exports(folder, result):
    exports = csv_tables(result)
    for name, rows in exports.items():
        with (folder / (name + ".csv")).open(encoding="utf-8-sig", newline="") as stream:
            assert list(csv.DictReader(stream)) == csv_rows(rows), name
    html = (folder / "report.html").read_text(encoding="utf-8")
    review = (folder / "review.md").read_text(encoding="utf-8")
    parser = ReportParser()
    parser.feed(html)
    assert not parser.stack and len(parser.ids) == len(set(parser.ids))
    for link in parser.links:
        assert not link.startswith(("https:", "http:", "//")), link
        if not link.startswith("#"):
            assert (folder / link.split("#")[0]).is_file(), link
    assert len(html) > 1_000_000 and "plotly.js" in html.lower()
    data = report_tables(result)
    assert read_json(folder / "report-tables.json") == data
    for headers, name in ((SUB_HEADERS, "substitutions"), (TIMING_HEADERS, "timing"),
                          (SCOPE_HEADERS, "scopes"), (SCENARIO_HEADERS, "scenarios")):
        assert markdown_table(headers, data[name]) in review, name
        if name != "scenarios":
            assert html_table(headers, data[name]) in html, name
    specs = {name: json.loads(chart.to_json()) for name, chart in figures(result).items()}
    assert read_json(folder / "charts.json") == specs
    decoder = json.JSONDecoder()
    for name, spec in specs.items():
        identifier = "chart-" + name
        assert identifier in parser.ids
        match = re.search(r'Plotly\.newPlot\(\s*"' + re.escape(identifier) + r'"\s*,\s*', html)
        assert match, name
        traces, length = decoder.raw_decode(html[match.end():])
        tail = html[match.end() + length:].lstrip().removeprefix(",").lstrip()
        layout, length = decoder.raw_decode(tail)
        tail = tail[length:].lstrip().removeprefix(",").lstrip()
        config, _ = decoder.raw_decode(tail)
        assert traces == spec["data"] and layout == spec["layout"], name
        assert config["responsive"] and config.get("displayModeBar", True) is not False
    # Check displayed chart values against accounting, not just renderer copies.
    a, b, d = result["substitution_subset"], result["mtd_subset"], result["diagnostics_at_actual_cutoff"]
    assert specs["forecast-comparison"]["data"][0]["y"] == [result["workbook_trace"]["forecast_mcm_d"],
        a["hypothetical_forecast_mcm_d"], d["actual_mtd_mcm_d"], b["monthly_before_future_unplanned_mcm_d"]]
    for trace, node in zip(specs["daily-losses"]["data"], [n for n in result["node_ledger"] if n["selected_for_joint_mtd_subset"]]):
        assert trace["name"] == node["node"]
        assert trace["x"] == list(node["daily_profile"]) and trace["y"] == list(node["daily_profile"].values())
    for trace in specs["group-sensitivity"]["data"]:
        rows = [r for r in result["rich_scenario_accounting"] if r["node"] == trace["name"] and r["scenario_kind"] == "stress_grid"]
        assert trace["x"] == [r["alpha"] for r in rows]
        assert trace["y"] == [r["timing"]["delta_known_mcm_d"] for r in rows]
    for phrase in ("Do not add A and B", "before future unplanned maintenance", "15 November", "Troll", "St Fergus", "conditional"):
        assert phrase in html, phrase
    assert "<script>" + get_plotlyjs() + "</script>" in html
    # Plotly itself contains a literal replacement-character matching regex.
    # Check prose separately from that verified, unmodified library source.
    prose = re.sub(r"<script\b[^>]*>[\s\S]*?</script>", "", html, flags=re.I)
    assert "\ufffd" not in prose + review
    return len(exports), len(specs)


def verify_offline(folder, result):
    with patch.object(socket.socket, "connect", blocked_connection), patch.object(socket, "create_connection", blocked_connection):
        replay = calculate(load_inputs())
        created = replay.pop("created_at")
        assert replay == {key: value for key, value in result.items() if key != "created_at"}
        replay["created_at"] = created
        with temporary_directory("norway") as scratch_name:
            scratch = Path(scratch_name)
            save_json(scratch / "results.json", replay)
            for name, rows in csv_tables(replay).items():
                write_csv(scratch / (name + ".csv"), rows)
                assert (scratch / (name + ".csv")).read_bytes() == (folder / (name + ".csv")).read_bytes()
            render(scratch)
            for name in ("review.md", "report.html", "charts.json", "report-tables.json"):
                assert (scratch / name).read_bytes() == (folder / name).read_bytes(), name
    receipt = {"status": "Passed", "network_blocked": True, "retrieval_attempted": False,
               "results_exact_excluding_created_at": True, "csvs_exact": len(csv_tables(result)),
               "reports_and_chart_specs_byte_exact": True, "temporary_output_removed": not scratch.exists(),
               "verified_at": datetime.now(timezone.utc).isoformat()}
    save_json(folder / "offline-replay.json", receipt)
    return receipt


def verify(folder=OUTPUT):
    folder = folder.resolve()
    if folder.parent != ROOT / "outputs/norway_review":
        raise ValueError("Use a flat Norway research directory")
    save_json(folder / "verification.json", {"status": "Checks in progress"})
    result = read_json(folder / "results.json")
    for name, digest in result["input_provenance"].items():
        assert file_hash(ROOT / name) == digest, name
    with patch.object(socket.socket, "connect", blocked_connection), patch.object(socket, "create_connection", blocked_connection):
        workbook_cells = verify_workbook(result)
        accounting = verify_accounting(result)
    offline = verify_offline(folder, result)
    csv_count, chart_count = verify_exports(folder, result)
    suites = list(ET.parse(folder / "tests.xml").getroot().iter("testsuite"))
    counts = {key: sum(int(s.get(key, 0)) for s in suites) for key in ("tests", "failures", "errors", "skipped")}
    assert counts["tests"] >= 200 and counts["failures"] == counts["errors"] == 0
    skipped = [{"class": case.get("classname"), "test": case.get("name"), "reason": case.find("skipped").get("message")}
               for case in ET.parse(folder / "tests.xml").getroot().iter("testcase") if case.find("skipped") is not None]
    assert counts["skipped"] == len(skipped) == 3
    assert {case["test"] for case in skipped} == {
        "test_diagnostics_preserved_but_proposals_follow_conditioned_residual",
        "test_halten_real_profile_and_supported_alternatives",
        "test_source_branch_without_reconciled_observation_is_not_actual"}
    assert all(case["class"] == "norway.tests.test_conditional_forecast.HaltenWorkbookTests"
               and case["reason"] == "Private reference workbooks absent" for case in skipped)
    focused_suites = list(ET.parse(folder / "accounting-tests.xml").getroot().iter("testsuite"))
    focused = {key: sum(int(s.get(key, 0)) for s in focused_suites) for key in ("tests", "failures", "errors", "skipped")}
    assert focused["tests"] >= 34 and focused["failures"] == focused["errors"] == focused["skipped"] == 0
    protected, documents = verify_preservation(folder)
    receipt = {"status": "Passed", "verified_at": datetime.now(timezone.utc).isoformat(),
               "tests": counts, "final_focused_accounting_tests": focused,
               "skipped_tests": skipped,
               "test_count_note": "Focused rerun overlaps the regression suite; counts must not be added as unique tests",
               "raw_xlsx_cells_checked": workbook_cells,
               "accounting_checked": accounting, "csv_exports_checked": csv_count,
               "interactive_charts_checked": chart_count, "offline_replay": offline,
               "protected_files_unchanged": protected, "unexpected_protected_changes": {},
               "git_head_branch_index_unchanged": True, "documents_appended_only": documents,
               "protected_2026_fitting_or_scoring": False, "operational_changes": False,
               "limitations": ["No matching-cutoff future-unplanned allowance; complete forecast and residual unavailable",
                               "Three-stream accounting subset, not complete national maintenance",
                               "Field-to-pipeline timing conditional; publication/gas-day identities unverified",
                               "Final rendered visual acceptance belongs to analyst; no browser used"]}
    save_json(folder / "verification.json", receipt)
    save_json(folder / "safety-after.json", {k: receipt[k] for k in (
        "verified_at", "protected_files_unchanged", "unexpected_protected_changes", "git_head_branch_index_unchanged", "documents_appended_only")})
    code = sorted((ROOT / "norway/analysis").glob("*maintenance_accounting*.py")) + [ROOT / "norway/tests/test_maintenance_accounting.py"]
    save_json(folder / "manifest.json", {"branch": git("branch", "--show-current"), "head": git("rev-parse", "HEAD"),
        "code": {p.relative_to(ROOT).as_posix(): file_hash(p) for p in code},
        "documents": {name: file_hash(ROOT / name) for name in documents},
        "outputs": {p.name: file_hash(p) for p in sorted(folder.iterdir()) if p.is_file() and p.name != "manifest.json"}})
    return receipt


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?", default=OUTPUT)
    print(json.dumps(verify(parser.parse_args().folder), ensure_ascii=False))
