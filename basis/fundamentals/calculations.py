"""Pure queries. Currency conversion requires a same-session GBP per EUR fixing."""
import math
import pandas as pd
from .catalog import BALANCES, LABELS, MARKETS, PUBLICATIONS, ROUTES, BBL, GERMAN
from .sources import delivery_months

def difference(a, b):
    return None if a is None or b is None else a - b


def matched_spread(hub, ttf, fx=None):
    """Each leg has period, session, unit, value. TTF is EUR/MWh."""
    if (hub["period"], hub["session"]) != (ttf["period"], ttf["session"]):
        return None
    if ttf["unit"] != "EUR/MWh":
        raise ValueError("Expected TTF in EUR/MWh")
    base = ttf["value"]
    if hub["unit"] == "p/th":
        if not fx or fx["session"] != hub["session"] or fx["unit"] != "GBP/EUR":
            return None
        if fx["value"] is None or base is None:
            return None
        if fx["value"] <= 0:
            raise ValueError("Expected positive GBP/EUR")
        base *= fx["value"] * 2.93071
    elif hub["unit"] != "EUR/MWh":
        raise ValueError("Unsupported hub price unit")
    return difference(hub["value"], base)


def regional_balance(values, weights):
    if any(values.get(key) is None for key in weights):
        return None
    return sum(values[key] * weight for key, weight in weights.items())


def incremental_requirement(requirement, covered=0.0):
    gap = difference(requirement, covered)
    return None if gap is None else max(0.0, gap)


def volume_rate(bcm, days):
    return None if bcm is None else bcm * 1000 / days


def capacity_test(flow, booked):
    """GWh per gas day, same direction and boundary. Retain both signs of margin."""
    if any(v is not None and (not math.isfinite(v) or v < 0) for v in (flow, booked)):
        raise ValueError("Expected non-negative gross flow and booked capacity")
    return difference(booked, flow), incremental_requirement(flow, booked)


def complete_total(items):
    return sum(items) if items and all(v is not None for v in items) else None


def analyse(raw, obs, markets, periods, daily_flows=None):
    months = delivery_months(periods)
    cutoff = raw["cutoff"]
    prices, balances, capacity, costs = [], [], [], []
    for stamp, title, url, session, publication in PUBLICATIONS:
        if stamp > cutoff or "2027Q1" not in periods:
            continue
        for hub in markets:
            ea, quote = publication[hub]
            prices.append(dict(market=hub, period="2027Q1", kind="published", vintage=stamp,
                               reference=session, source=url, title=title, forecast=ea, quote=quote,
                               gap=difference(ea, quote), unit=MARKETS[hub]))
    for hub in markets:
        for tenor in dict.fromkeys(months + periods):
            values = [obs["ea_" + hub].get(m + "-01") for m in delivery_months([tenor])]
            total = complete_total(values)
            ea = total / len(values) if total is not None else None
            quotes = [q for q in raw["quotes"] if q["market"] == hub and q["period"] == tenor]
            if len(quotes) > 1:
                raise ValueError("Duplicate quote")
            q = quotes[0] if quotes else {}
            quote = q["points"][0][1] if q else None
            prices.append(dict(market=hub, period=tenor, kind="archive", vintage=cutoff,
                               reference=q.get("session"), source=q.get("sid"), title="EA series / direct Argus",
                               forecast=ea, quote=quote, gap=difference(ea, quote), unit=MARKETS[hub]))
    for month in months:
        period = pd.Period(month)
        days = period.days_in_month
        values = {key: s.get(month + "-01") for key, s in obs.items()}
        prior = {key: s.get(str(period - 12) + "-01") for key, s in obs.items()}
        for hub in markets:
            signed = regional_balance(values, BALANCES[hub])
            historic = regional_balance(prior, BALANCES[hub])
            lng = {"NBP": "uk_lng", "ZTP": "be_lng", "THE": "de_lng"}[hub]
            stressed = dict(values)
            if values[lng] is not None:
                stressed[lng] *= 0.9
            reported = (difference(values.get("uk_imports"), values.get("uk_exports")) if hub == "NBP"
                        else values.get("be_from_de_nl") if hub == "ZTP" else None)
            balances.append(dict(market=hub, month=month, boundary=LABELS[hub], unit="bcm/month",
                                 residual=signed, reported=reported, reconciliation=difference(reported, signed),
                                 rate_mcm_d=volume_rate(signed, days), positive_call=incremental_requirement(signed),
                                 previous_year=historic, change_yoy=difference(signed, historic),
                                 lng=values[lng], lng_yoy=difference(values[lng], prior[lng]),
                                 less_lng=regional_balance(stressed, BALANCES[hub]),
                                 terms={key: values[key] for key in BALANCES[hub]}))
        for stamp in pd.date_range(period.start_time, period.end_time, freq="D"):
            day = stamp.date().isoformat()
            def get_capacity(route, indicator):
                v = obs[route + " " + indicator].get(day)
                return None if v is None else v / 1e6
            for route, (use, point, direction) in ROUTES.items():
                if not set(markets).intersection(use):
                    continue
                booked = get_capacity(route, "Firm Booked")
                flow = (daily_flows or {}).get((route, day))
                margin, extra = capacity_test(flow, booked)
                capacity.append(dict(day=day, route=route, direction=direction, unit="GWh/gas day",
                                     booked=booked, available=get_capacity(route, "Firm Available"),
                                     technical=get_capacity(route, "Firm Technical"), flow=flow,
                                     profile="supplied daily forecast", margin=margin, additional=extra))
            if "NBP" in markets:
                booked = complete_total([get_capacity(r, "Firm Booked") for r in ("IUK","BBL")])
                avg = volume_rate(values["uk_imports"], days)
                flow = None if avg is None else avg * 10.8
                margin, extra = capacity_test(flow, booked)
                capacity.append(dict(day=day, route="IUK + BBL", direction="continent to GB", unit="GWh/gas day",
                                     booked=booked, available=None, technical=None, flow=flow,
                                     profile="flat import leg, 10.8 kWh/m3 scenario", margin=margin, additional=extra))
        if "NBP" in markets and "2026-10" <= month <= "2027-09" and cutoff[:10] >= "2026-07-06":
            winter = period.month in (12,1,2)
            costs.append(dict(month=month, route="BBL NL to GB", unit="EUR/MWh", source=BBL,
                              monthly=1.7 if winter else 2.1, day_ahead=2.8 if winter else 4.2,
                              kind="operator reserve price at full use; pipeline capacity only"))
        if "THE" in markets and period.year == 2027 and cutoff[:10] >= "2026-06-01":
            costs.append(dict(month=month, route="German entry", unit="EUR/MWh", source=GERMAN,
                              annual_full_use=7.31 * 1000 / 8760, annual_half_use=7.31 * 1000 / 4380,
                              kind="annual FZK entry booking, 100% and 50% load factors"))
    return dict(prices=prices, balances=balances, capacity=capacity, costs=costs)
