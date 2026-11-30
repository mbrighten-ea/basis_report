"""Compact report and technical review, both using the calculated study rows."""
from html import escape
from statistics import mean
import json
import pandas as pd
import plotly.graph_objects as go
from plotly.offline import get_plotlyjs
from .catalog import LABELS, MARKETS, ROUTES, NOV, OCT, IUK
from .calculations import complete_total, difference


def fmt(value):
    return "—" if value is None else f"{value:.3g}"


def table(headers, rows):
    def cells(tag, row):
        return "<tr>" + "".join(f"<{tag}>{escape(str(v))}</{tag}>" for v in row) + "</tr>"
    return '<div class="scroll"><table><thead>' + cells("th", headers) + "</thead><tbody>" + "".join(
        cells("td", row) for row in rows) + "</tbody></table></div>"


def study_notes(result, obs):
    balances, daily = result["balances"], result["capacity"]
    notes = {}
    for hub in dict.fromkeys(b["market"] for b in balances):
        rows = [b for b in balances if b["market"] == hub]
        focus = [r for r in rows if r["month"][-2:] in ("01","02")] or rows[:2]
        if hub == "NBP":
            details = []
            for r in focus:
                cap = [d for d in daily if d["route"] == "IUK + BBL" and d["day"].startswith(r["month"])]
                margins = [d["margin"] for d in cap if d["margin"] is not None]
                if len(margins) == len(cap) and margins:
                    details.append(f"{r['month']} {fmt(min(margins))} GWh/d")
            msg = "Minimum daily booked margin under flat monthly imports: " + (", ".join(details) or "unavailable")
            notes[hub] = msg + ". A positive margin supports the case for limited extra capacity on average. Daily peaks, route allocation and shipper rights can still raise the cost of imports."
        elif hub == "ZTP":
            parts = [f"{r['month']} {fmt(r['residual'])}" for r in focus]
            notes[hub] = ("The H-gas balance requires net imports from Germany and the Netherlands at "
                          + ", ".join(parts) + " bcm/month (negative means exports). Reduced onward deliveries can absorb an LNG shortfall. A larger UK pull tightens Belgium if other supply is fixed.")
        else:
            parts = [f"{r['month']} {fmt(r['residual'])}" for r in focus]
            notes[hub] = ("After domestic production and LNG, German demand left for pipelines and storage is "
                          + ", ".join(parts) + " bcm/month. This supports competition for imports. Pipeline headroom and the unknown withdrawal rate on cold days limit the evidence for the size of a premium.")
    return notes


def figures(result):
    figs = []
    balances = result["balances"]
    fig = go.Figure()
    for hub in dict.fromkeys(b["market"] for b in balances):
        rows = [r for r in balances if r["market"] == hub]
        if any(r["residual"] is not None for r in rows):
            fig.add_bar(name=LABELS[hub], x=[r["month"] for r in rows], y=[r["residual"] for r in rows],
                        customdata=[[r["less_lng"]] for r in rows],
                        hovertemplate="%{x}: %{y:.3g} bcm<br>10% less LNG: %{customdata[0]:.3g} bcm<extra>%{fullData.name}</extra>")
    if fig.data:
        figs.append(("Monthly call on other supply", "bcm/month", fig))
    fig = go.Figure()
    rows = result["capacity"]
    if any(r["route"] == "IUK + BBL" for r in rows):
        uk = [r for r in rows if r["route"] == "IUK + BBL"]
        for col, label, dash in [("booked","IUK + BBL booked","solid"),("flow","UK imports, flat profile","dash")]:
            if any(r[col] is not None for r in uk):
                fig.add_scatter(name=label, x=[r["day"] for r in uk], y=[r[col] for r in uk],
                                mode="lines", line=dict(dash=dash,shape="hv"))
    if fig.data:
        figs.append(("UK import requirement against aggregate bookings", "GWh/gas day", fig))
    fig = go.Figure()
    for route in ("BE-DE","NL-DE","BE-NL"):
        sub = [r for r in rows if r["route"] == route]
        if any(r["available"] is not None for r in sub):
            fig.add_scatter(name=ROUTES[route][2], x=[r["day"] for r in sub], y=[r["available"] for r in sub],
                            customdata=[[r["booked"],r["technical"]] for r in sub], mode="lines", line_shape="hv",
                            hovertemplate="%{x}<br>Available %{y:.3g}<br>Booked %{customdata[0]:.3g}<br>Technical %{customdata[1]:.3g} GWh/d<extra>%{fullData.name}</extra>")
    if fig.data:
        figs.append(("Firm capacity offered on selected continental exits", "GWh/gas day", fig))
    return figs


def write_reports(folder, raw, obs, result, markets, periods):
    notes = study_notes(result, obs)
    prices = result["prices"]
    pubs = [p for p in prices if p["kind"] == "published"]
    latest = [p for p in pubs if p["vintage"] == max(x["vintage"] for x in pubs)] if pubs else []
    title = "Northwest European gas basis"
    subtitle = f"{', '.join(periods)} · Shooju archive cutoff {raw['cutoff']}"
    headers = ["Spread", "Tenor", "Unit", "EA", "Market", "EA − market", "Quote reference"]
    def price_rows(rows):
        return [[p["market"]+"–TTF",p["period"],p["unit"],fmt(p["forecast"]),fmt(p["quote"]),fmt(p["gap"]),
                 p["reference"] or ("publication reference" if p["kind"]=="published" else "—")] for p in rows]
    comparison = table(headers, price_rows(latest or [p for p in prices if p["period"] in periods]))
    html = [f"<h1>{title}</h1><p>{escape(subtitle)}</p>",
            f"<h2>{'Published outlook · '+latest[0]['vintage'][:10] if latest else 'Archive comparison'}</h2>",
            comparison]
    if latest:
        html.append(f'<a href="{latest[0]["source"]}">{escape(latest[0]["title"])}</a>')
    html += ["<h2>What the physical evidence supports</h2><ul>" + "".join(
        f"<li><b>{hub}–TTF.</b> {escape(message)}</li>" for hub,message in notes.items()) + "</ul>"]
    next_check = ("Match daily gross IUK and BBL import forecasts to firm rights by route on January and February peak days."
                  if "NBP" in markets else "Match daily gross import requirements to booked rights and the marginal route cost on peak gas days.")
    html.append("<p><b>Next check.</b> " + next_check + "</p>")
    for i, (label, unit, fig) in enumerate(figures(result)):
        fig.update_layout(template="plotly_white", colorway=["#AC0B3D","#50729F","#397952"],
                          height=300, margin=dict(l=60,r=16,t=12,b=44), yaxis_title=unit,
                          legend=dict(orientation="h", y=1.02, yanchor="bottom"), hovermode="x unified")
        html += [f"<h2>{label}</h2>", fig.to_html(full_html=False, include_plotlyjs=False, div_id=f"figure-{i}",
                                                  config={"displaylogo":False,"responsive":True})]
    costs = result["costs"]
    if costs:
        rows = [[c["month"],c["route"],fmt(c.get("monthly")),fmt(c.get("day_ahead")),
                 fmt(c.get("annual_full_use")),fmt(c.get("annual_half_use"))] for c in costs]
        html += ["<h2>Cost of additional capacity</h2>",table(["Month","Leg · EUR/MWh","Monthly","Day-ahead",
                "Annual · full use","Annual · half use"],rows),
                "<p>BBL reserve prices exclude commodity and adjacent network charges. German entry costs spread an annual booking over the assumed use. Existing rights still carry opportunity cost. Auction premiums and the all-in marginal route remain unresolved.</p>"]
    html += ["<details><summary>Monthly forecasts, market sessions and publication vintages</summary>",
             "<p>Archive rows use EA monthly series and direct Argus midpoint quotes when available. A quarterly EA archive value averages three complete months. Published rows preserve the outlook’s original market comparison.</p>"]
    for vintage in sorted({p["vintage"] for p in prices}):
        for kind in ("published","archive","supplied"):
            group=[p for p in prices if p["vintage"]==vintage and p["kind"]==kind]
            if group:
                html += [f"<h3>{escape(kind)} · {escape(vintage)}</h3>",table(headers,price_rows(group))]
    html += ["</details>","<p>Forecast LNG sendout does not establish contractual firmness. Monthly balances cannot establish daily congestion, storage deliverability or a unique basis price.</p>",
             '<footer><a href="review.md">Technical review</a> · <a href="metrics.json">Calculations</a> · <a href="sources.json">Source register</a> · <a href="manifest.json">Run manifest</a></footer>']
    (folder/"report.html").write_text("""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Northwest European gas basis</title><style>
body{max-width:1050px;margin:24px auto;padding:0 20px;font:16px/1.45 system-ui;color:#142537}h1{font-size:1.8rem;margin:0}h2{font-size:1.2rem;margin:22px 0 8px}h3,summary{font-size:1rem}li{margin:.4em 0}a{color:#931238}table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}th,td{padding:5px 10px;border-bottom:1px solid #d1d9df;text-align:right}th:first-child,td:first-child{text-align:left}th{background:#f3f5f6}.scroll{overflow:auto}summary{cursor:pointer}footer,details{margin-top:18px}</style><script>"""
        + get_plotlyjs()+"</script><main>"+"\n".join(html)+"</main></html>",encoding="utf8")

    md=[f"# {title}",subtitle,"## Decision",*notes.values(),"**Next check.** "+next_check,
        "## Method and counterevidence",
        "NBP and ZTP reconstruct the established Basis workbook boundaries. One demand total enters each equation. Positive net imports raise the call on the residual corridor. Positive storage withdrawal supplies demand. UK excludes small Irish imports and Isle of Man exports. Belgian H-gas DE/NL remains combined, with Dutch L-gas and the two French legs separately identified. The German partial balance still includes the call on Norwegian gas, other pipelines and storage. Never add these three residuals together.",
        "The monthly signed requirement is the weighted sum of the inputs below. Positive call = max(requirement, 0). German domestic production and LNG are deducted once. National pipeline exports and regional LNG imports are context only. On the Belgian boundary a larger UK offtake increases its residual one for one, all else fixed.",
        "Monthly EA archive values and historical published forecasts have separate identities. Only like tenors and units enter forecast minus market. Direct quarter assessments are used where available. Exchange outrights supplied by file must share the settlement session and delivery tenor. GBP per EUR × 2.93071 converts EUR/MWh into p/th. A missing leg propagates. Direct Argus uses the latest session with any requested quote in an eight-calendar-day window. No March ZTP interpolation.",
        "Delivery months are calendar months. Daily records use provider-labelled gas-day start dates, not a UTC hourly resampling. Capacity in kWh/day ÷ 1,000,000 gives GWh/day. The flat UK scenario uses the separate monthly continental import leg × 1,000 ÷ gas days × 10.8 kWh/m³. This illustrative calorific value and flat shape are analyst scenarios. Monthly netting can conceal simultaneous counterflows. A 23/25-hour gas day retains the source daily quantity. No conversion to hourly rights.",
        "Firm margin = booked minus gross forecast on the identical route, direction and day. Additional need = max(−margin, 0). For IUK + BBL only, the flat screen assumes transferable routing across the two pipe exits at Bacton and omits upstream and UK network restrictions. An aggregate surplus cannot prove that a shipper holds usable rights. Available and technical are independently published indicators. A zero offered product alone cannot establish congestion.",
        "Storage stocks measure inventory. A daily net withdrawal is observed usage, not sustainable peak deliverability. Injection requirements need a dated target, capacity and trajectory. German and Dutch Norwegian receipts can have combined forward coverage. No arbitrary German allocation. Troll maintenance is individual asset context and is never deducted from already net supply.",
        "The November publication assumes January imports slightly exceed firm bookings, February fits, and Belgian onward deliveries fall. The October UK LNG firmness statement remains a published assumption. The November German winter regas charge of about EUR 2/MWh is EA's estimate, separate from the published German pipeline entry charge. No verified route-complete auction clearing costs, contractual cargo firmness or storage withdrawal curve. A newer archive screen cannot validate an earlier desk forecast's exact inputs." if any(p["source"]==NOV for p in pubs) else "Contractual firmness, peak-day transport rights and storage deliverability require separate evidence.",
        "## Monthly calculation evidence"]
    for b in result["balances"]:
        terms=" ".join(f"{k}={fmt(v)}" for k,v in b["terms"].items())
        md.append(f"- {b['month']} {b['boundary']} = {fmt(b['residual'])} bcm, {fmt(b['rate_mcm_d'])} mcm/d. Reported less reconstructed {fmt(b['reconciliation'])} bcm. Prior-year change {fmt(b['change_yoy'])} bcm. LNG sendout change {fmt(b['lng_yoy'])} bcm. With 10% lower LNG and fixed other terms: {fmt(b['less_lng'])} bcm. Inputs: {terms}.")
    md += ["## Directional capacity and historical context"]
    for k in ["de_inventory","nl_inventory","de_draw","be_lng_stock"]+[r+" Physical Flow" for r in ROUTES]:
        dated=[(d,v) for d,v in obs.get(k,{}).items() if v is not None]
        if dated:
            d,v=max(dated)
            md.append(f"- {k}, {d}: {fmt(v)} {'kWh/gas day' if 'Flow' in k else 'mcm'} (reported observation).")
    for mon in sorted({b["month"] for b in result["balances"]}):
        cap=[r for r in result["capacity"] if r["day"].startswith(mon) and r["route"]=="IUK + BBL"]
        if cap:
            d=cap[0]
            md.append(f"- {d['day']} IUK + BBL flat-flow illustration. {fmt(d['booked'])} booked − {fmt(d['flow'])} indicative imports = {fmt(d['margin'])} GWh/day margin. Additional requirement {fmt(d['additional'])} GWh/day.")
    md += ["## Prices and sources","|Kind / vintage|Contract|EA|Market|EA less market|Unit|Reference date|",
           "|---|---|---:|---:|---:|---|---|"]
    for p in prices:
        md.append(f"|{p['kind']} {p['vintage'][:10]}|{p['market']}–TTF {p['period']}|{fmt(p['forecast'])}|{fmt(p['quote'])}|{fmt(p['gap'])}|{p['unit']}|{p['reference'] or 'unspecified'}|")
    if pubs:
        md += [f"- [{p['title']}]({p['source']}), {p['vintage'][:10]}, EA European Basis." for p in {p['source']:p for p in pubs}.values()]
    for c in {r["route"]:r for r in costs}.values():
        md.append(f"- [{c['route']}]({c['source']}), {c['kind']}.")
    md += ["German annual full-use illustration = 7.31 EUR per kWh/h/year × 1,000 ÷ 8,760 hours. At 50% use divide by 4,380. BBL’s operator reserve price is an incremental capacity component only. Neither is a price target. See monthly cost rows in metrics.json.",
           f"[IUK commodity methodology]({IUK}) additionally requires BELPEX power and NBP day-ahead inputs. The clearing premium and other networks' fees are separate.",
           "## Reproduction and coverage",
           "Replay the raw snapshot with the documented module command. The manifest pins the code, scope and SHA-256 of every companion. sources.json carries exact SIDs, metadata validation, forecast boundaries, timestamps and coverage. observations.csv contains standardized accepted source quantities. snapshot.json contains selected raw archive fields and unmodified dated values. metrics.json contains the resulting balance terms, price references, costs and every gas-day capacity comparison. The archive cutoff is a stored-state query retrieved later, not proof of original public release time. Missing entries remain null. Data and reports are local licensed run evidence.",
           "The next milestone after review is improved coverage of marginal sourcing and economic interpretation."]
    (folder/"review.md").write_text("\n\n".join(md[:md.index("|Kind / vintage|Contract|EA|Market|EA less market|Unit|Reference date|")])+"\n\n"+"\n".join(md[md.index("|Kind / vintage|Contract|EA|Market|EA less market|Unit|Reference date|"):])+"\n",encoding="utf8")
