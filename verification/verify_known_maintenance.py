"""Verify the saved historical dataset and interactive report without a browser."""

import argparse
import calendar
from collections import defaultdict
import hashlib
from html.parser import HTMLParser
import json
import math
from pathlib import Path
import re
from statistics import mean

ROOT = Path(__file__).resolve().parents[1]
METHODS = ("no_loss", "capped_capacity", "physical")
TRACE_SCOPES = ("Nyhamna feeds", "Oseberg", "Troll", "Visund")


class ReportMarkup(HTMLParser):
    def __init__(self):
        super().__init__()
        self.assets = []
        self.ids = set()
        self.in_chart_data = False
        self.chart_data = ""

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        if identifier := attrs.get("id"):
            self.ids.add(identifier)
        if tag == "script":
            self.in_chart_data = attrs.get("id") == "chart-data"
            if attrs.get("src"):
                self.assets.append(attrs["src"])
        if tag == "a" and attrs.get("href"):
            self.assets.append(attrs["href"])

    def handle_endtag(self, tag):
        if tag == "script":
            self.in_chart_data = False

    def handle_data(self, data):
        if self.in_chart_data:
            self.chart_data += data


def check_dataset(evidence):
    rows = evidence["rows"]
    assert len({(r["scope"], r["month"]) for r in rows}) == len(rows) == 96
    by_scope = defaultdict(list)
    model_days = 0
    for row in rows:
        assert row["month"] < "2026-01" and row["forecast_origin"] is None
        assert row["days"] == calendar.monthrange(*map(int, row["month"].split("-")))[1]
        for reference in row["reference_details"].values():
            assert len(reference["reference_months"]) == 12
            assert all(month < row["month"] for month in reference["reference_months"])
        if row["estimates_mcm_d"] is None:
            assert row["exclusions"] and "daily_model" not in row
            continue
        assert not row["exclusions"]
        assert math.isclose(row["observed_mcm_d"], sum(row["observed_fields_mcm_d"].values()))
        by_scope[row["scope"]].append(row)
        profile = row["daily_model"]
        assert len(profile) == row["days"]
        assert [day["date"] for day in profile] == [f"{row['month']}-{i:02}" for i in range(1, row["days"] + 1)]
        model_days += len(profile)
        for day in profile:
            assert math.isclose(day["physical_loss"], day["upstream_loss"] + day["incremental_plant_loss"],
                                abs_tol=1e-9)
            assert 0 <= day["incremental_plant_loss"] <= day["standalone_plant_loss"] + 1e-9
            assert 0 <= day["physical_loss"] <= day["capped_capacity_loss"] + 1e-9
            assert "observed" not in day
        for key, rate in row["loss_mcm_d"].items():
            assert math.isclose(rate, mean(day[key] for day in profile), abs_tol=1e-9)
        for asset, rate in row["unavailable_capacity_mcm_d"].items():
            assert math.isclose(rate, mean(day.get(f"unavailable:{asset}", 0) for day in profile), abs_tol=1e-9)
        for method, adjustment in zip(METHODS, (0, row["loss_mcm_d"]["capped_capacity_loss"], row["loss_mcm_d"]["physical_loss"])):
            estimate = row["reference_mcm_d"] - adjustment
            assert math.isclose(row["estimates_mcm_d"][method], estimate, abs_tol=1e-9)
            assert math.isclose(row["errors_mcm"][method], (estimate - row["observed_mcm_d"]) * row["days"], abs_tol=1e-9)

    for scope, observed in by_scope.items():
        primary = [r for r in observed if not r["scope_flags"]]
        summary = evidence["metrics"]["primary"][scope]
        assert summary["months"] == len(primary)
        for method in METHODS:
            rates = [r["errors_mcm_d"][method] for r in primary]
            volumes = [r["errors_mcm"][method] for r in primary]
            expected = (mean(map(abs, rates)), mean(rates), mean(map(abs, volumes)), sum(volumes))
            actual = summary["methods"][method]
            assert all(math.isclose(actual[key], value, abs_tol=1e-9) for key, value in zip(
                ("mae_mcm_d", "bias_mcm_d", "mean_abs_monthly_error_mcm", "net_volume_error_mcm"), expected))
    assert all(0 <= r["primary_scopes_mcm"] <= r["observed_scopes_mcm"] <= r["national_mcm"]
               for r in evidence["coverage"])
    return model_days


def check_charts(folder, evidence):
    markup = ReportMarkup()
    html = (folder / "report.html").read_text(encoding="utf-8")
    markup.feed(html)
    charts = json.loads(markup.chart_data)
    assert set(charts) == {"monthly-mae", "monthly-production", "event-loss"}
    assert set(charts) <= markup.ids and "Plotly.newPlot" in html
    review = (folder / "review.md").read_text(encoding="utf-8")
    links = markup.assets + re.findall(r"\]\(([^)]+)\)", review)
    assert all((folder / path).is_file() for path in links)
    assert "plotly.js" in (folder / "plotly.min.js").read_text(encoding="utf-8")[:200]
    assert all(word in review for word in ("Retrospective", "SODIR/NPD", "mcm/d", "mcm")) or (
        "retrospective" in review and "SODIR/NPD" in review)
    score = evidence["metrics"]["primary"]
    mae = charts["monthly-mae"]["data"]
    assert len(mae) == len(METHODS)
    for method, trace in zip(METHODS, mae):
        assert trace["y"] == [score[scope]["methods"][method]["mae_mcm_d"] for scope in trace["x"]]

    timeline = charts["monthly-production"]["data"]
    assert len(timeline) == len(TRACE_SCOPES) * 4
    for i, scope in enumerate(TRACE_SCOPES):
        rows = [r for r in evidence["rows"] if r["scope"] == scope]
        for offset, method in enumerate(("observed", *METHODS)):
            trace = timeline[i * 4 + offset]
            eligible = [r["estimates_mcm_d"] is not None and not r["scope_flags"] for r in rows]
            assert trace["x"] == [r["month"] + "-01" for r in rows]
            if method == "observed":
                assert trace["y"] == [r["observed_mcm_d"] for r in rows]
            else:
                assert trace["y"] == [r["estimates_mcm_d"][method] if valid else None
                                      for r, valid in zip(rows, eligible)]
                assert trace["customdata"] == [r["errors_mcm"][method] if valid else None
                                               for r, valid in zip(rows, eligible)]

    events = charts["event-loss"]
    assert len(events["data"]) == 9
    for index, menu in enumerate(events["layout"]["updatemenus"][0]["buttons"]):
        scope, month = menu["label"].split(" · ")
        row = next(r for r in evidence["rows"] if r["scope"] == scope and r["month"] == month)
        for trace, key in zip(events["data"][index * 3:index * 3 + 3],
                              ("capped_capacity_loss", "physical_loss", "incremental_plant_loss")):
            assert trace["x"] == [r["date"] for r in row["daily_model"]]
            assert trace["y"] == [r[key] for r in row["daily_model"]]
    return sum(len(chart["data"]) for chart in charts.values()), len(links)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, required=True)
    parser.add_argument("--test-note", default="", help="Separate test-run result to include in the report")
    args = parser.parse_args()
    evidence = json.loads((args.folder / "validation.json").read_text(encoding="utf-8"))
    model_days = check_dataset(evidence)
    traces, links = check_charts(args.folder, evidence)
    hashes = {path: meta["sha256"] for path, meta in evidence["inputs"].items()} | evidence["code_sha256"]
    for path, expected in hashes.items():
        with (ROOT / path).open("rb") as stream:
            assert hashlib.file_digest(stream, "sha256").hexdigest() == expected
    note = (f"Direct verification reconciled {len(evidence['rows'])} scope-months, {model_days:,} daily model rows, "
            f"{traces} interactive traces, {links} local links or assets, and {len(hashes)} input or code hashes. "
            f"{args.test_note} Rendered visual review remains pending.")
    receipt = {"scope_months": len(evidence["rows"]), "daily_model_rows": model_days, "chart_traces": traces,
               "local_assets_and_links": links, "input_and_code_hashes": len(hashes), "report_note": note}
    (args.folder / "verification.json").write_text(json.dumps(receipt, indent=2), encoding="utf-8")
    print(note)


if __name__ == "__main__":
    main()
