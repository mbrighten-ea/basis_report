"""Check a retained maintenance-model export with only the standard library."""
import argparse
from collections import defaultdict
from datetime import date, datetime, timedelta
import hashlib
import json
from math import isclose, isfinite
from pathlib import Path
import re
from statistics import mean

from .html_checks import ReportHTML


ROOT = Path(__file__).resolve().parents[1]
CAPACITY = "maintenance_capacity"
IMPACT = "physical_supply_impact"
PRODUCTION_SCOPE = "NO:conditional-production"
AGGREGATE_SCOPE = "NO:gassco-fields-and-plants"


def same(actual, expected):
    if expected is None:
        assert actual is None
    else:
        assert actual is not None and isfinite(actual) and isclose(actual, expected, rel_tol=0., abs_tol=1e-9), (actual, expected)


def verify_rows(rows):
    groups = defaultdict(dict)
    for row in rows:
        group = groups[row["asset"]]
        key = (row["grain"], row["delivery_start"])
        assert key not in group, key
        group[key] = row
    for group in groups.values():
        days = [row for (grain, _), row in sorted(group.items()) if grain == "day"]
        month, = [row for (grain, _), row in group.items() if grain == "month"]
        start = date.fromisoformat(month["delivery_start"])
        end = date.fromisoformat(month["delivery_end_exclusive"])
        assert [row["delivery_start"] for row in days] == [
            (start + timedelta(days=offset)).isoformat() for offset in range((end - start).days)]
        for day in days:
            assert day["delivery_end_exclusive"] == (date.fromisoformat(day["delivery_start"]) + timedelta(days=1)).isoformat()
            for metric, rate in day["rates_mcm_d"].items():
                same(day["calendar_exposure_mcm"][metric], rate)
                expected = rate * day["hours"] / 24 if rate is not None and day["hours"] is not None else None
                same(day["volumes_mcm"][metric], expected)
        for measure, reducer in (("rates_mcm_d", mean), ("calendar_exposure_mcm", sum), ("volumes_mcm", sum)):
            for metric, value in month[measure].items():
                values = [row[measure][metric] for row in days]
                same(value, None if None in values else reducer(values))
        hours = [row["hours"] for row in days]
        same(month["hours"], None if None in hours else sum(hours))
    return groups


def verify_chart(html, specs, limits, groups):
    expected = {
        "binding-chart": [(1, CAPACITY, "Dvalin", "announced_unavailable"),
                          (1, IMPACT, "Dvalin", "known_production_loss")],
        "loss-chart": [(i, IMPACT, PRODUCTION_SCOPE, "known_production_loss") for i in (0, 1)],
        "archive-chart": [(i, CAPACITY, AGGREGATE_SCOPE, "provider_unavailable") for i in (2, 3)],
    }
    assert set(specs) == set(expected) and set(expected) <= set(html.ids)
    assert len(html.ids) == len(set(html.ids))
    for tag in ("html", "head", "body", "main", "table", "tr", "th", "td", "script"):
        assert html.tags.count(tag) == html.closed_tags.count(tag)
    for name, sources in expected.items():
        assert specs[name]["layout"]["yaxis"]["title"]["text"] == "mcm/d"
        for trace, (run, dataset, asset, metric) in zip(specs[name]["data"], sources, strict=True):
            rows = [r for (grain, _), r in sorted(groups[run][dataset][asset].items()) if grain == "day"]
            assert trace["x"] == [r["delivery_start"] for r in rows]
            assert trace["y"] == [r["rates_mcm_d"][metric] for r in rows]
    assert specs["archive-chart"]["layout"]["shapes"][0]["x0"] == limits["delivery_from"]
    table, = html.tables
    for asset, capacity, exposure, loss in table[1:]:
        cap = groups[1][CAPACITY][asset]["month", "2026-11-01"]
        impact = groups[1][IMPACT][asset]["month", "2026-11-01"]
        values = [cap["rates_mcm_d"]["announced_unavailable"], cap["volumes_mcm"]["announced_unavailable"],
                  impact["rates_mcm_d"]["known_production_loss"]]
        assert [capacity, exposure, loss] == [format(v, ".3g") if v is not None else "Unavailable" for v in values]


def verify(folder):
    payload = json.loads((folder / "model.json").read_bytes())
    runs = payload["runs"]
    assert len(runs) == 4
    assert all(datetime.fromisoformat(run["forecast_origin"]).utcoffset() == timedelta(0) for run in runs)
    assert [run["month"] for run in runs] == ["2026-11"] * 2 + ["2025-11"] * 2
    development = payload["development"]
    assert all(month < "2026" for month in development["development_sample_months"])
    for forecast in development["forecasts"].values():
        pairs = zip(forecast["training_origins"], forecast["training_outcome_cutoffs"], strict=True)
        assert all(origin < outcome < development["origin"] for origin, outcome in pairs)
    groups = [{dataset: verify_rows(run[dataset]) for dataset in (CAPACITY, IMPACT)} for run in runs]
    for run, group in zip(runs[:2], groups[:2], strict=True):
        loss = group[IMPACT][PRODUCTION_SCOPE]
        for key, row in loss.items():
            selected = run["coverage"]["quantified_production_nodes"]
            same(row["rates_mcm_d"]["known_production_loss"],
                 sum(group[IMPACT][asset][key]["rates_mcm_d"]["known_production_loss"] for asset in selected))
        for row in group[IMPACT]["St Fergus"].values():
            assert row["coverage"] == "routing_only" and row["rates_mcm_d"]["known_production_loss"] is None
        assert any(row["rates_mcm_d"]["announced_unavailable"] > 0 for row in group[CAPACITY]["St Fergus"].values())
        bridge = run["operational_review"]
        same(bridge["conditional_outlook_mcm_d"], bridge["actual_mtd_mcm_d"] + bridge["known_change_mcm_d"] + bridge["future_change_mcm_d"])
    for run in runs[2:]:
        assert run["origin_kind"] == "archived_provider_storage_vintage" and not run[IMPACT]
        assert all(row["volumes_mcm"]["provider_unavailable"] is None for row in run[CAPACITY])
    comparisons = payload["maintenance_revisions"]
    assert comparisons[1]["notice_changes"] is None and not comparisons[1][IMPACT]
    for comparison, before, after in zip(comparisons, runs[::2], runs[1::2], strict=True):
        assert (comparison["from_origin"], comparison["to_origin"]) == (before["forecast_origin"], after["forecast_origin"])
        for dataset in (CAPACITY, IMPACT):
            for row in comparison[dataset]:
                for measure in ("rates_mcm_d", "volumes_mcm", "calendar_exposure_mcm"):
                    left, right = (row[f"{side}_{measure}"] or {} for side in ("from", "to"))
                    for key, delta in row[f"delta_{measure}"].items():
                        comparable = row["from_stage"] == row["to_stage"] and left.get(key) is not None and right.get(key) is not None
                        same(delta, right[key] - left[key] if comparable else None)
    provenance = payload["run_provenance"]
    run_data = {key: value for key, value in payload.items() if key != "run_provenance"}
    assert hashlib.sha256(json.dumps(run_data, sort_keys=True).encode()).hexdigest() == provenance["run_id"]
    references = {ref["path"]: ref["sha256"] for ref in provenance["code"]}
    for run in runs:
        inputs = run["input_references"]
        references.update((ref["path"], ref["sha256"]) for ref in (inputs["files"] if isinstance(inputs, dict) else inputs))
    for name, expected in references.items():
        with (ROOT / name).open("rb") as handle:
            assert hashlib.file_digest(handle, "sha256").hexdigest() == expected, name
    report = (folder / "report.html").read_text(encoding="utf-8")
    review = (folder / "review.md").read_text(encoding="utf-8")
    chart_data = re.search(r'<script id="chart-data" type="application/json">(.*?)</script>', report, re.S)
    html = ReportHTML(report)
    assert chart_data and "Plotly.newPlot" in report and "plotly.js v" in report
    assert set(html.assets) == {"model.json", "review.md", "verification.json"}
    for target in set(html.assets) | set(re.findall(r"\]\(([^)]+)\)", review)):
        assert target == "verification.json" or (folder / target).is_file(), target
    verify_chart(html, json.loads(chart_data[1]), development, groups)
    return {"status": "passed", "run_id": provenance["run_id"], "daily_rows": sum(
        row["grain"] == "day" for run in runs for dataset in (CAPACITY, IMPACT) for row in run[dataset]),
        "vintages": len(runs), "comparisons": len(comparisons), "chart_traces_checked": 6,
        "file_hashes_checked": len(references), "standard_library_consumer": True, "rendered_review": "pending analyst review"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    folder = parser.parse_args().folder
    result = json.dumps(verify(folder), indent=2) + "\n"
    (folder / "verification.json").write_text(result, encoding="utf-8")
    print(result, end="")


if __name__ == "__main__":
    main()
