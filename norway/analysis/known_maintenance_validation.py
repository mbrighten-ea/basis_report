"""Replay the pre-2026 known-maintenance validation on retained inputs."""

import argparse
from collections import defaultdict
import json
import math
from pathlib import Path
from statistics import mean

import pandas as pd

from norway.analysis.known_maintenance_inputs import (
    ARCHIVE, FLOW_CATALOGUE, NATIONAL, ORIGINS, OUTCOME_CUTOFF, PRODUCTION, ROOT,
    read_capture, read_json,
)
from norway.analysis.maintenance_impact_reconciliation import FEEDS, calendar_days, frames, physical
from norway.analysis.maintenance_shadow import capacity_events
from norway.analysis.maintenance_states_research import SCOPES as INCUMBENT_SCOPES
from norway.analysis.maintenance_throughput import normal_throughput, throughput_loss
from norway.analysis.maintenance_throughput_inputs import file_hash
from norway.analysis.maintenance_throughput_research import aggregate_fields, load_monthly_rates
from norway.site_impacts import utc

SCOPES = {
    **{node: {node: tuple(INCUMBENT_SCOPES[node]["fields"])} for node in ("Visund", "Troll", "Oseberg")},
    "Nyhamna feeds": {node: (node.upper(),) for node in FEEDS},
}
METHODS = ("no_loss", "capped_capacity", "physical")
MONTHS = tuple(f"{year}-{month:02}" for year in (2024, 2025) for month in range(1, 13))
EPSILON = 1e-9


def read_notices(archives, captures):
    """Group revisions before selecting delivery periods, even if dates moved."""
    histories = defaultdict(dict)
    references = {}
    nodes = set().union(*SCOPES.values(), {"Nyhamna", "Kollsnes"})
    for label, capture in (*archives, *captures.items()):
        for record in capture["records"]:
            metadata = record["fields"]["source_obj"]
            asset = metadata["affected_asset_or_unit"]
            if asset not in nodes:
                continue
            key = (asset, metadata["event_id"])
            sid = record["sid"]
            if sid in histories[key]:
                previous = histories[key][sid]
                overlap = previous["points"].keys() & record["points"].keys()
                if previous["fields"] != record["fields"] or any(
                    previous["points"][time] != record["points"][time] for time in overlap
                ):
                    raise ValueError(f"Inconsistent retained copies of {sid}")
                histories[key][sid] = {**record, "points": {**previous["points"], **record["points"]}}
            else:
                histories[key][sid] = record
            references.setdefault(sid, []).append(label)
    if any(not any(asset == node for asset, _ in histories) for node in nodes):
        raise ValueError("A required asset has no historical schedule capture")
    indexed = []
    for history in histories.values():
        records = list(history.values())
        timestamps = [utc(stamp) for record in records for stamp in record["points"]]
        # A wholly missing event is unknown. Preserve an empty latest revision
        # through the known timing of its earlier revisions when present.
        indexed.append((min(timestamps, default=None), max(timestamps, default=None), records))
    return indexed, references


def month_notices(histories, month):
    start = pd.Timestamp(month + "-01", tz="Europe/Oslo").tz_convert("UTC")
    end = start.tz_convert("Europe/Oslo") + pd.DateOffset(months=1)
    first_possible = start - pd.Timedelta("1h")
    relevant = [
        record for first, last, records in histories
        if first is None or (first < end and last > first_possible)
        for record in records
    ]
    events, ledger, unknown, warnings = capacity_events({
        "month": month, "as_of": utc(OUTCOME_CUTOFF).isoformat(),
        "events": {"records": relevant, "retrieved_at": None},
    })
    # Keep a separate monthly count of cancellations the engine suppressed.
    cancelled = {}
    for record in relevant:
        meta = record["fields"]["source_obj"]
        if utc(meta["publication_date_time"]) > utc(OUTCOME_CUTOFF):
            continue
        identity = (meta["affected_asset_or_unit"], meta["event_id"])
        revision = int(meta["revision"])
        if identity not in cancelled or revision > cancelled[identity][0]:
            cancelled[identity] = revision, meta["event_status"], meta["publication_date_time"]
    return events, ledger, unknown, warnings, [
        {"asset": asset, "event_id": event_id, "revision": revision, "published_at": published}
        for (asset, event_id), (revision, status, published) in sorted(cancelled.items())
        if status == "Dismissed"
    ]


def score_intervals(month, events, references, *, network):
    """Apply common production scopes and a common, feasible no-loss reference."""
    relevant = set(references) | ({"Nyhamna"} if network else set())
    events = [event for event in events if event["asset"] in relevant]
    ceilings = {}
    for event in events:
        value = event.get("absolute_reference_ceiling")
        if value is not None:
            asset = event["asset"]
            ceilings[asset] = max(ceilings.get(asset, 0.), value)
    bounded = {asset: min(q, ceilings.get(asset, q)) for asset, q in references.items()}
    expected = sum(bounded.values())
    if network and expected > ceilings.get("Nyhamna", math.inf) + EPSILON:
        raise ValueError("Reviewed Nyhamna branch rejects unrestricted feed above the plant ceiling")
    intervals, _ = frames(events, month, ceilings)
    network_effect = physical(intervals, ceilings, bounded, month=month) if network else None
    values = defaultdict(lambda: defaultdict(float))
    ids = defaultdict(set)
    example_plant = example_spare = None
    plant_example_rank = (False, 0.)
    for index, interval in enumerate(intervals):
        date, weight = interval["day"], interval["weight"]
        raw = {asset: ceiling - interval["available"][asset] for asset, ceiling in ceilings.items()}
        simple_upstream = sum(min(bounded[asset], raw.get(asset, 0.)) for asset in bounded)
        if network:
            plant_simple = min(expected, raw.get("Nyhamna", 0.))
            diagnostics = network_effect["diagnostics"][index]
            upstream = expected - diagnostics["feed_after_fields"]
            plant_extra = diagnostics["plant_extra_loss"]
            plant_standalone = max(0., expected - interval["available"].get("Nyhamna", math.inf))
        else:
            plant_simple, plant_extra, plant_standalone = 0., 0., 0.
            upstream = sum(throughput_loss(references[asset], ceilings[asset], interval["available"][asset])[2]
                           for asset in bounded if asset in ceilings)
        modeled = upstream + plant_extra
        comparator = max(simple_upstream, plant_simple)
        restricted = any(value > EPSILON for value in raw.values())
        contributions = {
            "upstream_loss": upstream,
            "incremental_plant_loss": plant_extra,
            "standalone_plant_loss": plant_standalone,
            "capped_capacity_loss": comparator,
            "physical_loss": modeled,
            "restricted_day_equivalents": float(restricted),
            "binding_day_equivalents": float(modeled > EPSILON),
            "nonbinding_day_equivalents": float(restricted and modeled <= EPSILON),
            "upstream_plant_overlap_day_equivalents": float(upstream > EPSILON and plant_standalone > EPSILON),
        }
        for key, value in contributions.items():
            values[date][key] += value * weight
        for asset, value in raw.items():
            values[date][f"unavailable:{asset}"] += value * weight
        notice_ids = {identifier for identifiers in interval["binding"].values() for identifier in identifiers}
        ids[date].update(notice_ids)
        rank = (upstream > EPSILON, plant_extra)
        if plant_extra > EPSILON and rank > plant_example_rank:
            # A simultaneous field and plant constraint demonstrates overlap.
            example_plant = {"date": date, "expected": expected, "upstream_loss": upstream,
                             "surviving_feed": expected - upstream,
                             "plant_available": interval["available"]["Nyhamna"],
                             "standalone_plant_loss": plant_standalone,
                             "incremental_plant_loss": plant_extra, "notice_ids": sorted(notice_ids)}
            plant_example_rank = rank
        if restricted and modeled <= EPSILON and example_spare is None:
            example_spare = {"date": date, "expected": expected, "unavailable": raw,
                             "available": interval["available"], "notice_ids": sorted(notice_ids)}

    days = calendar_days(month)
    totals = {key: sum(values[day][key] for day in days) for key in values[days[0]]}
    return {
        "reference_mcm_d": expected,
        "technical_ceiling_mcm_d": ceilings,
        "bounded_nodes": [asset for asset in bounded if references[asset] - bounded[asset] > EPSILON],
        "estimates_mcm_d": {"no_loss": expected, "capped_capacity": expected - totals["capped_capacity_loss"]/len(days),
                            "physical": expected - totals["physical_loss"]/len(days)},
        "loss_mcm_d": {key: totals[key]/len(days) for key in (
            "capped_capacity_loss", "physical_loss", "upstream_loss", "incremental_plant_loss", "standalone_plant_loss")},
        "unavailable_capacity_mcm_d": {asset: totals[f"unavailable:{asset}"]/len(days) if asset in ceilings else 0.
                                       for asset in sorted(relevant)},
        "exposure": {key: value for key, value in totals.items() if key.endswith("day_equivalents")},
        "worked_plant": example_plant,
        "worked_nonbinding": example_spare,
        "daily_model": [{"date": day, "notice_ids": sorted(ids[day]), **values[day]} for day in days],
    }


def row_metrics(rows):
    if not rows:
        return None
    result = {}
    for method in METHODS:
        errors = [row["errors_mcm_d"][method] for row in rows]
        volumes = [row["errors_mcm"][method] for row in rows]
        result[method] = {"mae_mcm_d": mean(map(abs, errors)), "bias_mcm_d": mean(errors),
                          "mean_abs_monthly_error_mcm": mean(map(abs, volumes)), "net_volume_error_mcm": sum(volumes)}
    return {"months": len(rows), "methods": result}


def cohort_metrics(rows):
    groups = {
        "primary": lambda row: not row["scope_flags"],
        "without_december_2025": lambda row: not row["scope_flags"] and row["month"] != "2025-12",
        "strict_no_reference_ceiling_cap": lambda row: not row["scope_flags"] and not row["bounded_nodes"],
        "low_maintenance": lambda row: not row["scope_flags"] and row["stratum"] == "low",
        "nonbinding": lambda row: not row["scope_flags"] and row["stratum"] == "nonbinding",
        "material": lambda row: not row["scope_flags"] and row["stratum"] == "material",
        "possible_recovery": lambda row: not row["scope_flags"] and row["possible_recovery"],
        "kollsnes_confounded": lambda row: "Kollsnes activity" in row["scope_flags"],
    }
    return {group: {scope: row_metrics([r for r in rows if r["scope"] == scope and r["estimates_mcm_d"] is not None
                                       and include(r)])
                    for scope in SCOPES}
            for group, include in groups.items()}


def evaluate(folder):
    folder = folder.resolve()
    source_path = folder / "source-capture.json.gz"
    dismissals_path = folder / "dismissals.json.gz"
    captures = read_capture(source_path)
    dismissals = read_capture(dismissals_path)
    for key, capture in {**captures, **dismissals}.items():
        if key.split("/")[0] in {"Dvalin", "Aasta Hansteen", "Kollsnes"} and capture["status"] != "returned":
            raise ValueError(f"Required source capture unavailable: {key}")
        if key in dismissals and capture["status"] not in {"returned", "empty"}:
            raise ValueError(f"Dismissal query failed: {key}")
    archives = [(str(path.relative_to(ROOT).as_posix()), read_json(path)) for path in ARCHIVE]
    if any(capture.get("cutoff") != OUTCOME_CUTOFF for _, capture in archives):
        raise ValueError("Retained notice archives have inconsistent storage cut-offs")
    supplemental = {key: item for key, item in captures.items() if key.split("/")[0] in {"Dvalin", "Aasta Hansteen", "Kollsnes"}}
    histories, notice_sources = read_notices(archives, {**supplemental, **dismissals})
    official = read_json(PRODUCTION)
    observations, production_sources, invalid = load_monthly_rates(official["records"])
    production_sources = [source for source in production_sources
                          if any(source["field"] in fields for scope in SCOPES.values() for fields in scope.values())]
    target_rates = {scope: aggregate_fields(observations, [field for fields in nodes.values() for field in fields])
                    for scope, nodes in SCOPES.items()}
    national_records = captures["national marketed gas"]["records"]
    if len(national_records) != 1 or national_records[0]["sid"] != NATIONAL:
        raise ValueError("Unexpected national coverage denominator")
    national_record = national_records[0]
    national_fields = national_record["fields"]
    if any(national_fields.get(key) != value for key, value in {
        "unit": "bcm", "frequency": "monthly", "energy_product": "natural_gas", "economic_property": "production",
    }.items()):
        raise ValueError("Incompatible national coverage denominator")
    national = {stamp[:7]: value * 1000. for stamp, value in national_record["points"].items()
                if stamp[:7] in MONTHS and math.isfinite(value) and value > 0}
    rows, notice_ledgers, previous = [], {}, {}
    for month in MONTHS:
        days = len(calendar_days(month))
        events, ledger, unknown, warnings, cancelled = month_notices(histories, month)
        notice_ledgers[month] = {
            "warnings": warnings, "cancellations": cancelled,
            "events": [{key: event[key] for key in ("event_id", "asset", "revision", "published_at", "source_ids",
                       "start_utc", "end_exclusive_utc", "raw_ranges", "capacity_status", "reference_event_id",
                       "physical_reason") if key in event} | {
                           "classification": event["source_metadata"].get("type_of_unavailability"),
                           "reason": event["source_metadata"].get("reason_for_the_unavailability")}
                       for event in ledger],
        }
        kollsnes = "Kollsnes" in unknown or any(event["asset"] == "Kollsnes" and
                   event.get("absolute_reference_ceiling") is not None for event in events)
        for scope, nodes in SCOPES.items():
            network = scope == "Nyhamna feeds"
            current = target_rates[scope].get(month)
            row = {"month": month, "scope": scope, "days": days, "observed_mcm_d": current,
                   "observed_mcm": None if current is None else current * days,
                   "observed_fields_mcm_d": {field: observations.get(field, {}).get(month)
                                            for fields in nodes.values() for field in fields},
                   "capacity_storage_cutoff_utc": OUTCOME_CUTOFF, "forecast_origin": None,
                   "scope_flags": ["Kollsnes activity"] if kollsnes and scope in ("Troll", "Visund") else [],
                   "estimates_mcm_d": None, "exclusions": [], "reference_details": {}}
            relevant = set(nodes) | ({"Nyhamna"} if network else set())
            row["unresolved_notice_ids"] = {asset: unknown[asset] for asset in sorted(relevant & unknown.keys())}
            if row["unresolved_notice_ids"]:
                row["exclusions"].append("Unresolved capacity state in modeled scope")
            if current is None:
                row["exclusions"].append("Missing comparable monthly observation")
            for node, fields in nodes.items():
                try:
                    row["reference_details"][node] = normal_throughput(aggregate_fields(observations, fields), month,
                                                                       "p90", window_months=12)
                except ValueError as err:
                    row["exclusions"].append(f"{node}: {err}")
            if not row["exclusions"]:
                try:
                    row.update(score_intervals(month, events, {
                        node: reference["normal_throughput_mcm_d"] for node, reference in row["reference_details"].items()
                    }, network=network))
                except ValueError as err:
                    row["exclusions"].append(str(err))
            if row["estimates_mcm_d"] is not None:
                errors = {method: row["estimates_mcm_d"][method] - current for method in METHODS}
                row.update(errors_mcm_d=errors, errors_mcm={method: error * days for method, error in errors.items()})
                if row["exposure"]["restricted_day_equivalents"] <= EPSILON:
                    stratum = "low"
                elif row["loss_mcm_d"]["physical_loss"] <= EPSILON:
                    stratum = "nonbinding"
                elif row["loss_mcm_d"]["capped_capacity_loss"] >= .05 * row["reference_mcm_d"]:
                    stratum = "material"
                elif row["loss_mcm_d"]["capped_capacity_loss"] <= .01 * row["reference_mcm_d"]:
                    stratum = "low"
                else:
                    stratum = "other binding"
                before = previous.get(scope, {})
                row["stratum"] = stratum
                row["possible_recovery"] = (stratum == "low" and before.get("stratum") == "material"
                                            and not before["scope_flags"])
            previous[scope] = row
            rows.append(row)

    coverage = []
    for month in MONTHS:
        month_rows = [r for r in rows if r["month"] == month]
        observed = [r for r in month_rows if r["observed_mcm"] is not None]
        primary = [r for r in observed if r["estimates_mcm_d"] is not None and not r["scope_flags"]]
        coverage.append({"month": month, "national_mcm": national.get(month),
                         "observed_scopes_mcm": sum(r["observed_mcm"] for r in observed) if observed else None,
                         "primary_scopes_mcm": sum(r["observed_mcm"] for r in primary),
                         "primary_scopes": [r["scope"] for r in primary]})
    flow_catalogue = read_json(FLOW_CATALOGUE)
    sources = {key: {k: v for k, v in capture.items() if k != "records"} | {
        "series_count": len(capture["records"]),
        "observation_count": sum(len(r.get("points", {})) for r in capture["records"]),
    } for key, capture in (*archives, *captures.items(), *dismissals.items(),
                           (FLOW_CATALOGUE.relative_to(ROOT).as_posix(), flow_catalogue))}
    return {
        "version": 1, "evaluation": "retrospective", "train_or_score_2026": False,
        "scope_fields": SCOPES, "rows": rows, "metrics": cohort_metrics(rows), "coverage": coverage,
        "notices": notice_ledgers, "notice_sources_by_sid": notice_sources,
        "origin_probes_utc": ORIGINS, "operational_forecast_assessment": "Unavailable: no matched origin-known throughput or workbook inputs",
        "inputs": {path.relative_to(ROOT).as_posix(): {"sha256": file_hash(path)} for path in (
            *ARCHIVE, PRODUCTION, FLOW_CATALOGUE, source_path, dismissals_path)},
        "code_sha256": {path: file_hash(ROOT / path) for path in (
            "norway/analysis/known_maintenance_validation.py", "norway/analysis/known_maintenance_inputs.py",
            "norway/analysis/maintenance_shadow.py", "norway/analysis/maintenance_impact_reconciliation.py",
            "norway/analysis/maintenance_throughput.py", "norway/analysis/maintenance_throughput_research.py",
            "norway/site_impacts.py", "norway/maintenance_workflow.py")},
        "queries": sources, "production_sources": production_sources, "production_retrieved_at": official["retrieved_at"],
        "excluded_production_observations": invalid, "national_sid": NATIONAL,
        "national_observation_count": len(national),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, required=True, help="Folder with retained capture files")
    folder = parser.parse_args().folder
    evidence = evaluate(folder)
    (folder / "validation.json").write_text(json.dumps(evidence, ensure_ascii=False, indent=2, allow_nan=False),
                                           encoding="utf-8")


if __name__ == "__main__":
    main()
