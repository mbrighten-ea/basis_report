"""Source outcomes: unchanged observations, fallback dates and exit attribution."""
from copy import deepcopy
import hashlib
import json

import pytest

from norway.analysis.maintenance_shadow_inputs import (
    ROOT, read_json, refresh_snapshot, production_source_rows, production_refresh_summary,
    error_evidence, validate_snapshot,
)
from norway.analysis.maintenance_shadow import calculate_snapshot


@pytest.fixture(scope="module")
def prior():
    return read_json(ROOT / "outputs/norway_review/maintenance-shadow_20261117-v6-current/raw-snapshot.json")


def test_preserved_v6_runs_have_distinct_outcomes(prior):
    failed = read_json(ROOT / "outputs/norway_review/maintenance-shadow_20261117-v6-fresh/raw-snapshot.json")
    assert production_refresh_summary(production_source_rows(failed))["failed_with_fallback"] == 21
    assert production_refresh_summary(production_source_rows(prior))["successful_retrievals"] == 21
    assert {row["latest_observation_month"] for row in production_source_rows(failed)} == {"2026-08"}
    assert {row["latest_observation_month"] for row in production_source_rows(prior)} == {"2026-08"}


@pytest.mark.parametrize("mode", ["unchanged", "advanced", "failure", "empty", "wrong_identity"])
def test_request_outcome_is_independent_of_observation_advancement(prior, mode):
    before = deepcopy(prior)
    def fetch(connection, query, **kwargs):
        if "past_events" in query:
            records = deepcopy(before["events"]["records"])
        else:
            assert kwargs["end"] == "2026-10-31T23:59:59"
            if mode == "failure":
                raise RuntimeError("Provider request rejected")
            records = deepcopy(next(source["records"] for source in before["production"] if source["records"][0]["sid"] in query))
            if mode == "empty":
                records = []
            if mode == "advanced":
                records[0]["points"]["2026-09-01 00:00:00"] = 0.1
            if mode == "wrong_identity":
                records[0]["sid"] = next(source["records"][0]["sid"] for source in before["production"] if source["records"][0]["sid"] != records[0]["sid"])
        return {"query": query, "records": records, "retrieved_at": "2026-11-17T17:00:00+00:00"}
    result = refresh_snapshot("2026-11-17T16:59:00Z", "2026-11", fallback=before, connection=object(), fetch=fetch)
    rows = production_source_rows(result)
    summary = production_refresh_summary(rows)
    if mode in ("unchanged", "advanced"):
        assert summary["successful_retrievals"] == 21 and summary["failed_with_fallback"] == 0
        assert all(row["retrieval_outcome"] == "success" and not row["fallback"] for row in rows)
        assert summary["successful_unchanged_latest_month"] == (21 if mode == "unchanged" else 0)
        assert {tuple(row["missing_completed_months"]) for row in rows} == ({("2026-09", "2026-10")} if mode == "unchanged" else {("2026-10",)})
        for source in result["production"]:
            digest = hashlib.sha256(json.dumps(source["records"], sort_keys=True, ensure_ascii=False, allow_nan=False).encode()).hexdigest()
            assert digest == source["source_attempt"]["response"]["records_sha256"]
            assert source["source_attempt"]["request"]["source_storage_asof"] == "2026-11-17T16:59:00+00:00"
    else:
        assert summary["successful_retrievals"] == 0 and summary["failed_with_fallback"] == 21
        for source, old in zip(result["production"], before["production"]):
            assert source["retrieved_at"] == old["retrieved_at"]
            assert source["source_asof_query"] == old["source_asof_query"]
            assert source["source_attempt"]["outcome"] == "failed_with_fallback"
            assert source["observation_comparison"] is None


def test_source_error_evidence_does_not_export_request_secrets():
    detail = error_evidence(RuntimeError("https://provider/?api_key=SECRET invalid literal for int() with base 10: '59+00'"))
    assert detail["date_parser_excerpt"] == "invalid literal for int() with base 10: '59+00'"
    assert "SECRET" not in str(detail) and "https" not in str(detail)


def test_pinned_evidence_is_not_counted_as_a_successful_request(prior):
    captured = deepcopy(prior)
    captured["mode"] = "pinned_v5_replay"
    summary = production_refresh_summary(production_source_rows(captured))
    assert summary["not_attempted"] == 21 and summary["successful_retrievals"] == 0


def test_exit_notice_is_separate_and_physical_results_do_not_change(prior):
    original = read_json(ROOT / "outputs/norway_review/maintenance-shadow_20261117-v6-current/results.json")
    result = calculate_snapshot(prior)
    notice = next(row for row in result["notice_ledger"] if row["event_id"] == "2026-136")
    assert notice["asset"] == "Dornum" and notice["capacity_scope"] == "Route/exit capacity"
    assert notice["standalone_physical_loss_mcm_d"] is None
    assert "separate" in notice["physical_reason"]
    assert result["coverage"]["separate_route_exit_notice_ids"] == ["2026-136"]
    assert not result["coverage"]["unmapped_notice_ids"]
    for key in ("nodes", "daily_effects", "network", "operating_references"):
        assert result[key] == original[key]


def test_conflicting_attempt_and_fallback_metadata_rejected(prior):
    current = deepcopy(prior)
    current["production"][0]["source_attempt"] = {"outcome": "failed_with_fallback", "fallback_retrieved_at": "2026-11-17T14:00:00Z"}
    with pytest.raises(ValueError, match="conflicts"):
        validate_snapshot(current)


def test_actual_provider_evidence_and_source_counts_are_not_simulated():
    folder = ROOT / "outputs/norway_review/maintenance-shadow_20261117-v6-refresh-fresh"
    evidence = read_json(folder / "refresh-investigation.json")
    rejected, accepted = evidence["actual_provider_probes"]
    assert rejected["outcome"] == "failure" and rejected["provider_error"]["error_type"] == "ShoojuApiError"
    assert rejected["provider_error"]["date_parser_excerpt"]
    assert accepted["outcome"] == "success" and accepted["provider_response"]["records"]
    assert rejected["query"] == accepted["query"]
    assert rejected["date_to"] == accepted["date_to"] + "+00:00"
    snapshot = read_json(folder / "raw-snapshot.json")
    rows = production_source_rows(snapshot)
    summary = production_refresh_summary(rows)
    assert summary["successful_retrievals"] == summary["successful_identical_returned_points"] == 21
    assert summary["failed_with_fallback"] == summary["not_attempted"] == 0
    assert all(row["retrieval_outcome"] == "success" and row["source_attempt"]["response"]["records"] == 1 for row in rows)


def test_fresh_reconciliation_keeps_physical_losses_and_explains_capacity_changes():
    folder = ROOT / "outputs/norway_review/maintenance-shadow_20261117-v6-refresh-fresh"
    result = read_json(folder / "results.json")
    original = read_json(ROOT / "outputs/norway_review/maintenance-shadow_20261117-v6-current/results.json")
    old_nodes = {row["asset"]: row for row in original["nodes"]}
    for node in result["nodes"]:
        assert node["physical_loss_mcm_d"] == old_nodes[node["asset"]]["physical_loss_mcm_d"]
    nodes = {row["asset"]: row for row in result["nodes"]}
    assert nodes["Nyhamna"]["fixed80_loss_mcm_d"] - old_nodes["Nyhamna"]["fixed80_loss_mcm_d"] == pytest.approx(-1.584)
    # Existing common-ceiling comparator: 137.3 minus A=131 over 14 hours.
    assert nodes["Troll"]["fixed80_loss_mcm_d"] - old_nodes["Troll"]["fixed80_loss_mcm_d"] == pytest.approx(.8 * 6.3 * 14 / 24 / 30)
    assert result["coverage"]["covered_positive_notices"] == 17


def batch_fetch(prior, batch_mode, calls):
    """Fake provider: one exact-list request, then optional single-SID requests."""
    def fetch(connection, query, **kwargs):
        calls.append(query)
        if "past_events" in query:
            return {"query": query, "records": deepcopy(prior["events"]["records"]), "retrieved_at": "2026-11-17T17:00:00+00:00"}
        if query.startswith("sid=("):
            if batch_mode == "error":
                raise RuntimeError("Batch rejected")
            records = [deepcopy(source["records"][0]) for source in prior["production"]]
            if batch_mode == "partial":
                records = records[1:]
            if batch_mode == "duplicate":
                records.append(deepcopy(records[0]))
            if batch_mode == "substituted":
                records[0]["sid"] = records[1]["sid"]
            if batch_mode == "empty_points":
                records[0]["points"] = {}
            return {"query": query, "records": records, "retrieved_at": "2026-11-17T17:00:01+00:00"}
        records = deepcopy(next(source["records"] for source in prior["production"] if source["records"][0]["sid"] in query))
        return {"query": query, "records": records, "retrieved_at": "2026-11-17T17:00:02+00:00"}
    return fetch


def test_exact_batch_replaces_sequential_production_requests(prior):
    calls = []
    result = refresh_snapshot("2026-11-17T16:59:00Z", "2026-11", fallback=deepcopy(prior), connection=object(),
                              fetch=batch_fetch(prior, "exact", calls))
    production_calls = [query for query in calls if "past_events" not in query]
    assert len(production_calls) == 1 and production_calls[0].startswith("sid=(")
    assert production_calls[0].endswith("@asof:2026-11-17T16:59:00")
    rows = production_source_rows(result)
    summary = production_refresh_summary(rows)
    assert summary["successful_retrievals"] == 21 and summary["successful_identical_returned_points"] == 21
    for source, old in zip(result["production"], prior["production"]):
        # Each source keeps its own identity, points and storage as-of.
        assert source["records"] == old["records"]
        assert source["source_asof_query"] == "2026-11-17T16:59:00+00:00"
        assert source["source_attempt"]["request"]["batched_series"] == 21
        assert source["source_attempt"]["request"]["date_to"] == "2026-10-31T23:59:59"


@pytest.mark.parametrize("batch_mode", ["error", "partial", "duplicate", "substituted", "empty_points"])
def test_inexact_batch_falls_back_to_every_single_series_request(prior, batch_mode):
    calls = []
    result = refresh_snapshot("2026-11-17T16:59:00Z", "2026-11", fallback=deepcopy(prior), connection=object(),
                              fetch=batch_fetch(prior, batch_mode, calls))
    single = [query for query in calls if query.startswith('sid="')]
    assert len(single) == 21
    assert all("batched_series" not in source["source_attempt"]["request"] for source in result["production"])
    assert production_refresh_summary(production_source_rows(result))["successful_retrievals"] == 21
