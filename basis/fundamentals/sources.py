"""Archive reads and normalization. Snapshot JSON is the offline replay input."""
from datetime import datetime, timedelta, timezone
from math import isfinite
import re

import pandas as pd
import shooju
from helper_functions_ea import ShoojuTools, check_env
from .catalog import SERIES

def utcnow():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def delivery_months(periods):
    result = set()
    for token in periods:
        if re.fullmatch(r"\d{4}Q[1-4]", token):
            start = pd.Period(token, freq="Q").start_time
            result.update(pd.date_range(start, periods=3, freq="MS").strftime("%Y-%m"))
        elif re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", token):
            result.add(token)
        else:
            raise ValueError(f"Invalid delivery period {token}")
    return sorted(result)


def record(row):
    fields = row.get("fields", {})
    keys = ("unit", "frequency", "country", "description", "source", "source_url", "source_file",
            "source_obj", "lifecycle_stage", "forecast_start_date", "meta.updated_at", "product",
            "pricetype", "timestamp", "contract_obj", "code_id")
    points = row.get("points", pd.Series(dtype=float))
    return {"sid": row["series_id"].split("@")[0], "retrieved_at": utcnow(),
            "metadata": {k: fields[k] for k in keys if k in fields},
            "points": [[d.isoformat(), float(v) if pd.notna(v) and isfinite(v) else None]
                       for d, v in points.items()]}


def direct_quotes(conn, cut, markets, months, periods):
    """Use the Basis extractor's direct Argus product/session/tenor conventions."""
    result = []
    for hub, codes, unit in [("NBP", ("25095","25096"), "p_therm"), ("ZTP", ("11073","11079"), "eur_MWh")]:
        if hub not in markets:
            continue
        for lag in range(8):
            session = (pd.Timestamp(cut).date() - timedelta(days=lag)).isoformat()
            clock = cut if lag == 0 else session + "T23:59:59Z"
            query = "(" + " OR ".join("sid:Argus\\Prices\\" + code + "*" for code in codes) + ")"
            rows = conn.scroll(query + "@asof:" + clock.rstrip("Z"), fields=["*"], df=session,
                               dt=session, max_points=-1, serializer=shooju.pd_series)
            found = {}
            for row in rows:
                f = row["fields"]
                if not row["series_id"].split("@")[0].endswith("\\8") or not len(row.get("points", [])):
                    continue
                code = f.get("code_id")
                kind = "month" if code == codes[0] else "quarter"
                basis_unit = "p/th" if hub == "NBP" else "Eur/MWh"
                if (code not in codes or f.get("source") != "Argus" or f.get("unit") != unit
                        or f.get("product") != f"Natural gas {hub}-TTF {basis_unit} basis {kind}"
                        or f.get("timestamp") != "London close" or f.get("pricetype") != "midpoint"):
                    continue
                c = f["contract_obj"]
                y, p = int(c["forward_year"]), int(c["forward_period"])
                tenor = f"{y}-{p:02d}" if kind == "month" else f"{y}Q{p}"
                if tenor not in set(months) | set(periods):
                    continue
                raw = record(row)
                if len(raw["points"]) != 1 or raw["points"][0][0][:10] != session or tenor in found:
                    raise ValueError(f"Ambiguous {hub} quote for {tenor}")
                if raw["points"][0][1] is not None:
                    found[tenor] = dict(raw, market=hub, period=tenor, session=session, cutoff=clock)
            if found:
                result.extend(found.values())
                break
    return result


def collect(as_of, markets, periods):
    start = utcnow()
    if as_of > start[:10]:
        raise ValueError("Future as-of")
    cut = min(start[:19], as_of + "T23:59:59") + "Z"
    months = delivery_months(periods)
    first, last = pd.Period(months[0]), pd.Period(months[-1])
    windows = {"month": (str((first - 12).start_time.date()), str(last.end_time.date())),
               "delivery": (str(first.start_time.date()), str(last.end_time.date())),
               "recent": (str((pd.Timestamp(as_of) - pd.Timedelta(days=14)).date()), as_of)}
    check_env()
    conn = ShoojuTools(silence_alerts=True).sj
    raw = []
    for window, (begin, end) in windows.items():
        specs = [s for s in SERIES if s.window == window and set(s.markets).intersection(markets)]
        if not specs:
            continue
        query = "sid=(" + ",".join(f'"{s.sid}"' for s in specs) + ")"
        for row in conn.scroll(query + "@asof:" + cut[:-1], fields=["*", "meta.updated_at"],
                               df=begin, dt=end, max_points=-1, serializer=shooju.pd_series):
            raw.append(record(row))
    return {"schema": 1, "cutoff": cut, "retrieval_started": start, "windows": windows,
            "markets": markets, "periods": periods, "series": raw,
            "quotes": direct_quotes(conn, cut, markets, months, periods)}


def normalize(snapshot, markets, months):
    """Return one dated series per semantic key. Invalid metadata never feeds a balance."""
    by_sid = {r["sid"].lower(): r for r in snapshot["series"]}
    if len(by_sid) != len(snapshot["series"]):
        raise ValueError("Duplicate raw series")
    obs, metadata = {}, {}
    for s in SERIES:
        if not set(markets).intersection(s.markets):
            continue
        row = by_sid.get(s.sid.lower(), {})
        f = row.get("metadata", {})
        state = "accepted"
        values = {}
        if not row:
            state = "series absent from archive"
        elif (str(f.get("unit")).lower() != s.unit.lower()
              or f.get("frequency") != ("monthly" if s.window == "month" else "daily")):
            state = "unit or frequency mismatch"
        elif s.indicator and (f.get("source") != "ENTSOG" or any(
                f.get("source_obj", {}).get(k) != v for k, v in
                zip(("operatorkey","pointlabel","directionkey","indicator"), s.sid.split("\\")[-4:]))):
            state = "operator, point, indicator or direction mismatch"
        else:
            begin, end = snapshot["windows"][s.window]
            for stamp, value in row["points"]:
                day = pd.Timestamp(stamp)
                key = day.date().isoformat()
                if (day.tz is not None or day != day.normalize() or not begin <= key <= end
                        or (s.window == "month" and day.day != 1) or key in values):
                    raise ValueError(f"Invalid or duplicate date on {s.name}: {stamp}")
                if value is not None and (not isfinite(value) or (s.indicator and value < 0)):
                    raise ValueError(f"Invalid quantity on {s.name}")
                values[key] = value
            if not any(v is not None for v in values.values()):
                state = "no observations in window"
        obs[s.name] = values
        metadata[s.name] = {"sid": row.get("sid", s.sid), "status": state, "source": f.get("source"),
                            "unit": s.unit, "window": s.window, "retrieved_at": row.get("retrieved_at"),
                            "vintage": snapshot["cutoff"], "forecast_start": f.get("forecast_start_date"),
                            "definition": f.get("description"), "latest_date": max(values, default=None)}
    return obs, metadata
