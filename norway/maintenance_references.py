"""Maintenance-free workbook references, preserving all other formula inputs."""
from . import field_construction, maintenance, production
from .formulas import addresses, evaluate, references, tree
from .workbooks import cell, month_row


def workbook_references(book, month):
    """Re-evaluate field paths with separate maintenance terms neutralised.

    These are monthly expected rates, not an invented daily Excel forecast.
    Manual offsets in deduction cells remain in force; gross caps and all other
    manual/depletion inputs continue through the workbook expression evaluator.
    """
    row = month_row(book, production.SHEET, "E", month)
    deductions = {p["column"]: p for p in maintenance.field_deductions(book, row, month)}
    result = {}
    for column in field_construction.component_columns(book, row):
        name = cell(book, production.SHEET, column + "23")
        value = cell(book, production.SHEET, column + str(row))
        if not name or not production.numeric(value) or value < 0:
            continue
        field = {"column": column, "cached_mcm_d": value}
        baseline = field_construction.reproduce(book, row, field)
        overrides, neutralised = {}, []
        if column in deductions:
            path = deductions[column]
            if not path["verified"]:
                continue
            overrides[path["deduction_cell"]] = path["manual_offset_mcm_d"]
            neutralised.append({"cell": path["deduction_cell"],
                                "original": path["effective_deduction_mcm_d"],
                                "replacement": path["manual_offset_mcm_d"],
                                "formula": path["deduction_formula"]})
        # Troll uses an external regression rather than a separate net deduction.
        # Evaluate its active helper with only its maintenance input neutralised.
        if name == "TROLL":
            for target, evidence in baseline["trace"].items():
                if not evidence.get("selection") or not evidence.get("formula"):
                    continue
                sheet, address = target.rsplit("!", 1)
                inputs = {}
                for ref in references(tree(evidence["formula"])):
                    sn, rows = addresses(ref, sheet)
                    for cells in rows:
                        for source in cells:
                            formula = cell(book, sn, source, True) or ""
                            if "maintenance!" in formula.lower():
                                offset, _ = maintenance.manual_component(formula)
                                inputs[(sn, source)] = offset
                                neutralised.append({"cell": sn + "!" + source,
                                                    "original": cell(book, sn, source),
                                                    "replacement": offset, "formula": formula})
                if inputs:
                    overrides[target] = evaluate(tree(evidence["formula"]),
                        lambda sn, a: inputs.get((sn, a), cell(book, sn, a)), sheet)
        if overrides and not baseline["verified"]:
            continue
        changed = field_construction.reproduce(book, row, field, overrides) if overrides else baseline
        reference = changed["recalculated_mcm_d"]
        # Cached-only boundaries are legitimate existing workbook forecasts when
        # no separate maintenance term is demonstrated by the active formula.
        if not overrides:
            reference = value
        if not production.numeric(reference) or reference < 0:
            continue
        result[name] = {"field": name, "column": column, "month": month,
            "unit": "mcm/d", "reference_mcm_d": reference, "original_net_mcm_d": value,
            "source_cell": production.SHEET + "!" + column + str(row),
            "formula": cell(book, production.SHEET, column + str(row), True),
            "neutralised_maintenance": neutralised, "trace": changed["trace"],
            "method": "workbook_maintenance_free" if neutralised else "workbook_no_separate_maintenance_term",
            "assumption": "Monthly field rate used as constant expected operating reference within restriction intervals; not a daily Excel forecast"}
    return result


def group_reference(fields, references):
    missing = [field for field in fields if field not in references]
    return {"fields": fields, "method": "workbook_maintenance_free_group",
            "normal_throughput_mcm_d": None if missing else sum(references[f]["reference_mcm_d"] for f in fields),
            "missing_fields": missing, "components": [references[f] for f in fields if f in references]}
