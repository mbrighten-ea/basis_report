"""Small reviewed-evidence registry for the pinned November inventory.

These are research classifications, not operational routing configuration.
Unknown cases stay explicit; a matching label alone never permits a calculation.
"""

PHYSICAL = "Physical estimate"
CONDITIONAL = "Conditional physical estimate"
UNASSESSED = "Not assessed"

FIELD_SCOPES = {
    "Visund": {
        "classification": CONDITIONAL, "fields": ["VISUND"],
        "reason": "Retain v3 single-field/entry-node correspondence. Exact node boundary and Kollsnes allocation are not verified; historical capability can exceed the current notified ceiling.",
        "dependencies": ["Kollsnes"], "workbook_comparable": True,
    },
    "Oseberg": {
        "classification": CONDITIONAL, "fields": ["OSEBERG", "OSEBERG SØR", "OSEBERG ØST", "TUNE"],
        "reason": "Retain v3 marketed-equivalent field-centre group. Tune injection/export rights support the proxy, but it is not measured node flow. Do not subtract the licence-only Excel deduction from this group loss.",
        "dependencies": ["Oseberg Gas Transport", "Heimdal bypass", "Statpipe/Vesterled"], "workbook_comparable": False,
    },
    "Ormen Lange": {
        "classification": CONDITIONAL, "fields": ["ORMEN LANGE"],
        "reason": "Dry-gas field to Nyhamna supports a single-field proxy. Prior operating rates exceed the November notice ceiling; applying the requested min(Q,C) equation is an explicit current-ceiling scenario, not proof of matching timeless capacity.",
        "dependencies": ["Nyhamna", "Langeled"], "workbook_comparable": True,
    },
    "Dvalin": {
        "classification": PHYSICAL, "fields": ["DVALIN"],
        "reason": "Dvalin has a dedicated gas-processing module on Heidrun and exports via Polarled. The named Dvalin field includes its deposits; do not add Heidrun licence output. Standard-volume marketed gas is used as the field production proxy for research; downstream losses are separate.",
        "dependencies": ["Dedicated Heidrun module", "Polarled", "Nyhamna"], "workbook_comparable": True,
    },
}

SPECIAL_SCOPES = {
    "Åsgard": (UNASSESSED, ["ÅSGARD", "MIKKEL", "MORVIN", "TRESTAKK", "HALTEN ØST"],
               "Satellite-rich entry scope and rich-gas/NGL-removal basis remain unreconciled. Field-only marketed gas is not substituted.", ["Åsgard Transport", "Kårstø"]),
    "Kristin": (UNASSESSED, ["KRISTIN", "TYRIHANS", "MARIA"],
                "Kristin processes connected Tyrihans/Maria streams and exports rich gas to Kårstø. Licence-only production is incompatible; a dated group volume-basis reconciliation is missing.", ["Åsgard Transport", "Kårstø"]),
    "Njord": (UNASSESSED, ["NJORD", "HYME", "BAUGE", "FENJA"],
              "Njord includes Hyme, Bauge and Fenja following the 2022 restart. No dated feed/basis reconciliation to the Åsgard Transport entry node; a Njord-only rate is insufficient.", ["Åsgard Transport", "Kårstø"]),
    "Nyhamna": (CONDITIONAL, ["ORMEN LANGE", "AASTA HANSTEEN", "DVALIN"],
                "Retain v2 conditional network: these three marketed-equivalent feeds, no unobserved feed, plant basis factor 1.0. Neither completeness nor exact plant basis is verified; inherit v2 basis-factor/omitted-feed sensitivity and allocate only incremental plant loss after upstream restrictions.", ["Polarled", "Ormen Lange pipelines", "Langeled"]),
    "St Fergus": (UNASSESSED, [],
                  "Receiving-terminal restrictions are not a unique Norwegian production cut. Dated Norwegian feed, alternative-exit capacity and upstream allocation are absent.", ["Vesterled/FLAGS receiving routes", "Alternative exits unverified"]),
    "Troll": (UNASSESSED, ["TROLL"],
              "Preserve the workbook's separate empirical regression. No general physical coefficient or new Troll deduction is substituted.", ["Kollsnes", "Separate Troll regression"]),
    "Kollsnes": (UNASSESSED, ["TROLL", "VISUND", "KVITEBJØRN"],
                 "No positive pinned November notice. Connected-field/processing-basis and effective routing reconciliation would be needed; the inactive Troll helper is not a physical loss estimate.", ["Multiple field feeds", "Export network"]),
    "Kårstø": (UNASSESSED, [],
               "No positive pinned November notice. Rich-gas inputs, NGL extraction, multiple trains and routing are not reconciled with marketed field gas; do not infer a zero physical loss from the workbook's zero input.", ["Åsgard Transport", "Statpipe", "Multiple feeds"]),
}

NEW_SOURCES = [
    {"name": "Norwegian Petroleum: Kristin", "url": "https://www.norskpetroleum.no/en/facts/field/kristin/", "evidence": "Kristin processes Tyrihans/Maria streams; rich gas goes via Åsgard Transport to Kårstø for NGL/condensate removal. This blocks a licence-only conversion."},
    {"name": "Norwegian Petroleum: Njord", "url": "https://www.norskpetroleum.no/en/facts/field/njord", "evidence": "Njord restarted at end-2022 and hosts Hyme, Bauge and Fenja. Gas exports via Åsgard Transport to Kårstø; field-only output is not the whole node."},
    {"name": "Norwegian Petroleum: Dvalin", "url": "https://www.norskpetroleum.no/en/facts/field/dvalin/", "evidence": "The named field comprises East, West and North deposits and is tied to Heidrun, with gas exported through Polarled/Nyhamna. Avoid adding Heidrun production as Dvalin gas."},
    {"name": "Norwegian Petroleum: Aasta Hansteen", "url": "https://www.norskpetroleum.no/en/facts/field/aasta-hansteen/", "evidence": "Field includes Luva, Haklang and Snefrid accumulations and exports via Polarled to Nyhamna. It is used as a conditional Nyhamna feed, not given an invented field ceiling."},
    {"name": "Norwegian Petroleum: Ormen Lange", "url": "https://www.norskpetroleum.no/en/facts/field/ormen-lange/", "evidence": "Dry-gas field developed with subsea infrastructure and compression. Depletion and changed compression mean an annual achieved rate is not a forecast of normal monthly production."},
    {"name": "Norwegian Petroleum: Heidrun", "url": "https://www.norskpetroleum.no/en/facts/field/heidrun/", "evidence": "Dvalin uses a dedicated processing module on Heidrun and exports through Polarled, separate from treating all Heidrun licence gas as Dvalin flow."},
]


def asset_name(raw):
    key = raw.upper().replace(".", "").replace(" ", "")
    if key.endswith("SGARD"):
        return "Åsgard"
    if key in ("KARSTO", "KÅRSTØ"):
        return "Kårstø"
    if key == "STFERGUS":
        return "St Fergus"
    return raw.title()


def physical_scope(asset):
    source = FIELD_SCOPES[asset]
    return {"compatible": True, "status": source["classification"], "explanation": source["reason"],
            "production_unit": "mcm/d", "capacity_unit": "mcm/d"}
