"""V9 pinned evidence and targeted pre-2026 capture; no broad discovery."""
import argparse
from datetime import datetime, timezone
from pathlib import Path

from norway.analysis.maintenance_shadow_inputs import ROOT, read_json, save_json, error_evidence, file_hash
from norway.analysis.maintenance_throughput_inputs import fetch_records

BASE = ROOT / "outputs/norway_review/maintenance-universe_20261117-v8"
OUTPUT = ROOT / "outputs/norway_review/maintenance-assumptions_20261117-v9"
HISTORICAL = ROOT / "outputs/norway_review/maintenance-states_20261117-v5/production-historical-pre2026.json"
ALPHAS = (0.90, 1.00, 1.10, 1.20)
REROUTING = (0.0, 0.5, 1.0)
PROTOCOL = {
    "primary_alpha": 1.0,
    "stress_alphas": list(ALPHAS),
    "alpha_definition": "Rich standard volume divided by marketed dry-gas standard volume; constant within each group/scenario",
    "alpha_status": "User-declared exploratory stress grid; not calibrated, a confidence interval or physical bound",
    "reference": "Current group strict annual P90 copied at full precision from v8; historical complete prior 12-month P90",
    "historical_period": ["2024-01", "2025-12"],
    "historical_prediction": "Prior observed group output plus prior-month loss minus target-month loss at one origin-frozen capability and alpha",
    "historical_gates": [
        "All group constituents and complete prior twelve months; no zero imputation",
        "Comparable target/prior observed group output and at least one own positive restriction",
        "No unresolved signed/invalid capacity in target/prior month; common ceiling change at most 5%",
        "All grid-converted annual P90 and six-month maxima fit common notified ceiling",
        "No positive/invalid Karsto downstream restriction; Kristin additionally excludes Asgard gas-lift restriction/invalid-capacity months",
    ],
    "comparison": "Same retained asset/month pairs for every alpha, raw fixed80 and persistence; no parameter choice from errors",
    "fixed80_units": "Current inherited/raw inlet-basis benchmark preserved; optional divided-by-alpha comparator is explicitly labelled",
    "holdout": "2026 observations are current descriptive capability only; never used for selection, fitting or scoring",
    "aggregation": "No cross-node production total, national adjustment, workbook write or operational adoption",
    "routing": "Vesterled nomination proxy only; reroute 0%, 50%, 100% of initially displaced volume; not production",
}


def prepare_output(folder):
    """Record protection before capture or replay, including pre-created runs."""
    from norway.analysis.maintenance_tiers_research import protected_state
    folder = folder.resolve()
    if folder.parent != ROOT / "outputs/norway_review":
        raise ValueError("Use a flat Norway research directory")
    receipt = folder / "verification.json"
    if receipt.exists() and read_json(receipt).get("status") == "Passed":
        raise FileExistsError("Preserve verified v9 runs; select a new output")
    if not (folder / "safety-before.json").exists():
        before = protected_state()
        # This run owns its output files; only previous runs are protected.
        before["files"] = {name:digest for name,digest in before["files"].items()
                           if not (ROOT / name).is_relative_to(folder)}
        folder.mkdir(exist_ok=True)
        save_json(folder / "safety-before.json", before)
    path = folder / "document-baselines.json"
    if not path.exists():
        save_json(path, {name:{"sha256":file_hash(ROOT/name), "bytes":(ROOT/name).stat().st_size}
                         for name in ("docs/norwegian-review.md", "docs/maintenance-shadow-contract.md")})
    return folder


def collect(folder):
    """Fetch only copied Kristin/Njord capacity IDs and their processing gate."""
    from norway import sources
    folder = prepare_output(folder)
    path = folder / "historical-target-capacity.json"
    if path.exists():
        raise FileExistsError("Preserve captured historical evidence; select a new run")
    save_json(folder / "evaluation-protocol.json", PROTOCOL)
    catalogue = read_json(BASE / "historical-point-catalogue.json")
    targets = ("Kristin", "Njord", "Kårstø")
    ids = list(dict.fromkeys(row["sid"] for row in catalogue["records"]
                            if row["fields"]["source_obj"]["affected_asset_or_unit"] in targets))
    if not ids:
        raise ValueError("Expected copied historical catalogue identities")
    connection = sources.connection()
    result = {"targets": list(targets), "requested_ids": ids, "records": [], "requests": [],
              "cutoff": datetime.now(timezone.utc).isoformat(), "outcome": "in_progress",
              "date_from": "2023-01-01", "date_to": "2025-12-31T23:59:59",
              "purpose": "Revised 2024-2025 group evaluation and downstream quality gate only",
              "publication_vintage_verified": False}
    for start in range(0, len(ids), 60):
        batch = ids[start:start + 60]
        query = "sid=(" + ",".join('"' + sid + '"' for sid in batch) + ")"
        try:
            capture = fetch_records(connection, query, start=result["date_from"],
                                    end=result["date_to"], series_limit=len(batch) + 1)
            if {row["sid"] for row in capture["records"]} != set(batch):
                raise ValueError("Historical capacity identities missing or substituted")
            if any(stamp[:4] >= "2026" for row in capture["records"] for stamp in row["points"]):
                raise ValueError("Protected 2026 outcome entered historical capture")
            result["records"].extend(capture["records"])
            result["requests"].append({k:v for k,v in capture.items() if k != "records"})
            print(f"Captured {len(result['records'])}/{len(ids)} historical capacity series", flush=True)
        except Exception as error:
            result["outcome"] = "failure"
            result["error"] = error_evidence(error)
            save_json(path, result)
            raise RuntimeError("Targeted capture failed; safe error evidence saved") from None
        save_json(path, result)
    result["outcome"] = "success"
    result["retrieved_at"] = datetime.now(timezone.utc).isoformat()
    save_json(path, result)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    if args.output.resolve().parent != ROOT / "outputs/norway_review":
        raise ValueError("Use a flat Norway research directory")
    collect(args.output.resolve())
