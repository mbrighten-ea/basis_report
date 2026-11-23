"""V11 independent accounting, consumer exports and preservation receipt."""
import argparse
import csv
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import socket
import statistics
from unittest.mock import patch
import xml.etree.ElementTree as ET

from plotly.offline import get_plotlyjs

from report_outputs import temporary_directory
from norway.analysis.maintenance_backend_research import OUTPUT, load_inputs, calculate, tables as csv_tables
from norway.analysis.maintenance_backend_report import figures, tables, DRIVER_HEADERS, SCOPE_HEADERS, COMPARISON_HEADERS
from norway.analysis.maintenance_shadow_inputs import ROOT, read_json, save_json, file_hash, git
from norway.analysis.maintenance_tiers_research import blocked_connection, csv_rows, write_csv
from norway.analysis.verify_maintenance_reconciliation import close, ReportParser
from norway.analysis.maintenance_throughput_report import html_table, markdown_table


def verify_arithmetic(result):
    detail, w = result["maintenance"], result["waterfall"]
    count = 0
    for effect in [*detail["physical_effects"].values(), *detail["rich_scenarios"]]:
        alpha = effect["alpha"]
        day_loss, day_weight = {}, {}
        for row in effect["intervals"]:
            c, a, q = [row[key] for key in ("technical_capacity_mcm_d", "available_capacity_mcm_d", "normal_throughput_mcm_d")]
            assert c > 0 and 0 <= a <= c and q >= 0
            before, after = min(q, c), min(q, a)
            close(before, row["production_without_maintenance_mcm_d"])
            close(after, row["production_with_maintenance_mcm_d"])
            loss = max(0., before - after)
            close(loss, row["loss_mcm_d"])
            close(loss / alpha, row["marketed_equivalent_loss_mcm_d"])
            day = row["date"]
            day_loss[day] = day_loss.get(day, 0.) + loss / alpha * row["fraction_of_day"]
            day_weight[day] = day_weight.get(day, 0.) + row["fraction_of_day"]
            count += 1
        for weight in day_weight.values(): close(weight, 1.)
        for row in effect["daily"]: close(day_loss[row["date"]], row["marketed_equivalent_loss_mcm_d"])
        close(statistics.mean(day_loss.values()), effect["marketed_equivalent_loss_mcm_d"])
    selected = [s for s in detail["streams"] if s["joint_eligible"]]
    total_delta = 0.
    for stream in detail["streams"]:
        profile = stream["daily_loss_mcm_d"]
        elapsed = [v for day,v in profile.items() if day <= w["actuals_cutoff"]]
        future = [v for day,v in profile.items() if day > w["actuals_cutoff"]]
        delta = (len(future) * statistics.mean(elapsed) - sum(future)) / len(profile)
        close(delta, stream["timing"]["delta_known_mcm_d"])
        close(statistics.mean(profile.values()), stream["monthly_loss_mcm_d"])
        for day, loss in profile.items():
            close(loss, sum(p[day] for p in stream["category_profiles"].values()))
            close(loss, sum(p[day] for p in stream["notice_profiles"].values()))
        if stream["joint_eligible"]: total_delta += delta
    close(total_delta, w["quantified_subset_adjustment_mcm_d"])
    close(sum(v["delta_known_mcm_d"] for v in w["known_categories"].values()), total_delta)
    for day, total in detail["accounting"]["daily_loss_mcm_d"].items():
        close(total, sum(s["daily_loss_mcm_d"][day] for s in selected))
    fields = [f for s in selected if s["effect_basis"] != "incremental_downstream" for f in s["connected_fields"]]
    assert len(fields) == len(set(fields))
    for row in detail["network"]["intervals"]:
        close(row["marketed_equivalent_loss_mcm_d"], max(0., row["surviving_upstream_feed_mcm_d"] - row["available_processing_capacity_mcm_d"]))
    assert w["planned_maintenance_effect_mcm_d"] is w["remaining_difference_mcm_d"] is w["unexplained_residual_mcm_d"] is None
    assert not w["complete"] and not w["legacy_known_adjustment_added"] and not w["full_month_substitution_applied"]
    assert w["waterfall_steps"][1]["change_mcm_d"] is None
    assert len(detail["nodes"]) == 33 and len(detail["notices"]) == 26
    assert sum(n["positive_restriction"] for n in detail["notices"]) == 25
    assert w["actuals_cutoff"] == result["v10_regression"]["actuals_cutoff"] == "2026-11-15"
    close(result["v10_regression"]["three_node_mtd_change_mcm_d"], -1.7922277771804063)
    close(result["v10_regression"]["compatible_substitution_mcm_d"], .11652685244922001)
    for row in result["matched_input_comparisons"]:
        assert row["future_unknown_old_mcm_d"] == row["future_unknown_new_mcm_d"]
        assert row["selected_fields_old_mcm_d"] == row["selected_fields_new_mcm_d"]
        close(sum(d["change_mcm_d"] for d in row["drivers"]), row["backend_quantified_subset_change_mcm_d"])
    assert result["future_month"]["adjusted_forecast_mcm_d"] is None
    return count


def verify_exports(folder, result):
    exports = csv_tables(result)
    for name, rows in exports.items():
        with (folder / (name + ".csv")).open(encoding="utf-8-sig", newline="") as stream:
            assert list(csv.DictReader(stream)) == csv_rows(rows), name
    assert read_json(folder / "waterfall.json") == result["waterfall"]
    html = (folder / "report.html").read_text(encoding="utf-8")
    review = (folder / "review.md").read_text(encoding="utf-8")
    parser = ReportParser()
    parser.feed(html)
    assert not parser.stack and len(parser.ids) == len(set(parser.ids))
    for link in parser.links:
        assert not link.startswith(("http:", "https:", "//")), link
        if not link.startswith("#"): assert (folder / link.split("#")[0]).is_file(), link
    assert "<script>" + get_plotlyjs() + "</script>" in html
    assert "\ufffd" not in re.sub(r"<script\b[^>]*>[\s\S]*?</script>", "", html, flags=re.I) + review
    data = tables(result)
    assert read_json(folder / "report-tables.json") == data
    for headers,key in ((DRIVER_HEADERS, "drivers"), (SCOPE_HEADERS, "scopes"), (COMPARISON_HEADERS, "comparisons")):
        assert html_table(headers, data[key]) in html
        assert markdown_table(headers, data[key]) in review
    specs = {name: json.loads(fig.to_json()) for name,fig in figures(result).items()}
    assert read_json(folder / "charts.json") == specs
    decoder = json.JSONDecoder()
    for name, spec in specs.items():
        match = re.search(r'Plotly\.newPlot\(\s*"v11-' + re.escape(name) + r'"\s*,\s*', html)
        assert match, name
        series,length = decoder.raw_decode(html[match.end():])
        tail = html[match.end()+length:].lstrip().removeprefix(",").lstrip()
        layout,length = decoder.raw_decode(tail)
        config,_ = decoder.raw_decode(tail[length:].lstrip().removeprefix(",").lstrip())
        assert series == spec["data"] and layout == spec["layout"]
        assert config["responsive"] and config["scrollZoom"] and config.get("displayModeBar",True) is not False
    selected = [s for s in result["maintenance"]["streams"] if s["joint_eligible"]]
    assert specs["drivers"]["data"][0]["x"] == [s["node"] for s in selected]
    assert specs["drivers"]["data"][0]["y"] == [s["timing"]["delta_known_mcm_d"] for s in selected]
    for trace, s in zip(specs["daily"]["data"], selected):
        assert trace["x"] == list(s["daily_loss_mcm_d"]) and trace["y"] == list(s["daily_loss_mcm_d"].values())
    for trace in specs["alpha"]["data"]:
        grid = [r for r in result["maintenance"]["rich_scenarios"] if r["node"] == trace["name"] and r["scenario_kind"] == "stress_grid"]
        assert trace["x"] == [r["alpha"] for r in grid] and trace["y"] == [r["marketed_equivalent_loss_mcm_d"] for r in grid]
    for phrase in ("unavailable", "not a national forecast", "Troll regression", "St Fergus", "known-unplanned", "No December forecast"):
        assert phrase in html, phrase
    return len(exports), len(specs)


def verify_offline(folder, result):
    from norway.analysis.maintenance_backend_report import render
    with patch.object(socket.socket, "connect", blocked_connection), patch.object(socket, "create_connection", blocked_connection):
        inputs = load_inputs()
        replay = calculate(inputs)
        assert {k:v for k,v in replay.items() if k != "created_at"} == {k:v for k,v in result.items() if k != "created_at"}
        assert read_json(folder / "raw-snapshot.json") == inputs["snapshot"]
        with temporary_directory("norway") as scratch_name:
            scratch = Path(scratch_name)
            save_json(scratch / "results.json", replay)
            for name, rows in csv_tables(replay).items():
                write_csv(scratch / (name + ".csv"), rows)
                assert (scratch / (name + ".csv")).read_bytes() == (folder / (name + ".csv")).read_bytes(), name
            render(scratch)
            for name in ("review.md", "report.html", "charts.json", "report-tables.json"):
                assert (scratch / name).read_bytes() == (folder / name).read_bytes(), name
    receipt = {"status": "Passed", "network_blocked": True, "retrieval_attempted": False,
               "results_exact_except_execution_timestamp": True, "csvs_and_reports_byte_exact": True,
               "v10_replayed_exactly": True, "v8_physical_calculation_exact": True,
               "temporary_output_removed": not scratch.exists(), "verified_at": datetime.now(timezone.utc).isoformat()}
    save_json(folder / "offline-replay.json", receipt)
    return receipt


def verify_preservation(folder):
    before = read_json(folder / "safety-before.json")
    allowed = read_json(folder / "allowed-source-edits.json")
    changed = {}
    for name, digest in before["files"].items():
        actual = file_hash(ROOT / name) if (ROOT / name).is_file() else None
        if actual != digest: changed[name] = {"before": digest, "after": actual}
    assert set(changed) == set(allowed)
    assert all(changed[n]["before"] == allowed[n] and changed[n]["after"] for n in allowed)
    assert git("rev-parse", "HEAD") == before["head"]
    assert git("branch", "--show-current") == before["branch"]
    docs = read_json(folder / "document-baselines.json")
    for name, info in docs.items():
        current = (ROOT / name).read_bytes()
        assert len(current) >= info["bytes"] and hashlib.sha256(current[:info["bytes"]]).hexdigest() == info["sha256"]
    return len(before["files"]) - len(changed), changed, docs


def verify(folder=OUTPUT):
    folder = folder.resolve()
    if folder.parent != ROOT / "outputs/norway_review": raise ValueError("Use a flat Norway run")
    save_json(folder / "verification.json", {"status": "Checks in progress"})
    result = read_json(folder / "results.json")
    for name,digest in result["input_provenance"].items(): assert file_hash(ROOT / name) == digest, name
    interval_count = verify_arithmetic(result)
    offline = verify_offline(folder, result)
    csv_count, chart_count = verify_exports(folder, result)
    suites = list(ET.parse(folder / "tests.xml").getroot().iter("testsuite"))
    counts = {k:sum(int(s.get(k,0)) for s in suites) for k in ("tests", "failures", "errors", "skipped")}
    assert counts["failures"] == counts["errors"] == 0
    cases = list(ET.parse(folder / "tests.xml").getroot().iter("testcase"))
    assert {"norway.tests.test_maintenance_backend", "norway.tests.test_maintenance_accounting",
            "norway.tests.test_maintenance_assumptions", "norway.tests.test_maintenance_throughput"} <= {c.get("classname") for c in cases}
    skips = [{"class":c.get("classname"), "test":c.get("name"), "reason":c.find("skipped").get("message")}
             for c in cases if c.find("skipped") is not None]
    assert counts["skipped"] == len(skips)
    assert all(s["class"] == "norway.tests.test_conditional_forecast.HaltenWorkbookTests" and s["reason"] == "Private reference workbooks absent" for s in skips)
    unchanged, changed, docs = verify_preservation(folder)
    receipt = {"status":"Passed", "verified_at":datetime.now(timezone.utc).isoformat(), "tests_junit":counts,
        "skipped_tests":skips, "intervals_independently_checked":interval_count,
        "csv_exports_checked":csv_count, "interactive_charts_checked":chart_count, "offline_replay":offline,
        "preexisting_files_unchanged":unchanged, "intentional_source_extensions":changed,
        "unexpected_changes":{}, "head_branch_index_preserved":True, "documents_appended_only":list(docs),
        "protected_2026_fitting_or_scoring":False, "operational_forecast_or_dashboard_changed":False,
        "complete_national_adjustment_available":False,
        "limitations":["Conditional Oseberg/Troll MTD inclusion requires analyst review", "Three rich groups and export attribution unresolved",
                       "No matching fifteen-day future-unknown allowance", "No dated December baseline/schedule", "Final visual acceptance by analyst; no browser used"]}
    save_json(folder / "verification.json", receipt)
    save_json(folder / "safety-after.json", {k:receipt[k] for k in ("verified_at", "preexisting_files_unchanged", "intentional_source_extensions", "unexpected_changes", "head_branch_index_preserved")})
    code = [ROOT / "norway/maintenance_backend.py", ROOT / "norway/maintenance_waterfall.py", ROOT / "norway/tests/test_maintenance_backend.py"]
    code += sorted((ROOT / "norway/analysis").glob("*maintenance_backend*.py"))
    code += [ROOT / name for name in changed]
    save_json(folder / "manifest.json", {"branch":git("branch", "--show-current"), "head":git("rev-parse", "HEAD"),
        "code":{p.relative_to(ROOT).as_posix():file_hash(p) for p in code},
        "documents":{name:file_hash(ROOT / name) for name in docs},
        "outputs":{p.name:file_hash(p) for p in sorted(folder.iterdir()) if p.is_file() and p.name != "manifest.json"}})
    return receipt


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?", default=OUTPUT)
    print(json.dumps(verify(parser.parse_args().folder), ensure_ascii=False))
