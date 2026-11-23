"""Independent v9 schedule/conversion, export and preservation checks; no browser."""
import argparse
import csv
from datetime import datetime, timezone, timedelta
import hashlib
import json
import math
from pathlib import Path
import re
import socket
import statistics
from unittest.mock import patch
import xml.etree.ElementTree as ET

import pandas as pd

from norway.analysis.maintenance_assumptions import validate_assumption_contract
from norway.analysis.maintenance_assumptions_evaluation import evaluate
from norway.analysis.maintenance_assumptions_inputs import BASE, OUTPUT, ALPHAS, PROTOCOL
from norway.analysis.maintenance_assumptions_research import tables as csv_tables
from norway.analysis.maintenance_assumptions_report import (
    tables, figures, ACTIVE_HEADERS, RICH_HEADERS, ROUTE_HEADERS, RULE_HEADERS, METRIC_HEADERS,
)
from norway.analysis.maintenance_shadow import calculate_snapshot, capacity_events
from norway.analysis.maintenance_shadow_inputs import ROOT, read_json, save_json, file_hash, git
from norway.analysis.maintenance_throughput_report import html_table, markdown_table
from norway.analysis.maintenance_tiers_research import blocked_connection, csv_rows
from norway.analysis.verify_maintenance_reconciliation import ReportParser, close
from norway.analysis.verify_maintenance_universe import independent_daily, verify_diagnostics


def independent_components(events, month, asset, ceiling, normal):
    """Raw hourly state cuts, independent of frames and field_month_effects.

    Recover availability, daily binding/restriction fractions and equal notice
    allocation directly. Loss also cross-checks the pre-existing independent
    v8 integrator. Oslo-day normalization is deliberately retained.
    """
    intervals = [(start, start+timedelta(hours=1), event["available"][start], event["event_id"])
                 for event in events if event["asset"] == asset
                 for start, unavailable in event["unavailable"].items() if unavailable > 0]
    daily, allocations = {}, {}
    days = pd.Period(month).days_in_month
    for number in range(1, days+1):
        day = f"{month}-{number:02}"
        start = pd.Timestamp(day, tz="Europe/Oslo").tz_convert("UTC")
        end = (start.tz_convert("Europe/Oslo")+pd.DateOffset(days=1)).tz_convert("UTC")
        cuts = sorted({start,end} | {max(start,a) for a,b,_,_ in intervals if a < end and b > start}
                      | {min(end,b) for a,b,_,_ in intervals if a < end and b > start})
        result = dict.fromkeys(("loss", "available", "without", "with", "unavailable", "restricted", "binding"), 0.)
        for left,right in zip(cuts,cuts[1:]):
            active = [(capacity,identity) for begin,finish,capacity,identity in intervals if begin <= left < finish]
            available = min((capacity for capacity,_ in active), default=ceiling)
            before,after = min(normal,ceiling), min(normal,available)
            loss = max(0.,before-after)
            weight = (right-left).total_seconds()/(end-start).total_seconds()
            for key,value in (("loss",loss),("available",available),("without",before),("with",after),
                              ("unavailable",ceiling-available),("restricted",ceiling-available > 1e-9),
                              ("binding",loss > 1e-9)):
                result[key] += value*weight
            binders = [identity for capacity,identity in active if abs(capacity-available) < 1e-9 and available < ceiling]
            for identity in binders:
                allocations[identity] = allocations.get(identity,0.)+loss*weight/len(binders)/days
        daily[day] = result
    return daily,allocations


def verify_scenarios(result, baseline, events):
    count = 0
    for scenario in result["rich_scenarios"]:
        alpha = scenario["alpha"]
        ceiling = scenario["technical_reference_ceiling_mcm_d"]
        q = alpha*scenario["dry_capability_mcm_d"]
        close(q,scenario["assumed_inlet_capability_mcm_d"])
        independent = independent_daily(events,result["month"],scenario["node"],ceiling,q)
        components,allocation = independent_components(events,result["month"],scenario["node"],ceiling,q)
        for day in scenario["daily"]:
            ref = components[day["date"]]
            close(day["inlet_loss_mcm_d"],independent[day["date"]])
            for key,target in (("inlet_loss_mcm_d","loss"),("available_inlet_capacity_mcm_d","available"),
                               ("inlet_without_maintenance_mcm_d","without"),("inlet_with_maintenance_mcm_d","with"),
                               ("unavailable_inlet_capacity_mcm_d","unavailable"),("restricted_fraction","restricted"),
                               ("binding_fraction","binding")):
                close(day[key],ref[target])
            close(day["marketed_equivalent_loss_mcm_d"],ref["loss"]/alpha)
            expected_status = "binding" if ref["binding"] > 1e-9 else "non_binding" if ref["restricted"] > 1e-9 else "no_restriction"
            assert day["binding_status"] == expected_status
            count += 1
        inlet = statistics.mean(independent.values())
        close(scenario["inlet_loss_mcm_d"],inlet)
        close(scenario["marketed_equivalent_loss_mcm_d"],inlet/alpha)
        close(scenario["calendar_equivalent_inlet_loss_mcm"],sum(independent.values()))
        close(scenario["calendar_equivalent_marketed_loss_mcm"],sum(independent.values())/alpha)
        close(scenario["restricted_day_equivalents"],sum(day["restricted"] for day in components.values()))
        close(scenario["binding_day_equivalents"],sum(day["binding"] for day in components.values()))
        close(scenario["non_binding_day_equivalents"],sum(day["restricted"]-day["binding"] for day in components.values()))
        assert set(allocation) == set(scenario["inlet_notice_allocations_mcm_d"])
        for identity,value in allocation.items():
            close(scenario["inlet_notice_allocations_mcm_d"][identity],value)
            close(scenario["marketed_notice_allocations_mcm_d"][identity],value/alpha)
        close(sum(allocation.values()),inlet)
        unavailable = statistics.mean(day["unavailable"] for day in components.values())
        close(scenario["monthly_unavailable_inlet_capacity_mcm_d"],unavailable)
        close(scenario["raw_fixed80_benchmark_mcm_d"],.8*unavailable)
        close(scenario["assumed_dry_equivalent_fixed80_mcm_d"],.8*unavailable/alpha)
        point = next(row for row in baseline["point_inventory"] if row["node"] == scenario["node"])
        close(scenario["raw_fixed80_benchmark_mcm_d"],point["fixed80_benchmark_mcm_d"])
        assert len(set(scenario["fields"])) == len(scenario["fields"])
        assert scenario["physical_production_loss_mcm_d"] is None
        assert not scenario["aggregation_allowed"] and not scenario["operational_adjustment_eligible"]
    for name in {row["node"] for row in result["rich_scenarios"]}:
        grid = [row for row in result["rich_scenarios"] if row["node"] == name and row["scenario_kind"] == "stress_grid"]
        assert [row["alpha"] for row in grid] == list(ALPHAS)
        primary = next(row for row in grid if row["is_primary"])
        comparison = next(row for row in result["active_comparisons"] if row["node"] == name)
        close(comparison["primary_assumed_marketed_loss_mcm_d"],primary["marketed_equivalent_loss_mcm_d"])
        close(comparison["stress_min_marketed_loss_mcm_d"],min(row["marketed_equivalent_loss_mcm_d"] for row in grid))
        close(comparison["stress_max_marketed_loss_mcm_d"],max(row["marketed_equivalent_loss_mcm_d"] for row in grid))
        assert [row["marketed_equivalent_loss_mcm_d"] for row in grid] == sorted(row["marketed_equivalent_loss_mcm_d"] for row in grid)
    for row in result["active_comparisons"]:
        retained = next(point for point in baseline["point_inventory"] if point["node"] == row["node"])
        assert row["v8_physical_loss_mcm_d"] == retained["physical_loss_mcm_d"]
        assert row["excel_assumptions"] == retained["retained_workbook_assumptions"]
        value = row["v8_physical_loss_mcm_d"] if row["v8_physical_loss_mcm_d"] is not None else row["primary_assumed_marketed_loss_mcm_d"]
        if value is not None:
            close(row["estimate_or_scenario_minus_raw_fixed80_mcm_d"],value-row["raw_fixed80_benchmark_mcm_d"])
            if row["excel_deduction_mcm_d"] is not None:
                close(row["excel_minus_estimate_or_scenario_mcm_d"],row["excel_deduction_mcm_d"]-value)
    for route in result["routing_scenarios"]:
        ceiling = baseline["route_diagnostics"]["capacity_envelope"]["technical_capacity_mcm_d"]
        daily = independent_daily(events,result["month"],"St Fergus",ceiling,route["reference_mcm_d"])
        components,_ = independent_components(events,result["month"],"St Fergus",ceiling,route["reference_mcm_d"])
        for row in route["daily"]:
            loss = daily[row["date"]]
            close(row["initial_displacement_mcm_d"],loss)
            close(row["rerouted_mcm_d"],loss*route["rerouting_fraction"])
            close(row["potential_lost_deliveries_mcm_d"],loss*(1-route["rerouting_fraction"]))
            close(row["binding_fraction"],components[row["date"]]["binding"])
            count += 1
        monthly = statistics.mean(daily.values())
        close(route["initial_displacement_mcm_d"],monthly)
        close(route["potential_lost_deliveries_mcm_d"],monthly*(1-route["rerouting_fraction"]))
        close(route["rerouted_mcm_d"],monthly*route["rerouting_fraction"])
        close(route["calendar_equivalent_lost_deliveries_mcm"],sum(daily.values())*(1-route["rerouting_fraction"]))
        assert route["physical_production_loss_mcm_d"] is None
        assert not route["aggregation_allowed"] and not route["operational_adjustment_eligible"]
    return count


def verify_history(result,folder):
    assert result["protocol"] == read_json(folder/"evaluation-protocol.json") == PROTOCOL
    actual = evaluate(folder)
    assert actual == result["evaluation"]
    capture = read_json(folder/"historical-target-capacity.json")
    assert capture["outcome"] == "success"
    assert set(capture["requested_ids"]) == {row["sid"] for row in capture["records"]}
    assert all(stamp < "2026" for row in capture["records"] for stamp in row["points"])
    assert actual["new_cases"] == 0 and actual["comparisons"] == []
    assert len({(row["node"],row["target"]) for row in actual["exclusions"]}) == 72
    assert all(row["reasons"] and row["target"] < "2026" for row in actual["exclusions"])
    assert all(row["MAE"] is None and row["cases"] == 0 for row in actual["metrics"])
    assert all(max(row["group_reference"]["reference_months"]) < row["target"] for row in actual["eligibility"])
    inherited = result["inherited_evaluation"]
    v5 = read_json(ROOT/inherited["strict_v5"]["source"])["evaluation"]
    assert inherited["strict_v5"]["metrics"] == [row for row in v5["metrics"] if row["cohort"] == "strict" and row["method"] in ("p90_12m","fixed80","persistence")]
    for metric in inherited["strict_v5"]["metrics"]:
        cases = [row for row in v5["comparisons"] if row["cohort"] == "strict" and row["method"] == metric["method"]
                 and (row["asset"] == metric["asset"] or metric["asset"] == "Common covered cohort")]
        errors = [row["prediction_mcm_d"]-row["observed_target_mcm_d"] for row in cases]
        assert all(row["target"] < "2026" for row in cases)
        assert len(errors) == metric["cases"]
        close(metric["MAE"],statistics.mean(abs(error) for error in errors))
        close(metric["RMSE"],math.sqrt(statistics.mean(error**2 for error in errors)))
        close(metric["bias"],statistics.mean(errors))
    for metric in inherited["aasta_v8"]["metrics"]:
        cases = [row for row in inherited["aasta_v8"]["comparisons"] if row["method"] == metric["method"]]
        errors = [row["prediction_mcm_d"]-row["observed_target_mcm_d"] for row in cases]
        assert all(row["target"] < "2026" for row in cases)
        close(metric["MAE"],statistics.mean(abs(error) for error in errors))
    return len(capture["records"])


def verify_exports(folder,result):
    exports = csv_tables(result)
    for name,rows in exports.items():
        with (folder/(name+".csv")).open(encoding="utf-8-sig",newline="") as stream:
            assert list(csv.DictReader(stream)) == csv_rows(rows),name
    assert read_json(folder/"dashboard-shadow.json") == result["contract"]
    html = (folder/"report.html").read_text(encoding="utf-8")
    review = (folder/"review.md").read_text(encoding="utf-8")
    parser = ReportParser()
    parser.feed(html)
    assert not parser.stack and len(parser.ids) == len(set(parser.ids))
    for link in parser.links:
        assert not link.startswith(("https:","http:","//")),link
        if not link.startswith("#"):
            assert (folder/link.split("#")[0]).is_file(),link
    assert (folder/"plotly.min.js").stat().st_size > 1_000_000
    data = tables(result)
    assert read_json(folder/"report-tables.json") == data
    for headers,key in ((ACTIVE_HEADERS,"active"),(RICH_HEADERS,"rich"),(ROUTE_HEADERS,"route"),
                        (RULE_HEADERS,"rules"),(METRIC_HEADERS,"metrics")):
        assert markdown_table(headers,data[key]) in review,key
        if key in ("active","rules"):
            assert html_table(headers,data[key]) in html,key
    specs = {name:json.loads(chart.to_json()) for name,chart in figures(result).items()}
    assert read_json(folder/"charts.json") == specs
    decoder = json.JSONDecoder()
    for name,spec in specs.items():
        identifier = name+"-plot"
        assert identifier in parser.ids
        match = re.search(r'Plotly\.newPlot\(\s*"'+re.escape(identifier)+r'"\s*,\s*',html)
        assert match,name
        observed_data,length = decoder.raw_decode(html[match.end():])
        tail = html[match.end()+length:].lstrip().removeprefix(",").lstrip()
        layout,length = decoder.raw_decode(tail)
        tail = tail[length:].lstrip().removeprefix(",").lstrip()
        config,_ = decoder.raw_decode(tail)
        assert observed_data == spec["data"] and layout == spec["layout"],name
        assert config["responsive"] and config["scrollZoom"]
        assert config.get("displayModeBar",True) is not False
    # Validate the renderer-to-calculation mapping, beyond identical JSON copies.
    for index,name in enumerate(dict.fromkeys(row["node"] for row in result["rich_scenarios"])):
        grid = [row for row in result["rich_scenarios"] if row["node"] == name and row["scenario_kind"] == "stress_grid"]
        trace = specs["rich-sensitivity"]["data"][2*index]
        assert trace["x"] == [row["alpha"] for row in grid]
        assert trace["y"] == [row["marketed_equivalent_loss_mcm_d"] for row in grid]
        primary = next(row for row in grid if row["is_primary"])
        assert specs["daily-scenarios"]["data"][2*index]["y"] == [row["marketed_equivalent_loss_mcm_d"] for row in primary["daily"]]
        close(specs["workbook-comparison"]["data"][0]["y"][index],primary["marketed_equivalent_loss_mcm_d"])
    for trace,fraction in zip(specs["routing-scenarios"]["data"],(0.,.5,1.)):
        assert trace["y"] == [row["potential_lost_deliveries_mcm_d"] for row in result["routing_scenarios"] if row["rerouting_fraction"] == fraction]
    inherited = result["inherited_evaluation"]["strict_v5"]["metrics"]
    assert specs["historical-error"]["data"][0]["y"] == [next(row["MAE"] for row in inherited if row["asset"] == "Common covered cohort" and row["method"] == method) for method in ("p90_12m","fixed80","persistence")]
    assert "Inherited v5" in json.dumps(specs["historical-error"])
    for phrase in ("No national total", "0.90", "confidence interval", "Vesterled", "gas lift", "inherited v5", "not established", "2026"):
        assert phrase.lower() in html.lower(),phrase
    for primary in (row for row in result["rich_scenarios"] if row["is_primary"]):
        assert f'{primary["marketed_equivalent_loss_mcm_d"]:.6f}' in html
    assert "\ufffd" not in html+review
    return len(exports),len(specs)


def verify_preservation(folder):
    before = read_json(folder/"safety-before.json")
    changes = {name: {"before":digest,"after":file_hash(ROOT/name) if (ROOT/name).is_file() else None}
               for name,digest in before["files"].items() if not (ROOT/name).is_file() or file_hash(ROOT/name) != digest}
    assert not changes,changes
    assert before["head"] == git("rev-parse","HEAD")
    assert before["branch"] == git("branch","--show-current")
    documents = read_json(folder/"document-baselines.json")
    for name,evidence in documents.items():
        current = (ROOT/name).read_bytes()
        assert hashlib.sha256(current[:evidence["bytes"]]).hexdigest() == evidence["sha256"],name
        assert len(current) >= evidence["bytes"]
    assert documents["docs/norwegian-review.md"]["sha256"] == before["checkpoint_before_sha256"]
    return len(before["files"]),documents


def verify(folder=OUTPUT):
    folder = folder.resolve()
    if folder.parent != ROOT/"outputs/norway_review":
        raise ValueError("Use a flat Norway run directory")
    save_json(folder/"verification.json",{"status":"Checks in progress"})
    result = read_json(folder/"results.json")
    baseline = read_json(BASE/"results.json")
    snapshot = read_json(BASE/"raw-snapshot.json")
    for name,digest in read_json(BASE/"manifest.json")["outputs"].items():
        assert file_hash(BASE/name) == digest,name
    for name,digest in result["input_provenance"].items():
        assert file_hash(ROOT/name) == digest,name
    with patch.object(socket.socket,"connect",blocked_connection), patch.object(socket,"create_connection",blocked_connection):
        assert calculate_snapshot(snapshot) == baseline["calculation"]
        assert result["point_inventory_v8_preserved"] == baseline["point_inventory"]
        validate_assumption_contract(result["contract"],baseline["contract"])
        events,ledger,unresolved,_ = capacity_events(snapshot)
        assert result["notice_ledger_v8_preserved"] == ledger
        assert not set(unresolved).intersection(("Åsgard","Kristin","Njord","St Fergus"))
        verify_diagnostics(baseline,snapshot,BASE)
        daily_count = verify_scenarios(result,baseline,events)
        captures = verify_history(result,folder)
    coverage = result["coverage"]
    assert len(result["estimation_rules"]) == len(result["contract"]["nodes"]) == 33
    active = [row for row in baseline["point_inventory"] if row["positive_notice_ids"]]
    physical = {row["node"] for row in active if row["physical_loss_mcm_d"] is not None}
    assumed = {row["node"] for row in result["rich_scenarios"]}
    routing = {row["node"] for row in result["routing_scenarios"]}
    assert len(physical) == coverage["v9_preserved_physical_points"] == 6
    assert len(physical|assumed) == coverage["v9_production_estimate_or_scenario_points"] == 9
    assert {row["node"] for row in active} == physical|assumed|routing
    assert coverage["v9_quantitatively_addressed_points"] == 10
    assert sum(len(row["positive_notice_ids"]) for row in active if row["node"] in physical|assumed) == coverage["v9_production_estimate_or_scenario_notices"] == 23
    assert coverage["v9_quantitatively_addressed_notices"] == 25
    assert coverage["national_additive_loss_mcm_d"] is result["decision"]["forecast_adjustment_mcm_d"] is None
    csv_count,chart_count = verify_exports(folder,result)
    suites = list(ET.parse(folder/"tests.xml").getroot().iter("testsuite"))
    counts = {key:sum(int(suite.get(key,0)) for suite in suites) for key in ("tests","failures","errors","skipped")}
    assert counts["tests"] >= 180 and counts["failures"] == counts["errors"] == counts["skipped"] == 0
    protected,documents = verify_preservation(folder)
    receipt = {
        "status":"Passed", "verified_at":datetime.now(timezone.utc).isoformat(), "tests":counts,
        "current_daily_scenario_rows_independently_checked":daily_count,
        "rich_scenarios":len(result["rich_scenarios"]), "routing_scenarios":len(result["routing_scenarios"]),
        "csv_exports_checked":csv_count, "interactive_charts_checked":chart_count,
        "historical_target_series_captured":captures, "new_identifiable_rich_group_pairs":0,
        "pre2026_group_month_pairs_excluded":72, "v8_physical_calculation_exact":True,
        "v8_contract_values_and_nulls_exact":True, "protected_files_unchanged":protected,
        "unexpected_protected_changes":{}, "git_head_branch_index_unchanged":True,
        "documents_appended_only":documents, "network_blocked_during_calculation_checks":True,
        "protected_2026_fitting_or_scoring":False, "browser_rendered":False, "operational_adoption":False,
        "checks":["Independent clipped-hour/Oslo-day inlet and marketed-equivalent arithmetic, notice allocation and fixed80",
                  "Route displacement and rerouting separately reconcile without promotion to production",
                  "All 33 rules and 10 active nodes represented; preserved physical/null values exact",
                  "Predeclared common historical cohort replay; inherited score arithmetic separate",
                  "CSV, report tables, actual embedded Plotly calls, interactions and local assets consistent",
                  "Baseline run hashes, protected files, branch, HEAD and Git index preserved"],
        "limitations":["User performs final rendered visual inspection", "No new isolated rich-group accuracy score",
                       "Assumed constant alpha and unverified rerouting; no national sum or operational adjustment",
                       "Inherited NumPy/pandas timedelta deprecation warnings remain"]}
    save_json(folder/"verification.json",receipt)
    save_json(folder/"safety-after.json",{key:receipt[key] for key in ("verified_at","protected_files_unchanged","unexpected_protected_changes","git_head_branch_index_unchanged","documents_appended_only")})
    code = sorted((ROOT/"norway/analysis").glob("*maintenance_assumptions*.py"))+[ROOT/"norway/tests/test_maintenance_assumptions.py"]
    save_json(folder/"manifest.json",{
        "branch":git("branch","--show-current"), "head":git("rev-parse","HEAD"),
        "code":{path.relative_to(ROOT).as_posix():file_hash(path) for path in code},
        "documents":{name:file_hash(ROOT/name) for name in documents},
        "outputs":{path.name:file_hash(path) for path in sorted(folder.iterdir()) if path.is_file() and path.name != "manifest.json"}})
    return receipt


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder",type=Path,nargs="?",default=OUTPUT)
    print(json.dumps(verify(parser.parse_args().folder),ensure_ascii=False))
