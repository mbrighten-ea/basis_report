"""Read-only, dated v6 snapshots. No operational cache or workbook writes."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re

import pandas as pd

from norway.analysis.maintenance_states_inputs import OUTPUT as V5, ROOT, PILOT, read_json, file_hash, git
from norway.analysis.maintenance_throughput_inputs import fetch_records


def utc_timestamp(value):
    stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if stamp.tzinfo is None:
        raise ValueError("As-of timestamp must include a UTC offset or Z")
    return stamp.astimezone(timezone.utc)


def save_json(path, value):
    import json
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")


def error_evidence(error):
    """Retain a provider-error fingerprint and safe date-parser evidence only.

    SDK messages can include request URLs. Never persist those or credentials.
    The bounded date-parser excerpt contains only date/time characters.
    """
    message = str(error)
    date_error = re.search(r"invalid literal for int\(\) with base 10: '[0-9:+T.Z -]{1,80}'", message)
    return {"error_type": type(error).__name__, "message_sha256": hashlib.sha256(message.encode()).hexdigest(),
            "date_parser_excerpt": date_error.group() if date_error else None,
            "matched_error_terms": [term for term in ("invalid literal", "parse", "format", "date", "forbidden", "not_allowed") if term in message.lower()]}


def production_observation_status(records, month, as_of):
    """Provider observations are separate from request success and valid Q inputs."""
    months = sorted({stamp[:7] for record in records for stamp in record["points"]})
    latest = max(months, default=None)
    completed_end = min(pd.Period(month), pd.Period(utc_timestamp(as_of).strftime("%Y-%m"))) - 1
    missing = [str(period) for period in pd.period_range(pd.Period(latest) + 1, completed_end, freq="M")] if latest else None
    return {"latest_observation_month": latest, "missing_completed_months": missing,
            "missing_completed_month_count": len(missing) if missing is not None else None}


def observation_comparison(records, prior_records):
    """Compare returned points; a new historical range is not a revision claim."""
    def points_by_identity(rows):
        return {(record["sid"], pd.Timestamp(stamp).isoformat()): value for record in rows for stamp, value in record["points"].items()}
    current, previous = points_by_identity(records), points_by_identity(prior_records)
    latest = max((stamp[:7] for record in records for stamp in record["points"]), default=None)
    prior_latest = max((stamp[:7] for record in prior_records for stamp in record["points"]), default=None)
    return {"latest_month_change": "unchanged" if latest == prior_latest else "advanced" if latest and (not prior_latest or latest > prior_latest) else "earlier_or_missing",
            "previous_latest_observation_month": prior_latest,
            "returned_points_change": "unchanged" if current == previous else "changed",
            "changed_common_points": sum(current[key] != previous[key] for key in current.keys() & previous.keys()),
            "added_returned_points": len(current.keys() - previous.keys()), "absent_previous_points": len(previous.keys() - current.keys())}


def production_source_rows(snapshot):
    """One evidence row per source; replay never implies a new provider request."""
    rows = []
    for source in snapshot["production"]:
        record = source["records"][0]
        attempt = source.get("source_attempt", {})
        if attempt:
            outcome = attempt["outcome"]
        elif source["fallback"]:
            outcome = "failed_with_fallback"
        elif snapshot["mode"] == "fresh_read_only":
            outcome = "legacy_recorded_success"
        else:
            outcome = "not_attempted_pinned_evidence"
        rows.append({"sid": record["sid"], "field": record["fields"]["source_obj"]["discovery_field_name"],
                     "retrieval_outcome": outcome, "fallback": source["fallback"], "retrieved_at": source["retrieved_at"],
                     "analysis_as_of": snapshot["as_of"], "publication_vintage": source.get("publication_vintage"),
                     "source_storage_asof": source.get("source_asof_query"),
                     "source_attempt": attempt or None, "observation_comparison": source.get("observation_comparison"),
                     **production_observation_status(source["records"], snapshot["month"], snapshot["as_of"])})
    return rows


def production_refresh_summary(rows):
    return {"sources": len(rows),
            "successful_retrievals": sum(row["retrieval_outcome"] in ("success", "legacy_recorded_success") for row in rows),
            "failed_with_fallback": sum(row["retrieval_outcome"] == "failed_with_fallback" for row in rows),
            "not_attempted": sum(row["retrieval_outcome"] == "not_attempted_pinned_evidence" for row in rows),
            "successful_unchanged_latest_month": sum(row["retrieval_outcome"] == "success" and (row["observation_comparison"] or {}).get("latest_month_change") == "unchanged" for row in rows),
            "successful_identical_returned_points": sum(row["retrieval_outcome"] == "success" and (row["observation_comparison"] or {}).get("returned_points_change") == "unchanged" for row in rows),
            "latest_observation_months": sorted({row["latest_observation_month"] for row in rows if row["latest_observation_month"]})}


def pinned_snapshot():
    """Package existing evidence unchanged, including its differing vintages."""
    events = read_json(PILOT / "current-event-records.json")
    production = read_json(V5 / "production-refresh-descriptive.json")
    workbook = read_json(PILOT / "workbook.json")
    return {"schema": "norway-maintenance-shadow-snapshot-v6", "month": "2026-11",
            "as_of": utc_timestamp(events["cutoff"] + "+00:00").isoformat(),
            "mode": "pinned_v5_replay", "created_at": datetime.now(timezone.utc).isoformat(),
            "node_mappings": read_json(V5 / "results.json")["assets"],
            "events": {**events, "forecast_month": "2026-11", "refresh_status": "Pinned evidence; no external retrieval", "fallback": False},
            "production": [{"records": [record], "retrieved_at": production["retrieved_at"],
                            "publication_vintage": None, "source_asof_query": None, "fallback": False,
                            "refresh_status": "Pinned revised descriptive observation capture; publication vintage unverified"}
                           for record in production["records"]],
            "workbook": {"month": "2026-11", "registration": workbook["registration"],
                         "deduction_paths": read_json(PILOT / "workbook-maintenance-paths.json"),
                         "maintenance_profiles": read_json(PILOT / "current-model-profiles.json"),
                         "refresh_status": "Pinned workbook evidence, not refreshed", "verified_at": None,
                         "retrieved_at": workbook["registration"]["registered_at"]}}


def validate_snapshot(snapshot):
    if snapshot.get("schema") != "norway-maintenance-shadow-snapshot-v6":
        raise ValueError("Unsupported shadow snapshot schema")
    utc_timestamp(snapshot["as_of"])
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", snapshot["month"]):
        raise ValueError("Forecast month must be YYYY-MM")
    names = [row["asset"] for row in snapshot["node_mappings"]]
    expected = {row["asset"] for row in read_json(V5 / "results.json")["assets"]}
    if len(names) != 22 or set(names) != expected:
        raise ValueError("Snapshot must retain the established 22 unique node mappings")
    if not snapshot.get("events", {}).get("retrieved_at") or not snapshot.get("production"):
        raise ValueError("Snapshot lacks source records or their actual retrieval timestamps")
    if any(not source.get("retrieved_at") for source in snapshot["production"]):
        raise ValueError("Production source retrieval timestamp missing")
    for source in [snapshot["events"], *snapshot["production"]]:
        utc_timestamp(source["retrieved_at"])
    for source in snapshot["production"]:
        attempt = source.get("source_attempt")
        if attempt:
            if attempt["outcome"] not in ("success", "failed_with_fallback") or source["fallback"] != (attempt["outcome"] == "failed_with_fallback"):
                raise ValueError("Source outcome conflicts with fallback status")
            if attempt["outcome"] == "failed_with_fallback" and attempt["fallback_retrieved_at"] != source["retrieved_at"]:
                raise ValueError("Failed retrieval must retain the fallback retrieval timestamp")


def batched_production(connection, connection_error, fetch, priors, asof_query, start, end):
    """One request for every exact production SID instead of one request each.

    The previous sequential reads took 12-41 seconds for 21 series. The batch
    keeps each SID, window and @asof unchanged and is all-or-nothing: unless it
    returns exactly the requested SIDs, each once with points, it is discarded
    and every source uses the existing single-series request, validation and
    fallback. A partial batch could otherwise attribute points to the wrong SID.
    """
    identities = [prior["records"][0]["sid"] for prior in priors]
    empty = {"records": {}}
    if connection_error or len(identities) < 2 or any('"' in sid for sid in identities):
        return empty
    # Same exact-list form as norway.sources.metadata.
    query = "sid=(" + ",".join('"' + sid + '"' for sid in identities) + ")@asof:" + asof_query
    started = datetime.now(timezone.utc).isoformat()
    try:
        capture = fetch(connection, query, start=start, end=end, series_limit=len(identities) + 1)
    except Exception:
        return empty
    returned = [record["sid"] for record in capture["records"]]
    if (sorted(returned) != sorted(set(identities))
            or not all(record["points"] for record in capture["records"])):
        return empty
    return {"records": {record["sid"]: record for record in capture["records"]}, "query": query, "retrieved_at": capture["retrieved_at"],
            "started_at": started, "series_limit": len(identities) + 1, "requested": len(identities)}


def refresh_snapshot(as_of, month, fallback=None, connection=None, fetch=fetch_records, *, include_dismissed=False):
    """Capture relevant records once, falling back per source with its old date.

    The caller can pass a previously captured snapshot as the last verifiable
    source. Failure details retain exception types, not provider messages that
    could contain connection credentials.
    """
    from norway import sources

    stamp = utc_timestamp(as_of)
    if stamp > datetime.now(timezone.utc):
        raise ValueError("Fresh snapshot as-of cannot be in the future")
    period = pd.Period(month, freq="M")
    fallback = fallback or pinned_snapshot()
    snapshot = {"schema": fallback["schema"], "month": month, "as_of": stamp.isoformat(),
                "mode": "fresh_read_only", "created_at": datetime.now(timezone.utc).isoformat(),
                "node_mappings": fallback["node_mappings"]}
    connection_error = None
    if connection is None:
        try:
            connection = sources.connection()
        except Exception as error:
            connection_error = type(error).__name__
    asof_query = stamp.replace(tzinfo=None).isoformat(timespec="seconds")
    # This is the existing bounded Gassco capture query, not a new feed.
    start = (period.start_time - pd.Timedelta(days=1)).date().isoformat()
    end = (period + 1).start_time.date().isoformat()
    status_filter = '' if include_dismissed else 'NOT source_obj.event_status="Dismissed" '
    query = (rf'sid:gassco\past_events meta.dates_max>={start} meta.dates_min<={end} '
             + status_filter + '@asof:' + asof_query)
    attempted = datetime.now(timezone.utc).isoformat()
    try:
        if connection_error:
            raise ConnectionError(connection_error)
        capture = fetch(connection, query, start=start, end=end, series_limit=1000)
        if not capture["records"]:
            raise ValueError("Empty capacity capture is not evidence of no outages")
        snapshot["events"] = {**capture, "forecast_month": month, "cutoff": asof_query, "source_asof_query": stamp.isoformat(),
                              "refresh_status": "Retrieved read-only at requested as-of", "fallback": False}
    except Exception as error:
        snapshot["events"] = {**fallback["events"], "fallback": True, "attempted_at": attempted,
                              "requested_query": query, "refresh_status": "Refresh failed; retained dated capture",
                              "refresh_error_type": connection_error or type(error).__name__}
    # Exact production identifiers come from the saved discovered catalogue.
    # Observation months stop before the forecast month. No target outcome is
    # requested, and no scores or fitted parameters are calculated.
    production_start = (period - 24).start_time.date().isoformat()
    production_end = min(period.start_time.tz_localize("UTC") - pd.Timedelta(seconds=1), pd.Timestamp(stamp))
    # The established SDK accepts UTC date strings without an offset in df/dt.
    # The source storage-as-of and recorded retrieval times remain timezone-aware.
    production_end = production_end.tz_convert("UTC").tz_localize(None).isoformat()
    snapshot["production"] = []
    batch = batched_production(connection, connection_error, fetch, fallback["production"],
                               asof_query, production_start, production_end)
    for prior in fallback["production"]:
        identity = prior["records"][0]["sid"]
        query = 'sid="' + identity + '" @asof:' + asof_query
        attempted = datetime.now(timezone.utc).isoformat()
        attempt = {"started_at": attempted, "analysis_as_of": stamp.isoformat(),
                   "request": {"query": query, "date_from": production_start, "date_to": production_end, "series_limit": 2,
                               "source_storage_asof": asof_query + "+00:00"}}
        try:
            if connection_error:
                raise ConnectionError(connection_error)
            if identity in batch["records"]:
                # Same SID, window and storage as-of as the single-series request;
                # the shared request is recorded so timings are not double counted.
                capture = {"query": batch["query"], "retrieved_at": batch["retrieved_at"],
                           "records": [batch["records"][identity]]}
                attempt.update(started_at=batch["started_at"],
                               request={**attempt["request"], "query": batch["query"],
                                        "series_limit": batch["series_limit"], "batched_series": batch["requested"]})
            else:
                capture = fetch(connection, query, start=production_start, end=production_end, series_limit=2)
            if len(capture["records"]) != 1 or not capture["records"][0]["points"]:
                raise ValueError("Empty production refresh")
            if capture["records"][0]["sid"] != identity:
                raise ValueError("Returned production identifier differs from requested source")
            from norway.analysis.maintenance_throughput_research import load_monthly_rates
            load_monthly_rates(capture["records"])
            response_digest = hashlib.sha256(json.dumps(capture["records"], sort_keys=True, ensure_ascii=False, allow_nan=False).encode()).hexdigest()
            attempt.update({"completed_at": datetime.now(timezone.utc).isoformat(), "outcome": "success",
                            "response": {"records": len(capture["records"]), "points": sum(len(record["points"]) for record in capture["records"]),
                                         "records_sha256": response_digest, "validation": "Accepted existing production metadata checks"}})
            snapshot["production"].append({**capture, "fallback": False, "source_asof_query": asof_query + "+00:00",
                                            "source_attempt": attempt, "observation_comparison": observation_comparison(capture["records"], prior["records"]),
                                            "publication_vintage": None,
                                            "refresh_status": "Retrieved at source storage as-of; original publication vintage unverified"})
        except Exception as error:
            attempt.update({"completed_at": datetime.now(timezone.utc).isoformat(), "outcome": "failed_with_fallback",
                            "response": error_evidence(error), "fallback_retrieved_at": prior["retrieved_at"]})
            snapshot["production"].append({**prior, "fallback": True, "attempted_at": attempted,
                                            "source_attempt": attempt, "observation_comparison": None,
                                            "requested_query": query, "refresh_error_type": connection_error or type(error).__name__,
                                            "refresh_status": "Refresh failed; retained dated source, not current observations"})
    # Confirm the original registered bytes without reparsing, registering or
    # writing any operational .state file. Other months remain incomparable.
    workbook = dict(fallback["workbook"])
    registered = workbook["registration"]["sources"]["production"]
    try:
        if file_hash(Path(registered["original_path"])) != registered["sha256"]:
            raise ValueError("Registered workbook bytes changed")
        workbook.update({"verified_at": datetime.now(timezone.utc).isoformat(), "fallback": False,
                         "refresh_status": "Original registered workbook bytes verified unchanged; embedded forecast vintage retained"})
    except (OSError, ValueError) as error:
        workbook.update({"fallback": True, "verification_attempted_at": datetime.now(timezone.utc).isoformat(),
                         "refresh_error_type": type(error).__name__, "refresh_status": "Original path unavailable/changed; last registered workbook evidence retained with old vintage"})
    snapshot["workbook"] = workbook
    validate_snapshot(snapshot)
    return snapshot


def protection_receipt():
    """Protect accepted code, earlier evidence, live inputs and Git state."""
    prior = read_json(V5 / "safety-before.json")
    paths = {ROOT / name for name in prior["files"]}
    paths.update(path for path in V5.iterdir() if path.is_file())
    paths.update(ROOT / name for name in read_json(V5 / "manifest.json")["code"])
    for name in ("maintenance-shadow_20261117-v6-replay", "maintenance-shadow_20261117-v6-fresh", "maintenance-shadow_20261117-v6-current"):
        paths.update(path for path in (ROOT / "outputs/norway_review" / name).iterdir() if path.is_file())
    paths.update(path for path in (ROOT / ".git/HEAD", ROOT / ".git/packed-refs") if path.is_file())
    return {"captured_at": datetime.now(timezone.utc).isoformat(), "head": git("rev-parse", "HEAD"),
            "branch": git("branch", "--show-current"), "status": git("status", "--short", "--branch"),
            "files": {path.relative_to(ROOT).as_posix(): file_hash(path) for path in sorted(paths)},
            "checkpoint_before_sha256": file_hash(ROOT / "docs/norwegian-review.md")}
