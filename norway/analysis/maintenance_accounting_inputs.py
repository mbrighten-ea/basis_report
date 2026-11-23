"""Pinned v10 input and workbook trace. No provider requests or state writes."""
from norway import production, maintenance, field_construction
from norway.workbooks import cell, month_row
from norway.analysis.maintenance_shadow_inputs import ROOT, read_json, file_hash


OUTPUT = ROOT / "outputs/norway_review/maintenance-accounting_20261118-v10"
V9 = ROOT / "outputs/norway_review/maintenance-assumptions_20261117-v9"
V8 = ROOT / "outputs/norway_review/maintenance-universe_20261117-v8"
PILOT = ROOT / "outputs/norway_review/maintenance-impact_20261116"
OLD_EXPORT = ROOT / "outputs/norway_review/norway-2026-11_2026-11-12_09-15.json"
STATE = ROOT / "outputs/norway_review/.state"
# These are the existing v7 like-for-like comparisons, not new scope approvals.
DIRECT_FIELDS = {"Dvalin": "DVALIN", "Ormen Lange": "ORMEN LANGE", "Visund": "VISUND"}


def read_registered_book(source):
    workbook = STATE / "snapshots" / (source["sha256"] + ".xlsx")
    parsed = STATE / "parsed" / (source["sha256"] + "-ooxml-1.json")
    if file_hash(workbook) != source["sha256"]:
        raise ValueError("Registered workbook content changed")
    return read_json(parsed), {"workbook": str(workbook.relative_to(ROOT)),
                               "sha256": source["sha256"], "parsed": str(parsed.relative_to(ROOT)),
                               "parsed_sha256": file_hash(parsed)}


def capture_cell(book, sheet, address):
    return {"cell": sheet + "!" + address, "value": cell(book, sheet, address),
            "formula": cell(book, sheet, address, True)}


def workbook_trace(book, month):
    row = month_row(book, production.SHEET, "E", month)
    aggregate = production.aggregate_check(book, row, include_publication=False)
    if not aggregate["verified"]:
        raise ValueError("Workbook aggregate does not reproduce")
    deductions = maintenance.field_deductions(book, row, month)
    columns = field_construction.component_columns(book, row)
    coefficients = field_construction.aggregate_coefficients(book, row, columns)
    components = [{"column": col, "field": cell(book, production.SHEET, col + "23") or col,
                   "cached_mcm_d": cell(book, production.SHEET, col + str(row)),
                   "formula": cell(book, production.SHEET, col + str(row), True),
                   "national_coefficient": coefficients.get(col, 0)} for col in columns]
    # Trace the selected Troll regression boundary without changing its source.
    troll = field_construction.reproduce(book, row, {"column": "L", "cached_mcm_d": cell(book, production.SHEET, "L" + str(row))})
    external = {}
    for name, item in troll["trace"].items():
        if item.get("selection"):
            sheet, address = name.rsplit("!", 1)
            external[name] = capture_cell(book, sheet, address)
            # The chosen helper formula is the boundary of the field reader;
            # record its direct precedents to expose the maintenance coefficient.
            from norway.formulas import tree, references, addresses
            for ref in references(tree(item["formula"])) if item.get("formula") else ():
                sn, rows = addresses(ref, sheet)
                for cells in rows:
                    for target in cells:
                        if len(rows) * len(cells) <= 20:
                            external[sn + "!" + target] = capture_cell(book, sn, target)
    cells = [capture_cell(book, production.SHEET, col + str(row))
             for col in (*production.AGGREGATES, "D", "E", "HP", "L", "M", "N")]
    cells.append(capture_cell(book, production.SHEET, "E18"))
    for address, item in book["sheets"]["Gassco_raw"].items():
        if address.startswith("A") and str(item.get("value", "")).startswith(month):
            cells.extend(capture_cell(book, "Gassco_raw", col + address[1:]) for col in ("A", "B", "C"))
    cells.extend(capture_cell(book, "Gassco_raw", address) for address in ("A1", "B1", "B2", "A6"))
    # Source assumption cells can be unused or enter through a regression; a
    # numeric value here is never counted as an independent national deduction.
    maintenance_cells = [capture_cell(book, "maintenance", chr(66 + index) + "97")
                         | {"asset": cell(book, "maintenance", chr(66 + index) + "26")}
                         for index in range(20)]
    return {"row": row, "month": month, "forecast_mcm_d": cell(book, production.SHEET, "HN" + str(row)),
            "hp_cached_actual_mcm_d": cell(book, production.SHEET, "HP" + str(row)),
            "unit": "monthly-average mcm/d", "aggregate_check": aggregate,
            "aggregate_cells": cells, "field_deductions": deductions,
            "components": components, "maintenance_source_cells": maintenance_cells,
            "troll_regression": {"field_trace": troll, "helper_precedents": external},
            "boundary": "Current formula arithmetic reproduced; field curves, upstream calibration and external source caches remain frozen"}


def load_inputs():
    from norway.review import daily_observations
    from norway.production_actuals import normalize
    pilot = read_json(PILOT / "workbook.json")
    snapshot = read_json(V8 / "raw-snapshot.json")
    v9 = read_json(V9 / "results.json")
    if snapshot["workbook"]["registration"] != pilot["registration"]:
        raise ValueError("V9 and pilot workbook registrations differ")
    book, production_evidence = read_registered_book(pilot["registration"]["sources"]["production"])
    flows, flow_evidence = read_registered_book(pilot["registration"]["sources"]["flows"])
    captured = read_json(PILOT / "current-actuals.json")
    if len(captured["records"]) != 1:
        raise ValueError("Ambiguous pinned national actuals")
    actuals = normalize(captured["records"][0], captured["definition"], snapshot["month"], captured["retrieved_at"])
    files = sorted((STATE / "forecast_bundles" / pilot["registration"]["id"]).glob("*.json"))
    if len(files) != 1:
        raise ValueError("Select the unique pinned registration forecast bundle explicitly")
    frozen = read_json(files[0])
    old = read_json(OLD_EXPORT)
    inputs = [PILOT / "workbook.json", PILOT / "current-actuals.json", V8 / "raw-snapshot.json",
              V9 / "results.json", V9 / "verification.json", V9 / "manifest.json", OLD_EXPORT, files[0]]
    for source in (production_evidence, flow_evidence):
        inputs.extend(ROOT / source[key] for key in ("workbook", "parsed"))
    if read_json(V9 / "verification.json")["status"] != "Passed":
        raise ValueError("V9 verification must have passed")
    for name, digest in read_json(V9 / "manifest.json")["outputs"].items():
        if file_hash(V9 / name) != digest:
            raise ValueError("Preserved v9 output changed: " + name)
    return {"book": book, "flows": flows, "pilot": pilot, "v9": v9, "snapshot": snapshot,
            "actuals": actuals, "frozen_bundle": frozen, "old_export": old,
            "tracking": daily_observations(flows, snapshot["month"], snapshot["as_of"][:10]),
            "workbook_sources": {"production": production_evidence, "flows": flow_evidence},
            "provenance": {path.relative_to(ROOT).as_posix(): file_hash(path) for path in inputs}}
