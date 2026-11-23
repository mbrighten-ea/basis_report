"""Evidence-led v8 scope registry; these are research proposals, not settings.

Connections describe gas paths, not additive production groups. Inactive points
receive a bounded mapping review rather than a speculative throughput estimate.
"""

PRINCIPLES = 'https://gassco.eu/wp-content/uploads/2023/04/principles-for-publication_rev-01.12.2020.pdf'
TERMS = 'https://gassco.eu/wp-content/uploads/2026/01/Gassled-Terms-and-Conditions-01.01.2026-with-Appendices.pdf'
TRANSPORT = 'https://gassco.eu/en/transport-map/'
UK = 'https://gassco.eu/en/mottaksterminaler/the-united-kingdom/'

RICH_GROUPS = {
    'Åsgard': ['ÅSGARD', 'MIKKEL', 'MORVIN', 'TRESTAKK', 'HALTEN ØST'],
    'Kristin': ['KRISTIN', 'TYRIHANS', 'MARIA'],
    'Njord': ['NJORD', 'HYME', 'BAUGE', 'FENJA'],
}

EVIDENCE = [
    ('publication', PRINCIPLES, 'Node availability can cover several licences. Published exit series are nominations, including St Fergus/Vesterled separately from SEGAL. Network flexibility can absorb restrictions.', 'Names, units and capacity reductions alone do not establish production loss.'),
    ('rich_factor', TERMS, 'Operations Manual 2.4, page 8 (PDF page 40), defines a field-specific Area C rich-gas factor as delivered rich gas divided by allocated dry gas. Area B carries rich gas to Kårstø.', 'A documented reconciliation exists in principle, but no numerical field factors were obtained. Gross withdrawals are not a substitute.'),
    ('transport', TRANSPORT, 'Operator topology identifies rich-gas entries, processing hubs, dry-gas crossovers and separate exits.', 'Dependency edges are not spare-capacity observations or independently notified outages.'),
    ('karsto', 'https://gassco.eu/en/prosessanlegg/karsto/', 'Kårstø separates rich-gas hydrocarbons from Statpipe and Åsgard Transport; dry gas exits through Statpipe and Europipe II.', 'Do not equate inlet rich-gas volume and marketed dry gas.'),
    ('asgard', 'https://www.norskpetroleum.no/en/facts/field/asgard/', 'Åsgard includes Midgard/Smørbukk accumulations. Mikkel and Morvin connect to B; Trestakk connects to A. B supplies Tyrihans gas lift.', 'Do not add named accumulations again. Cross-node gas lift is a further gross-production overlap risk.'),
    ('mikkel', 'https://www.norskpetroleum.no/en/facts/field/mikkel/', 'Mikkel gas is routed through Åsgard B and Åsgard Transport to Kårstø.', 'Include the satellite, while retaining the rich/dry reconciliation blocker.'),
    ('halten', 'https://www.norskpetroleum.no/en/facts/field/halten-ost/', 'Halten Øst started in March 2025 and uses Åsgard infrastructure.', 'An older Åsgard-only capability omits a new producing regime. Missing pre-start months are not imputed.'),
    ('kristin', 'https://www.norskpetroleum.no/en/facts/field/kristin/', 'Kristin handles Tyrihans and Maria. Rich gas goes through Åsgard Transport to Kårstø for NGL/condensate separation.', 'Construct the connected group, but do not call its dry-gas rate an inlet meter.'),
    ('njord', 'https://www.norskpetroleum.no/en/facts/field/njord/', 'Njord restarted in late 2022; Hyme, Bauge and Fenja are tied back. Gas is exported to Åsgard Transport.', 'Use the post-restart group. Licence-only or pre-restart capability would miss scope/regime changes.'),
    ('stfergus', UK, 'The Gassco receiving site handles Vesterled dry gas and British FUKA rich gas.', 'Vesterled nominations can inform a route scenario, not whole-site or Norwegian production loss.'),
    ('ogt', 'https://gassco.eu/en/rorledningsnettverk/ogt/', 'Oseberg gas reaches Heimdal and can continue through Vesterled to St Fergus or Statpipe toward Emden.', 'An alternative path is established; its dated spare capacity is not.'),
    ('vesterled', 'https://gassco.eu/en/rorledningsnettverk/vesterled/', 'Vesterled links Heimdal to St Fergus.', 'Keep it distinct from FLAGS/SEGAL; the earlier combined route description is corrected in v8 only.'),
    ('aasta', 'https://www.norskpetroleum.no/en/facts/field/aasta-hansteen/', 'Aasta Hansteen includes Snefrid Nord and exports gas through Polarled to Nyhamna. It went off plateau in 2024; Irpa is described as under construction.', 'A conditional single-field historical proxy is testable, with downstream exclusions. Decline makes annual capability different from expected output.'),
    ('ekofisk', 'https://www.norskpetroleum.no/en/facts/field/ekofisk/', 'Ekofisk J routes Ekofisk-area gas through Norpipe to Emden.', 'The notice may describe a hub, not the Ekofisk licence alone; host-group completeness is not established.'),
    ('sverdrup', 'https://www.norskpetroleum.no/en/facts/field/johan-sverdrup/', 'Johan Sverdrup gas exports through a connection to Statpipe and Kårstø.', 'Retain the rich-gas/processing boundary before using marketed output for the entry point.'),
    ('gina', 'https://www.norskpetroleum.no/en/facts/field/gina-krog/', 'Gina Krog rich gas goes to Sleipner A; sales gas exits via Gassled Area D. Gas injection ended in 2021.', 'Gina Krog Import is not automatically a second independent producing field or a negative outage.'),
]

# Additional maintenance identities discovered beyond v7. Fields listed
# for a hub are known associations, not an assertion of exhaustive feed metering.
EXTRA_POINTS = {
    'Troll to Area G': ('route_transfer', ['TROLL'], ['Troll', 'Area G', 'Kollsnes'], 'Only the dismissed 2026-70 notice was discovered. This directional transfer is distinct from Troll production; routing and the transfer boundary are not reconciled.', ['publication', 'rich_factor']),
    'Fields Delivering into SEGAL': ('shared_entry', ['GJØA', 'STATFJORD', 'KNARR'], ['Gjøa Gas Pipe', 'Tampen Link', 'Knarr Gas Pipeline', 'FLAGS/SEGAL'], 'SEGAL entry aggregates multiple routes and may include UK-associated streams; field completeness, allocation and volume basis are unresolved.', ['publication', 'transport']),
    'Easington': ('exit', [], ['Langeled South', 'Sleipner Riser'], 'Exit delivery can change through routing, linepack and nomination changes; dated alternative-route capacity and upstream attribution are missing.', ['transport', 'publication']),
    'Emden': ('exit', [], ['Norpipe', 'Europipe', 'Dornum/Emden crossover'], 'Aggregate receiving/metering streams overlap network exports; do not assign all capacity to one field.', ['transport', 'publication']),
    'Gina Krog Import': ('import', ['GINA KROG'], ['Sleipner', 'Gina Krog'], 'Import/injection-direction boundary and notice semantics need an identified reference state; not an independent production stream.', ['gina']),
    'Dornum': ('exit', [], ['Europipe II', 'Europipe', 'Emden', 'Nybro branch'], 'Exit capacity requires upstream and alternative-routing attribution. The current zero-unavailability notice establishes no production effect.', ['transport', 'publication']),
    'Dunkerque': ('exit', [], ['Franpipe', 'Draupner E'], 'Dated alternative exits and Norwegian upstream allocation are missing.', ['transport', 'publication']),
    'Johan Sverdrup': ('rich_entry', ['JOHAN SVERDRUP'], ['Statpipe rich gas', 'Kårstø'], 'New historical identity; marketed/inlet basis and dated scope need reconciliation before a physical or fixed80 production estimate.', ['sverdrup', 'karsto']),
    'Zeebrugge': ('exit', [], ['Zeepipe', 'Sleipner', 'Draupner'], 'Export-route availability is not a unique production restriction; joint network capacity is missing.', ['transport', 'publication']),
    'Nybro': ('exit', [], ['Europipe II', 'Baltic Pipe'], 'Branch routing and displacement of other exits are unresolved; no isolated Norwegian production deduction.', ['transport', 'publication']),
    'Ekofisk': ('production_hub', ['EKOFISK'], ['Ekofisk J', 'Norpipe', 'Emden'], 'Ekofisk-area host feeds are not reconciled to the notice node; the licence is only a known constituent.', ['ekofisk']),
}

# Directed dependencies used for visibility and overlap warnings, never a new
# network optimiser. Nodes and pipes remain separate inventory denominators.
INFRASTRUCTURE = [
    ('Åsgard Transport', ['Åsgard', 'Kristin', 'Njord', 'Norne', 'Skarv', 'Heidrun'], ['Kårstø'], 'rich gas'),
    ('Statpipe rich gas', ['Gullfaks', 'Johan Sverdrup'], ['Kårstø'], 'rich gas; feed list partial'),
    ('Polarled', ['Aasta Hansteen', 'Dvalin'], ['Nyhamna'], 'gas; conditional feed subset'),
    ('Ormen Lange pipelines', ['Ormen Lange'], ['Nyhamna'], 'field gas'),
    ('Kvitebjørn Pipeline', ['Kvitebjørn', 'Visund'], ['Kollsnes'], 'rich gas'),
    ('OGT', ['Oseberg'], ['Heimdal bypass'], 'dry gas'),
    ('Vesterled', ['Heimdal bypass'], ['St Fergus'], 'dry gas; alternative Statpipe path'),
    ('Statpipe dry gas', ['Kårstø', 'Heimdal bypass'], ['Draupner', 'Norpipe'], 'dry gas'),
    ('Langeled North', ['Nyhamna'], ['Sleipner Riser'], 'dry gas'),
    ('Langeled South', ['Sleipner Riser'], ['Easington'], 'dry gas'),
    ('Europipe', ['Draupner'], ['Dornum', 'Emden'], 'dry gas'),
    ('Europipe II', ['Kårstø'], ['Dornum', 'Nybro'], 'dry gas; Baltic Pipe branch'),
    ('Franpipe', ['Draupner'], ['Dunkerque'], 'dry gas'),
    ('Zeepipe', ['Sleipner Riser', 'Draupner'], ['Zeebrugge'], 'dry gas'),
    ('Zeepipe II A/B', ['Kollsnes'], ['Sleipner Riser', 'Draupner'], 'dry gas'),
    ('Norpipe', ['Ekofisk', 'Draupner'], ['Emden'], 'dry gas; shared export'),
    ('Gjøa Gas Pipe', ['GJØA'], ['FLAGS/SEGAL'], 'SEGAL feed'),
    ('Tampen Link', ['STATFJORD'], ['FLAGS/SEGAL'], 'SEGAL feed'),
    ('Knarr Gas Pipeline', ['KNARR'], ['FLAGS/SEGAL'], 'historical SEGAL feed; not current field availability'),
    ('Haltenpipe', ['Heidrun'], ['Tjeldbergodden'], 'separate route; do not assign all Heidrun gas to Åsgard Transport'),
]


def canonical_point(name):
    return 'St Fergus' if name in ('St.Fergus', 'St. Fergus', 'StFergus', 'St_Fergus') else name


def evidence_rows():
    return [{'id': key, 'url': url, 'checked_date': '2026-11-17', 'finding': finding,
             'consequence': consequence, 'evidence_role': 'Current infrastructure context; not historical-origin evidence'}
            for key, url, finding, consequence in EVIDENCE]
