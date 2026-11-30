"""Optional analyst-supplied records. All inputs are read-only and versioned in run evidence."""
from datetime import date
import math
import pandas as pd
from .calculations import matched_spread
from .catalog import MARKETS, ROUTES


def supplied_inputs(payload, cutoff, months, periods, markets):
    flows, quotes = {}, {}
    for row in payload.get("records", []):
        vintage = pd.Timestamp(row["known_at"])
        if vintage.tz is None or not str(row.get("source", "")).strip():
            raise ValueError("Each record needs a source and timezone-aware known_at")
        if vintage > pd.Timestamp(cutoff):
            continue
        if row["kind"] == "daily_flow":
            route, day = row["route"], date.fromisoformat(row["gas_day"]).isoformat()
            if route not in ROUTES or row["direction"] != ROUTES[route][2]:
                raise ValueError("Route and direction mismatch")
            if not set(markets).intersection(ROUTES[route][0]) or day[:7] not in months:
                continue
            if (row["unit"] != "GWh/gas day" or row["basis"] != "gross"
                    or row["calendar"] != "ENTSOG gas-day start date"):
                raise ValueError("Expected gross energy for the named ENTSOG gas day")
            value = row["value"]
            if value is not None and (not math.isfinite(value) or value < 0):
                raise ValueError("Invalid daily gross forecast")
            if (route, day) in flows:
                raise ValueError("Duplicate daily forecast")
            flows[route, day] = value
        elif row["kind"] == "settlements":
            market = row["market"]
            h, t = row["hub"], row["ttf"]
            if h["period"] not in set(months + periods) or market not in markets:
                continue
            if (h["unit"] != MARKETS[market] or h["location"] != market or t["location"] != "TTF"
                    or h["session"] > vintage.date().isoformat()
                    or h["session"] != t["session"] or h["period"] != t["period"]
                    or not h.get("session_definition") or h["session_definition"] != t.get("session_definition")):
                raise ValueError("Settlement identity, tenor or session mismatch")
            for leg in [h, t] + ([row["fx"]] if row.get("fx") else []):
                if not leg.get("source_id") or (leg["value"] is not None and not math.isfinite(leg["value"])):
                    raise ValueError("Expected a source ID and finite or null price")
            key = market, h["period"]
            if key in quotes:
                raise ValueError("Duplicate supplied comparison")
            quotes[key] = dict(value=matched_spread(h,t,row.get("fx")), session=h["session"], source=row["source"])
        else:
            raise ValueError(f"Unknown input kind {row['kind']}")
    return flows, quotes
