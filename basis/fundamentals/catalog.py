"""Bounded contracts for the NWE basis study. Volume forecasts are monthly totals."""
from dataclasses import dataclass

MARKETS = {"NBP": "p/th", "ZTP": "EUR/MWh", "THE": "EUR/MWh"}
EUR = "teams\\natural_gas\\EUR\\"
PRICE = "teams\\natural_gas\\price\\"

@dataclass(frozen=True)
class Series:
    name: str
    sid: str
    unit: str
    window: str
    markets: tuple
    indicator: str = ""


# Match the UK/Belgian workbook boundaries in the established Basis extractor.
# Positive weights increase the remaining call on cross-border supply.
BALANCES = {
    "NBP": {"uk_demand": 1, "ireland_exports": 1, "uk_production": -1,
            "uk_norway": -1, "uk_lng": -1, "uk_withdrawal": -1},
    "ZTP": {"be_demand": 1, "be_lng": -1, "be_norway": -1, "be_withdrawal": -1,
            "be_from_uk": -1, "be_from_lu": -1, "be_from_fr_h": -1,
            "be_from_fr_l": -1, "be_from_nl_l": -1},
    "THE": {"de_demand": 1, "de_production": -1, "de_lng": -1},
}
VOLUMES = {
    "NBP": {"uk_demand": "GB_total_demand", "ireland_exports": "GB_exports_to_IE",
            "uk_production": "GB_UKCS_supply", "uk_norway": r"NO\gassco_UK",
            "uk_lng": "GB_LNG_sendout", "uk_withdrawal": "GB_net_storage_withdrawal",
            "uk_imports": "GB_continental_imports", "uk_exports": "GB_continental_exports"},
    "ZTP": {"be_demand": "BE_total_demand", "be_lng": "BE_LNG_sendout",
            "be_norway": "BE_Norway_supply", "be_withdrawal": "BE_storage_inj_with",
            "be_from_uk": "BE_UK_net_flows", "be_from_lu": "BE_luxembourg_net_flows",
            "be_from_fr_h": "BE_France_net_flows", "be_from_fr_l": "BE_France_BlaregniesL_net_flows",
            "be_from_nl_l": "BE_NL_lcal_net_flows", "be_from_de_nl": "BE_DE-NL_net_flows"},
    "THE": {"de_demand": r"NWE_balance\DE_demand", "de_production": r"nwe_balance\de_production",
            "de_lng": r"nwe_balance\de_lng_sendout", "no_to_de_nl": r"NO\gassco_NL_and_DE",
            "no_to_de": r"NO\gassco_DE", "nl_demand": r"NWE_balance\NL_demand"},
}
ALL = tuple(MARKETS)
SERIES = [Series(key, EUR + sid, "bcm", "month", (hub,)) for hub, items in VOLUMES.items()
          for key, sid in items.items()]
SERIES += [Series("ea_" + hub, PRICE + hub + "-TTF", unit, "month", (hub,))
           for hub, unit in [("NBP", "p_therm"), ("ZTP", "eur/MWh"), ("THE", "eur_MWh")]]
SERIES += [
    Series("no_pipeline", EUR + r"NO\gassco_total", "bcm", "month", ALL),
    Series("no_production_ex_snohvit", EUR + "NO_production_excl_Snohvit", "bcm", "month", ALL),
    Series("troll_maintenance", EUR + r"daily_NO\NO_maintenance_Troll", "mcm_d", "delivery", ALL),
    Series("europe_lng_imports", EUR + r"EU_balance\Europe_LNG_imports", "bcm", "month", ALL),
    Series("be_lng_stock", EUR + "be_lng_stock_level", "mcm", "recent", ("ZTP",)),
    Series("de_fill", EUR + "DE_storage_underground_percentage_full", "pct", "recent", ("THE",)),
    Series("nl_fill", EUR + "NL_storage_underground_percentage_full", "pct", "recent", ("THE",)),
    Series("de_inventory", EUR + "de_storage_underground_stock_level_mcm", "mcm", "recent", ("THE",)),
    Series("nl_inventory", EUR + "nl_storage_underground_stock_level_mcm", "mcm", "recent", ("THE",)),
    Series("de_draw", EUR + "de_storage_underground_net_withdrawals_mcm", "mcm", "recent", ("THE",)),
]
ROUTES = {
    "IUK": (("NBP","ZTP"), r"UK-TSO-0003\Bacton (IUK)", "BE to GB"),
    "BBL": (("NBP",), r"UK-TSO-0004\Bacton (BBL)", "NL to GB"),
    "BE-DE": (("ZTP","THE"), r"BE-TSO-0001\VIP THE-ZTP", "BE to DE"),
    "NL-DE": (("THE",), r"NL-TSO-0001\VIP TTF-THE-H", "NL to DE, H-gas"),
    "BE-NL": (("ZTP",), r"BE-TSO-0001\VIP BENE", "BE to NL"),
}
for route, (markets, point, direction) in ROUTES.items():
    for indicator in ("Firm Booked", "Firm Available", "Firm Technical", "Physical Flow", "Nomination"):
        sid = "\\".join(("ENTSOG", "transport_point", point, "exit", indicator))
        window = "delivery" if indicator.startswith("Firm") else "recent"
        SERIES.append(Series(route + " " + indicator, sid, "kWh_d", window, markets, indicator))

LABELS = {"NBP": "UK net continental requirement", "ZTP": "Belgian H-gas requirement from DE/NL",
          "THE": "German demand left for pipelines and storage"}
OCT = "https://my.energyaspects.com/redirects/publication/blt979ebe4cc873750a"
NOV = "https://my.energyaspects.com/redirects/publication/bltfebfe204fdaee26f"
BBL = "https://www.bblcompany.com/tariffs/tariffs-gas-year-2026-and-beyond"
GERMAN = "https://www.bayernets.de/en/press/article/neues-briefmarkenentgelt-ab-dem-01012027-fuer-das-marktgebiet-trading-hub-europe-the"
IUK = "https://www.fluxys.com/en/natural-gas-and-biomethane/empowering-you/tariffs/tariff_interconnector"
# Publication benchmarks are direct transcriptions, never generated from a model SID.
PUBLICATIONS = [
    ("2026-10-15T14:36:55Z", "Winter differences", OCT, None,
     {"NBP": (1.60, 3.76), "ZTP": (-0.22, None), "THE": (2.47, 1.47)}),
    ("2026-11-12T18:48:10Z", "Down to the routes", NOV, "2026-11-11",
     {"NBP": (1.96, 3.50), "ZTP": (0.03, 0.20), "THE": (2.39, 1.61)}),
]
