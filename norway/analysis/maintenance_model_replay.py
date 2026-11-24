"""Offline reproduction of the M1 examples from retained, qualified inputs."""
import argparse
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
from statistics import mean
import subprocess
import sys

from .. import maintenance_forecast, production
from ..maintenance_model import PRODUCTION_SCOPE, archived_capacity, compare_vintages, run_model
from ..workbooks import cell, month_row
from .maintenance_accounting_inputs import read_registered_book
from .maintenance_workflow_run import OUTPUT as INPUTS, ROOT, digest, save


def read(path):
    return json.loads(path.read_bytes())


def file_reference(path):
    return {"path": path.relative_to(ROOT).as_posix(), "sha256": digest(path)}


def check_equal(value, expected, label):
    if value is None or expected is None:
        matches = value is expected
    else:
        matches = math.isclose(value, expected, rel_tol=0., abs_tol=1e-9)
    if not matches:
        raise ValueError(f"{label}: expected {expected}, got {value}")


def monthly(run, dataset, asset):
    return next(row["rates_mcm_d"] for row in run[dataset] if row["grain"] == "month" and row["asset"] == asset)


def operational_replay(snapshot, workbook, snapshot_path, actuals, registration, evidence, reference_paths):
    month = snapshot["month"]
    actual = actuals["observations"]
    row = month_row(workbook, production.SHEET, "E", month)
    d = production.diagnostics(cell(workbook, production.SHEET, f"HN{row}"),
                               mean(r["actual_mcm_d"] for r in actual), month, [r["date"] for r in actual])
    references = {
        "files": [file_reference(p) for p in [snapshot_path, *reference_paths]],
        "registration_id": registration["id"], "workbook_registered_at": registration["registered_at"],
        "workbook_cell": f"{production.SHEET}!HN{row}",
        "production_workbook": registration["sources"]["production"]["sha256"],
        "flows_workbook": registration["sources"]["flows"]["sha256"],
        "actuals": {k: actuals.get(k) for k in ("source", "snapshot_id", "observation_cutoff", "retrieved_at",
                                               "source_publication_at", "provider_updated_at")},
    }
    return run_model(snapshot, workbook, input_references=references,
                     actuals=actual, diagnostics=d, forecast_evidence=evidence)


def verify_receipt(run, profile, expected):
    rows = [row for row in run["physical_supply_impact"] if row["grain"] == "day" and row["asset"] == PRODUCTION_SCOPE]
    if set(profile) != {row["delivery_start"] for row in rows}:
        raise ValueError("Approved replay profile has a different delivery window")
    for row in rows:
        day = row["delivery_start"]
        check_equal(row["rates_mcm_d"]["known_production_loss"], profile[day], day)
    for key, value in expected.items():
        check_equal(run["operational_review"][key], value, key)


def development_example(history, path):
    samples = [s for s in history["samples"] if int(s["month"][:4]) < 2026]
    captured = next(s for s in samples if s["month"] == "2025-11")
    dates = sorted(archived_date for archived_date in captured["classification"]["daily_envelope_mcm_d"])
    if not dates or len(dates) != captured["remaining_days"]:
        raise ValueError("Development sample lacks the retained classified window")
    from ..maintenance import calendar_dates
    days = calendar_dates(captured["month"])
    pairs = []
    for cutoff, key in (("origin_cutoff", "origin_profile_mcm_d"), ("outcome_cutoff", "outcome_profile_mcm_d")):
        pairs.append(archived_capacity(captured["month"], captured[cutoff], dict(zip(days, captured[key], strict=True)),
                                       retrieved_at=captured["retrieved_at"], input_references=[file_reference(path)]))
    forecasts = {}
    for target in ("remaining_days_rate_revision_mcm_d", "new_unplanned_remaining_mcm_d"):
        prediction = maintenance_forecast.estimate(samples, captured["month"], captured["review_date"],
                                                 captured["remaining_days"], target=target)
        forecasts[target] = {k: prediction[k] for k in ("method", "sample_scope", "sample_count", "central_remaining_mcm_d")}
        forecasts[target]["training_origins"] = [s["origin_cutoff"] for s in prediction["samples"]]
        forecasts[target]["training_outcome_cutoffs"] = [s["outcome_cutoff"] for s in prediction["samples"]]
        if any(when >= captured["origin_cutoff"] for when in forecasts[target]["training_outcome_cutoffs"]):
            raise ValueError("A training outcome leaks into a development forecast")
    return pairs, {
        "origin": captured["origin_cutoff"], "outcome": captured["outcome_cutoff"],
        "delivery_from": dates[0], "delivery_to": dates[-1], "forecasts": forecasts,
        "development_sample_months": sorted(s["month"] for s in samples),
        "protected_year_excluded": 2026, "remaining_days": captured["remaining_days"],
        "archived_event_proof": history["archive_verification"],
        "archive_event_attribution": None,
    }


def build():
    early_path = INPUTS / "raw-snapshot.json"
    latest_path = INPUTS / "follow-up-20261123-sources.json"
    late_history_path = INPUTS / "follow-up-20261123-results.json"
    early_capture_path = INPUTS / "input-capture.json"
    early_receipt_path = INPUTS / "results.json"
    approval_path = INPUTS / "sleipner-2026-378-approved-waterfall.json"
    history_path = INPUTS / "history.json"
    early_snapshot, late_sources = read(early_path), read(latest_path)
    late_snapshot = late_sources["maintenance_snapshot"]
    old_capture, old_receipt = read(early_capture_path), read(early_receipt_path)
    late_history, approval = read(late_history_path), read(approval_path)
    history = read(history_path)
    if old_capture["history"] != history:
        raise ValueError("Development history differs from the retained 18 November input")
    if digest(latest_path) != approval["input_capture_sha256"]:
        raise ValueError("The 23 November notice/actuals capture differs from the approved file")
    old_registration, new_registration = old_capture["registration"], late_history["workbook_registration"]
    if new_registration["id"] != approval["registration_id"]:
        raise ValueError("The 23 November workbook must match the approved registration")
    old_book, old_proof = read_registered_book(old_registration["sources"]["production"])
    new_book, new_proof = read_registered_book(new_registration["sources"]["production"])
    if old_capture["workbook_sources"]["production"]["parsed_sha256"] != old_proof["parsed_sha256"]:
        raise ValueError("The parsed 18 November workbook differs from the preserved hash")
    early = operational_replay(early_snapshot, old_book, early_path, old_capture["actuals"], old_registration,
                               {"forecast_history": history, "exposure_history": old_capture["exposure_history"]},
                               [early_capture_path, early_receipt_path, ROOT / old_proof["workbook"], ROOT / old_proof["parsed"]])
    late = operational_replay(late_snapshot, new_book, latest_path, late_sources["actuals_refresh"]["snapshot"],
                              new_registration, {"forecast_history": late_history["history"]},
                              [late_history_path, approval_path, ROOT / new_proof["workbook"], ROOT / new_proof["parsed"]])
    old_bridge = old_receipt["waterfall"]
    verify_receipt(early, old_receipt["maintenance"]["accounting"]["daily_loss_mcm_d"], {
        "workbook_forecast_mcm_d": old_receipt["diagnostics"]["forecast_mcm_d"],
        "known_change_mcm_d": old_bridge["planned_maintenance_effect_mcm_d"],
        "future_change_mcm_d": old_bridge["extra_unplanned_risk_full_month_change_mcm_d"],
        "conditional_outlook_mcm_d": old_bridge["scenario_outlook"]["expected_month_end_mcm_d"],
    })
    approved_bridge = approval["waterfall"]
    verify_receipt(late, {r["date"]: r["known_mcm_d"] for r in approval["daily_profile"]}, {
        "workbook_forecast_mcm_d": approved_bridge["workbook_forecast_mcm_d"],
        "known_change_mcm_d": approved_bridge["known_mcm_d"],
        "future_change_mcm_d": approved_bridge["future_unknown_monthly_mcm_d"],
        "conditional_outlook_mcm_d": approved_bridge["conditional_outlook_mcm_d"],
    })
    if any(name in sys.modules for name in ("norway.dashboard", "norway.ui", "norway.production_page", "norway.maintenance_page")):
        raise ValueError("The standalone calculation loaded a dashboard module")

    archived, development = development_example(history, history_path)
    comparison = compare_vintages(early, late)
    # The later workbook and earlier notice capture form a controlled sensitivity.
    # It is not an available forecast vintage and carries no earlier as-of claim.
    sensitivity = run_model(early_snapshot, new_book, input_references={"case": "later workbook sensitivity"})
    attribution = []
    for asset in sorted(early["assets"].keys() & late["assets"].keys() | {PRODUCTION_SCOPE}):
        a, b, c = [monthly(run, "physical_supply_impact", asset)["known_production_loss"]
                   for run in (early, sensitivity, late)]
        attribution.append({
            "asset": asset, "workbook_change_on_earlier_capture_mcm_d": b - a if a is not None and b is not None else None,
            "remaining_capture_change_mcm_d": c - b if b is not None and c is not None else None,
            "full_vintage_change_mcm_d": c - a if a is not None and c is not None else None,
        })
    comparison["throughput_sensitivity"] = {
        "definition": "Replace only the earlier parsed workbook with the later workbook for the first term. "
                      "The second term includes notices, other changed source inputs and scope eligibility.",
        "rows": attribution,
    }
    comparison["future_allowance"] = {
        "definition": "Separate operational estimates with different observation cut-offs and horizons, "
                      "excluded from notice and known production loss comparisons.",
        "from": early["operational_review"], "to": late["operational_review"],
    }
    interval = next(r for r in approval["d7a_binding_intervals"] if r["date"] == "2026-11-22")
    example = {"asset": "Sleipner", "event_id": approval["notice"]["event_id"], "notice": approval["notice"],
               "interval": interval, "components": approval["d7a_reference_components"],
               "effect_hours": sum(r["hours"] for r in approval["d7a_binding_intervals"])}
    check_equal(monthly(late, "physical_supply_impact", "Sleipner")["known_production_loss"],
                approval["notice"]["attributed_monthly_loss_mcm_d"], "Sleipner approved loss")
    return {
        "schema_version": "norway-maintenance-foundation-replay-1", "runs": [early, late, *archived],
        "maintenance_revisions": [comparison, compare_vintages(*archived)], "development": development,
        "worked_example": example, "intent": "Operational reproduction and pre-2026 estimator reproduction only",
        "verification": {"approved_replays": 2, "reconciled_approved_daily_rates": 60, "dashboard_imported": False,
                         "development_2026_outcomes_used": False,
                         "notice_changes": dict(Counter(row["change"] for row in comparison["notice_changes"]))},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    folder = args.output.resolve()
    if folder.parent != (ROOT / "outputs/norway_review").resolve() or folder.exists():
        parser.error("Choose a new directory directly under outputs/norway_review")
    evidence = build()
    work = ROOT / "norway"
    code = [Path(__file__), work / "maintenance_model.py", work / "maintenance_workflow.py",
            work / "maintenance_forecast.py", work / "maintenance_waterfall.py", work / "maintenance_backend.py",
            work / "analysis/maintenance_model_report.py"]
    evidence["run_provenance"] = {
        "run_id": hashlib.sha256(json.dumps(evidence, sort_keys=True).encode("utf-8")).hexdigest(),
        "git_base_at_execution": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
        "code": [file_reference(path) for path in code],
    }
    from .maintenance_model_report import render
    folder.mkdir()
    save(folder / "model.json", evidence)
    render(folder, evidence)
    print(f"Saved {len(evidence['runs'])} vintages and two comparisons in {folder.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
