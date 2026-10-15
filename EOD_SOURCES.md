# Minimal EOD extractor

Read-only source audit completed 15 October 2026 before implementation. The
existing `extract_basis.py`, README, launcher and workbooks were left unchanged.
No packages, external repository scripts, dashboards or Shooju records were changed.

Run from `report_data` with the workspace interpreter:

```powershell
$env:PYTHONDONTWRITEBYTECODE = '1'
& 'C:\Users\martell.brighten\Documents\repos\.envs\env1.0\python.exe' extract_eod.py 2026-10-14 --output .agent/eod-example.json
```

Use a new filename on every run. This writes compact JSON plus
`.agent/eod-example.snapshot.json`, containing full-precision retrieved points,
metadata, exact archive cutoff, errors and extraction timestamp. Outputs must
resolve inside this repository. `.agent/` is already ignored by Git. Other output
directories are allowed inside the repository but are not automatically ignored.

`--trade-date YYYY-MM-DD` selects the exact market session, for example the last
session before a weekend report. There is no automatic weekend/holiday fallback.
`--as-of 2026-10-14T23:59:59+01:00` sets an explicit information cutoff. The default
is London end of report day, capped at extraction time. Shooju receives UTC.
The settlement exchange publication clock is not confirmed: run after ingestion;
absence of the exact requested trade-date front-month settlement returns exit 1,
while retaining physical evidence and quality flags. Optional gaps do not fail
unrelated sections. Argument/configuration errors return exit 2.

Replay without credentials or network:

```powershell
& 'C:\Users\martell.brighten\Documents\repos\.envs\env1.0\python.exe' extract_eod.py 2026-10-14 --replay .agent/eod-example.snapshot.json --output .agent/eod-replay.json
& 'C:\Users\martell.brighten\Documents\repos\.envs\env1.0\python.exe' -m unittest test_eod -v
```

## Confirmed mappings and limitations

Prefixes below are literal Shooju SID prefixes:

- **E**: `teams\natural_gas\EUR\`
- **D**: `teams\natural_gas\EU_dashboard\`
- **Q**: `teams\ea_qa\paper_balance\ttf\`
- **P**: `cme\daily\settlements\TTF Dutch Ttf Natural Gas Calendar Month Futures\`

| Dataset | Confirmed mapping | Treatment / audit result |
| --- | --- | --- |
| TTF settlements | P + `YYYY-MM-01\SETT` | CME, EUR per MWh; contract metadata, expiration and currency validated. Workbook `F.futcurv` family is `TTF Dutch TTF Natural Gas Calendar Month Futures\SETT`. Fixed-contract CME and Databento mirror values agreed for the tested November contract. |
| Alternative price source | `eex\settlement_prices\TTF\Month_1`, `Month_2`, `Quarter_1`, `Season_1`, etc. | Settlement-labelled rolling tenors, no contract identity metadata; no observations in September–October 2026; last update 2022. Not a viable current alternative. No current conflicting settlement provider found in the inspected mappings. CME is the usable workbook-established source, not a claim that it is the EOD desk's approved benchmark. |
| Inventory | E + `EA_Europe_storage_underground_stock_level_mcm` | mcm, daily GIE/MND/EA actuals; latest archived 12 October at 14 October cutoff. Source-defined Europe; EU+UK membership continuity not established. |
| Fill | E + `EA_Europe_storage_underground_percentage_full` | pct; no recent observations. Kept null, not recomputed with unverified capacity coverage. |
| Storage flows | D + `eu_storage_withdrawals_actual` | mcm per labelled daily period, ENTSOG/EA. Negative values observed; exact sign/netting definition remains unverified. Raw labelled series and comparisons only; never combined with GIE inventories. |
| Norwegian imports | D + `norwegian_imports_actual` | mcm per daily period, Gassco/EA; latest archived 13 October. Preferred to intraday nominations or monthly balance forecasts. |
| LNG actuals | D + `LNG_sendout_actual` | mcm, daily, national-source aggregate; no recent points in the tested archive. No fabricated daily aggregate or forecast deviation. |
| LNG alternatives | E + `Total_Europe_aggregated_lng_sendout`, `NW_EU_aggregated_lng_sendout` | GWh per day; no recent points. NW EU metadata lists BE/FR/GB/NL, excluding Germany. Capacity aliases are not sendout. |
| Weather | D + `NWE_HDD` | daily degree-days, source unit C; seven-day future mean with dates. Feed timestamp August 2026, explicitly stale. Previous-trading-day alias matches values but has no verified model-run identity; no revision or normal deviation calculated. |
| QA CTA estimate | Q + `speculative_length\cta` | `number_of` (lots); client description explicitly says **net estimated** CTA position. Daily model output, not reported holdings. |
| QA discretionary estimate | Q + `speculative_length\discretionary` | lots; treated as an EA calculated position, not independently verified reported market positions. Latest observation 9 October in tested archive; flagged stale. |
| QA crowdedness | Q + `crowdedness\crowdedness` | source unit pct, description percentile rank, observed values around 0–1; preserved without rescaling because scale is unverified. |
| EA monthly supply/demand | E + `EU_balance\europe_total_supply`, `europe_total_demand` | monthly bcm, six-month archived snapshot. Approval status explicitly unverified. |
| EA monthly LNG | E + `EU_balance\europe_lng_imports` | monthly bcm; not directly compared with unmatched daily sendout. |
| EA storage call/carryout | E + `EU_balance\europe_total_call_on_storage`, `europe_total_storage_level` | monthly bcm; end-of-labelled-month inventories, explicit next October/March carryout. In tested vintage, storage call equals demand less supply; sign is positive call on storage. |
| EA TTF forecast | `teams\natural_gas\price\TTF` | monthly EUR/MWh; difference only against the same front delivery month and only in forecast range. |

The JSON compresses SID prefixes as `e:`, `d:`, `q:` and `p:`; expand using
`sources.sid_prefixes`. Uncompressed SIDs and full returned metadata remain in
the snapshot. Source units and lifecycle states are shared once per metric.
Forecast start dates and retained `api_obj.snap_uuid` identifiers are included
where returned. Six-month forecast arrays share the labelled month axis.

## Calculation and archive decisions

- Price changes use the previous and fifth previous **observed CME settlement
  sessions**, taking the union across the selected fixed delivery contracts.
  Missing quotes in one contract do not shift its comparison session. This is
  feed-based session discovery, not an independently verified exchange calendar;
  a whole-feed missing session cannot be detected. No arbitrary calendar-day
  subtraction or rolling-SID price difference is used.
- Front selection starts with the next delivery month and checks expiration.
  Expiry-day final settlements remain eligible; subsequent sessions move to
  the next month, comparing that new contract with its own earlier prices.
- Retrieve only nearby months (including a spare for expiry), next complete
  quarter and next two complete April/October gas seasons. Quarter/season values
  are delivery-day-weighted **monthly strips**, not direct exchange quotes.
  Any missing constituent makes the strip null. M1 minus M2 is the selected
  curve spread. This is a bounded strip request, not the full forward curve.
- Physical averages require all seven labelled calendar days; week-on-week
  changes compare the immediately preceding non-overlapping seven-day window.
  All dates are printed. Inventory `change1` is a stock change, not measured
  injection. No zeros replace missing values. Snapshot points retain precision;
  final JSON values round to four decimals.
- Actual physical observations more than two calendar days old are stale;
  QA observations more than four days old are stale. These are operational
  tolerances, not inferred publication calendars. Source `date_to_max=-1d`
  marks report-day physical observations not yet due, separately from gaps.
- Shooju timestamped `@asof` archives returned different forecast values and
  QA snapshot IDs at September/October cutoffs; no latest-data fallback exists.
  **`meta.updated_at` remained today's catalogue timestamp at older cutoffs.**
  It is never used as forecast vintage, positioning release date or evidence of
  original publication. Archived points and snapshot IDs are evidence of retained
  history, not proof of unlimited retention or exact original desk availability.
  Replay preserves the extracted evidence if the archive later changes.
- No approved model-vintage registry or publication/release dates were found.
  Current and previous approved Thursday vintages cannot be established from
  ingestion timestamps. Revisions are null on every day until this is resolved;
  no weekday rule, arbitrary prior Thursday, or guessed approval is used.
- No verified aggregate pipeline-supply mapping, consistent EU+UK historical
  boundary, HDD normal or comparable forecast runs was established. Pipeline
  revisions, y/y and five-year comparisons remain unavailable. This is a useful
  partial daily core, not complete coverage of every requested dataset.

## Existing evidence and later event investigations

Local workbook XML was inspected without opening/saving Excel: Basis master,
EU Gas Balances and Northwest Europe Balance copies, together with the existing
UK/Belgian mappings documented in README. Existing Basis helpers use pandas,
python-dotenv and Shooju, archive metadata and points at a common cutoff, sum
monthly bcm, average monthly basis prices equally and reconcile UK/Belgian
physical residuals. JSON uses nulls and compact source references. No Basis
refactor was needed: EOD needs explicit metadata selection, date windows and
saved raw evidence that differ from its quarterly helper.

Shooju `scroll(..., max_points=0, fields=['*'])` and `get_series` were used for
discovery. Prefix queries such as `sid:teams\ea_qa\paper_balance\ttf*`, exact
quoted SIDs and contract metadata filters were tested. Leading wildcard probes
did not find the QA path; the missing `teams\` prefix was resolved by full-text
discovery. Production extraction uses exact IDs only.

The source metadata points to `E:\2. Research - Gas\2. Spreadsheets\...` and
`\\ea-server1\teamshare\...`. The E: source directory is unavailable here;
external Python dashboards were not located through the available repository
evidence, and no sibling repositories were scanned or executed. These remain
discovery limits, not a claim that all desk dashboards have been audited.

Available sources for later investigation (not automatically extracted):

- Basis workbook: `teams\natural_gas\price\THE-TTF`, `PEG-TTF`, `PSV-TTF`,
  `PVB-TTF`, `AVTP-TTF`, NBP/TTF and ZTP/TTF forecast mappings. These are EA
  forecasts, not demonstrated spot hub spreads. Argus rolling month/quarter
  quote mappings and historical contract identities are documented in README.
- National storage catalogue: E + `DE_storage_underground_stock_capacity`,
  GIE AGSI `ByFacility` series; geography/capacity matching still required.
- Gassco: `gassco\Sum_Exit_Nominations_NCS` (one daily-labelled point despite
  intraday metadata), terminal series and `past_events` capacity series.
  Nomination totals are not silently equated with daily actual import totals.
- Field production: E + `NO\TROLL`, `NO\OSEBERG` and field-level monthly model
  mappings; do not infer daily field flows or current outages from production.
- LNG: D + national `de_lng_sendout_actual`, `uk_lng_sendout_actual`, etc.;
  matching country availability and definitions must be checked before summing.
- QA: strategy-level `actual_position`, `lots`, `flow_to_trade`, `flipping_level`
  and `delta_fp` series; `actual_position` is a strategy position, not proof of
  market holdings. `Discretionary_Futures`/`Discretionary_Options` lack sufficient
  metadata. `teams\ea_qa\quant_options\ttf_total_market_gamma_calls` exists but
  description/unit conflict (EUR/MWh versus `lots_usd`), so gamma is excluded.

## Validation / restart

Historical live reads: report/trade date 14 October 2026, London end-of-day
cutoff (`2026-10-14T22:59:59Z`). November settlement 87.138, previous session
87.223, fifth prior session (7 October) 78.080: changes -0.085 and +9.058 EUR/MWh.
Offline tests cover expiry, fixed-contract history, missing constituent/session,
zero versus missing, complete physical windows, provenance dates and replay.
Existing `.agent/validate_json.py` is the Basis live validation entry point.
It passed unchanged, including readable/JSON output, both archived vintages,
balance reconciliation, contributions, price differences and missing inputs.
The six EOD offline tests and live historical extraction/replay passed. Final
example: `.agent/eod-verified.json` (8,149 bytes), with adjacent raw snapshot.
Basis script SHA-256 remained
`F1EC6C33374E877EBBB18C748B3C36967819DB5BA6461C3AE59361C7B49B8EF8`.

Task branch: `feature/ttf-eod-extractor`. Initial branch was unborn with unrelated
Basis files already staged and further unstaged edits. Preserve that index/work
tree; do not include them in an EOD commit. No remote publication was authorised.
Git author identity was found in norway-gas-routing's local Git configuration
and reused through command-scoped settings for the isolated EOD commit. No Git
configuration or external repository was changed. Commit scope is limited to
`extract_eod.py`, `test_eod.py` and this source audit.
