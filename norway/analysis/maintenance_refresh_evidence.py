"""Bounded v6 refresh diagnosis and reconciliation; no new physical calculation."""
from __future__ import annotations

from datetime import datetime, timezone
from html import escape
import pandas as pd

from norway.analysis.maintenance_shadow_inputs import (
    ROOT, read_json, save_json, file_hash, production_source_rows, production_refresh_summary,
    observation_comparison, error_evidence,
)
from norway.analysis.maintenance_throughput_inputs import fetch_records
from norway.analysis.maintenance_throughput_report import markdown_table, html_table, number


ORIGINAL_RUNS = tuple(ROOT / "outputs/norway_review" / name for name in (
    "maintenance-shadow_20261117-v6-fresh", "maintenance-shadow_20261117-v6-current", "maintenance-shadow_20261117-v6-replay"))


def investigate_date_format():
    """Actual provider A/B: same discovered series/query, only dt format differs."""
    from norway import sources
    original = read_json(ORIGINAL_RUNS[0] / "raw-snapshot.json")
    query = original["production"][0]["requested_query"]
    connection = sources.connection()
    probes = []
    for end in ("2026-10-31T23:59:59+00:00", "2026-10-31T23:59:59"):
        probe = {"query": query, "date_from": "2024-11-01", "date_to": end,
                 "attempt_started_at": datetime.now(timezone.utc).isoformat()}
        try:
            response = fetch_records(connection, query, start=probe["date_from"], end=end, series_limit=2)
            probe.update({"outcome": "success", "provider_response": response})
        except Exception as error:
            probe.update({"outcome": "failure", "provider_error": error_evidence(error)})
        probe["attempt_completed_at"] = datetime.now(timezone.utc).isoformat()
        probes.append(probe)
    originals = []
    for folder in ORIGINAL_RUNS:
        snapshot = read_json(folder / "raw-snapshot.json")
        originals.append({"run": folder.name, "as_of": snapshot["as_of"],
                          "raw_snapshot_sha256": file_hash(folder / "raw-snapshot.json"),
                          "outcomes": production_refresh_summary(production_source_rows(snapshot)),
                          "legacy_attempts": [{"sid": row["records"][0]["sid"], "attempted_at": row.get("attempted_at"),
                                               "retrieved_at": row["retrieved_at"], "fallback": row["fallback"],
                                               "error_type": row.get("refresh_error_type"), "requested_query": row.get("requested_query")}
                                              for row in snapshot["production"]]})
    return {"original_runs": originals, "actual_provider_probes": probes,
            "control": "Same connection, exact source ID, storage-as-of, df, limits and adapter; only dt offset suffix differs",
            "cause": "Offset-bearing dt rejected by existing SDK/provider date parser; UTC offset-free dt accepted" if
                     probes[0]["outcome"] == "failure" and probes[1]["outcome"] == "success" else "Date-format hypothesis not confirmed by this live probe",
            "limitation": "Original failed capture retained exception types, not provider bodies. These are new actual provider responses, not reconstructed original responses."}


def reconcile(folder):
    """Compare captured inputs and existing outputs; never recalculate old runs."""
    result = read_json(folder / "results.json")
    snapshot = read_json(folder / "raw-snapshot.json")
    new_sources = {source["records"][0]["sid"]: source for source in snapshot["production"]}
    comparisons = []
    for original in ORIGINAL_RUNS:
        before = read_json(original / "results.json")
        old_snapshot = read_json(original / "raw-snapshot.json")
        previous_nodes = {row["asset"]: row for row in before["nodes"]}
        node_rows = []
        for node in result["nodes"]:
            old = previous_nodes[node["asset"]]
            changes = {}
            for key in ("physical_loss_mcm_d", "fixed80_loss_mcm_d", "normal_throughput_mcm_d", "delta_known_mcm_d"):
                changes[key] = {"before": old[key], "after": node[key], "difference": node[key] - old[key] if node[key] is not None and old[key] is not None else None,
                                "availability_changed": (node[key] is None) != (old[key] is None)}
            node_rows.append({"asset": node["asset"], "changes": changes})
        production = [{"sid": source["records"][0]["sid"],
                       **observation_comparison(new_sources[source["records"][0]["sid"]]["records"], source["records"])} for source in old_snapshot["production"]]
        old_notice = {(row["event_id"], row["asset"]): row for row in before["notice_ledger"]}
        new_notice = {(row["event_id"], row["asset"]): row for row in result["notice_ledger"]}
        changed_notices = [key for key in old_notice.keys() & new_notice.keys()
                           if any(old_notice[key][name] != new_notice[key][name] for name in ("revision", "published_at", "raw_ranges", "start_utc", "end_exclusive_utc"))]
        comparisons.append({"baseline": original.name, "baseline_as_of": before["as_of"],
                            "baseline_results_sha256": file_hash(original / "results.json"), "node_comparisons": node_rows,
                            "production_observation_comparisons": production,
                            "notices_added": [list(key) for key in sorted(new_notice.keys() - old_notice.keys())],
                            "notices_absent": [list(key) for key in sorted(old_notice.keys() - new_notice.keys())],
                            "notice_schedule_or_revision_changes": [list(key) for key in sorted(changed_notices)],
                            "notice_change_details": [{"event_id": key[0], "asset": key[1], "before": old_notice.get(key), "after": new_notice.get(key)}
                                                      for key in sorted(set(changed_notices) | (new_notice.keys() - old_notice.keys()) | (old_notice.keys() - new_notice.keys()))]})
    return {"new_as_of": result["as_of"], "forecast_month": result["month"], "comparisons": comparisons,
            "accounting_note": "Signed schedule changes can differ with completed calendar days even when monthly physical losses and source observations are identical. No forecast or national total is revised."}


def write_evidence(folder, investigation):
    """Both report additions use the same saved source/numerical comparison."""
    comparison = reconcile(folder)
    result = read_json(folder / "results.json")
    save_json(folder / "refresh-investigation.json", investigation)
    save_json(folder / "refresh-reconciliation.json", comparison)
    original_rows = [[row["run"], row["as_of"], row["outcomes"]["successful_retrievals"], row["outcomes"]["failed_with_fallback"], row["outcomes"]["not_attempted"]]
                     for row in investigation["original_runs"]]
    change_rows = []
    for baseline in comparison["comparisons"]:
        changed_monthly = [row["asset"] for row in baseline["node_comparisons"] if row["changes"]["physical_loss_mcm_d"]["availability_changed"] or abs(row["changes"]["physical_loss_mcm_d"]["difference"] or 0) > 1e-9]
        changed_period = [row["asset"] for row in baseline["node_comparisons"] if abs(row["changes"]["delta_known_mcm_d"]["difference"] or 0) > 1e-9]
        change_rows.append([baseline["baseline"], ", ".join(changed_monthly) or "None", ", ".join(changed_period) or "None",
                            sum(row["changed_common_points"] for row in baseline["production_observation_comparisons"]),
                            len(baseline["notice_schedule_or_revision_changes"]), len(baseline["notices_added"]), len(baseline["notices_absent"])])
    probe_rows = [[row["date_to"], row["outcome"], row.get("provider_error", {}).get("date_parser_excerpt"),
                   len(row.get("provider_response", {}).get("records", []))] for row in investigation["actual_provider_probes"]]
    current_baseline = next(row for row in comparison["comparisons"] if row["baseline"].endswith("v6-current"))
    fixed_rows = [[row["asset"], number(row["changes"]["fixed80_loss_mcm_d"]["before"]), number(row["changes"]["fixed80_loss_mcm_d"]["after"]),
                   number(row["changes"]["fixed80_loss_mcm_d"]["difference"])] for row in current_baseline["node_comparisons"]
                  if abs(row["changes"]["fixed80_loss_mcm_d"]["difference"] or 0) > 1e-9]
    tables = [( ["Original run", "Analysis as-of", "Recorded successful", "Failed with fallback", "Not attempted"], original_rows),
              (["Actual provider dt argument", "Outcome", "Date-parser response excerpt", "Returned series"], probe_rows),
              (["Node", "Previous fixed80 mcm/d", "New fixed80 mcm/d", "Difference mcm/d"], fixed_rows),
              (["Baseline", "Monthly physical losses changed", "Signed period effects changed", "Changed common production points", "Notice changes", "Notices added", "Notices absent"], change_rows)]
    text = ("The initial v6-fresh capture used fallback for all 21 production sources. The later v6-current capture recorded 21 successful retrievals. "
            "The earlier completion summary referred to v6-current; it does not establish successful retrieval for v6-fresh. "
            "The code already contained the offset-free dt correction at the start of this task. This correction retains it and adds explicit per-source attempts, response hashes, "
            "unchanged-observation comparisons and a command summary derived from the recorded outcomes. No provider, credential, dependency or physical method changes.")
    explanation = investigation["cause"] + ". " + investigation["limitation"] + " " + comparison["accounting_note"]
    # Explain the two actual changed notices in this bounded captured comparison.
    # The fixed80 gap uses the existing merged-node ceiling, not a new formula.
    for change in current_baseline["notice_change_details"]:
        before, after = change["before"], change["after"]
        if change["event_id"] == "2026-93" and before and after:
            shorter_days = (pd.Timestamp(before["end_exclusive_utc"]) - pd.Timestamp(after["end_exclusive_utc"])).total_seconds() / 86400
            explanation += (f" Nyhamna 2026-93 changes revision {before['revision']} to {after['revision']}, ending {shorter_days:g} days earlier "
                            f"({before['end_exclusive_utc']} to {after['end_exclusive_utc']}); available capacity remains {after['raw_ranges']['Available Capacity'][0]:g} mcm/d. "
                            "Its fixed80 comparator falls, while the plant restriction remains non-binding under the retained feed assumption.")
        if change["event_id"] == "2026-374" and after:
            node = next(row for row in result["nodes"] if row["asset"] == "Troll")
            available = after["raw_ranges"]["Available Capacity"][0]
            hours = (pd.Timestamp(after["end_exclusive_utc"]) - pd.Timestamp(after["start_utc"])).total_seconds() / 3600
            explanation += (f" New Troll 2026-374 lasts {hours:g} hours, with notified C={after['raw_ranges']['Technical Capacity'][0]:g}, A={available:g} "
                            f"and U={after['raw_ranges']['Unavailable Capacity'][0]:g} mcm/d. A exceeds Q={number(node['normal_throughput_mcm_d'])}, so its physical loss is zero. "
                            f"The unchanged comparator convention uses the common node ceiling {node['technical_capacity_mcm_d']:g}, hence a gap of "
                            f"{node['technical_capacity_mcm_d'] - available:g} mcm/d during this notice; the resulting fixed80 increase differs from using raw U alone.")
    markdown = "\n## Production refresh investigation and original-v6 reconciliation\n\n" + text + "\n\n" + explanation + "\n\n"
    for headers, rows in tables:
        markdown += markdown_table(headers, rows) + "\n\n"
    markdown += "Actual request/response evidence: `refresh-investigation.json`. Full per-node and source-point differences: `refresh-reconciliation.json`.\n"
    with (folder / "review.md").open("a", encoding="utf-8") as stream:
        stream.write(markdown)
    html = '<details><summary>Production refresh diagnosis and original-v6 reconciliation</summary><p>' + escape(text) + '</p><p>' + escape(explanation) + '</p>'
    for headers, rows in tables:
        html += html_table(headers, rows)
    html += '<p><a href="refresh-investigation.json">Actual provider-response evidence</a> · <a href="refresh-reconciliation.json">Full numerical reconciliation</a></p></details>'
    path = folder / "report.html"
    path.write_text(path.read_text(encoding="utf-8").replace("</main>", html + "</main>"), encoding="utf-8")
    return comparison
