# Basis report

Run from the repository root using `run.ps1 basis` or `python -m basis`
with the approved workspace interpreter. See [repository usage](../README.md).

Double-click `launch_basis.cmd` in the repository root to collect data and save
the JSON, HTML and CSV companions. It prompts for the delivery quarter (for example `2027Q1`),
an as-of date (Enter uses today's London date), and an optional previous
comparison date (Enter selects the previous reporting cycle automatically). The console stays open so you can
read the summary, output path or errors. It uses the same credentials,
calculations and `outputs/basis/` destination as the existing command.

For a noninteractive run, pass the existing extractor arguments. Put
`--no-pause` first when running without a final keypress:

```powershell
.\launch_basis.cmd --no-pause 2027Q1 --as-of 2026-10-19 --previous-as-of 2026-09-16
.\launch_basis.cmd --no-pause --help
```

## Basis extractor

One read-only Python script for NBP–TTF and ZTP–TTF. Uses the installed Shooju
client, pandas and python-dotenv, with the existing Plotly installation for HTML
charts. No package installation, Shooju writes or raw Basis observation snapshots.

Every scrape saves three files with the same timestamped stem directly in
`outputs/basis/`: JSON for agent/data use, a self-contained HTML report and a
UTF-8 CSV table companion that opens in Excel. The HTML leads with the largest
quarterly revisions, then pairs related tables and interactive charts in two
columns (stacked on narrow screens). Item names appear above each table. Standard
columns are SID, tenor, value, previous, revision and y/y; model validation,
coefficients and balance contributions use formats suited to their data. There
is no m/m column. Blank CSV cells and HTML dashes preserve unavailable values.

HTML and CSV use the same table definitions and the saved JSON calculation;
rendering performs no source retrieval or model calculation. Forecast cutoffs
remain separate from Argus assessment sessions, direct quarter quotes remain
direct quotes, and synthetic exchange spreads remain supplementary. Plotly.js
is embedded once, so the HTML needs no internet connection. Chart controls show
values, revisions or y/y; hover, zoom, pan, reset and legend toggling are available.
Balance checks and coefficients remain tables where a chart would add little.

The existing `--json` option still prints only JSON to stdout while saving all
three companions. `--output` selects the JSON filename; HTML/CSV share its stem.
Existing files are not overwritten, including orphan HTML/CSV companions. The
previous-vintage discovery still searches JSON files nonrecursively.

To generate missing companions for an existing report without another scrape:

```powershell
& 'C:\Users\martell.brighten\Documents\repos\.envs\env1.0\python.exe' -B report_outputs.py basis -m basis.report outputs/basis/basis-2027Q1-2026-11-10_2026-11-10_16-00.json
```

That command requires both companion filenames to be absent. HTML verification
checks table/CSV equivalence, figure specifications, numbers, IDs and local links
directly; it does not launch a browser. Final rendered visual acceptance belongs
to the analyst.

The 10 November companions for the retained `16-00` JSON contain 55 tables and
16 interactive figures. All 49 Basis tests, 10 shared output-helper checks and
the focused EOD replay/output-boundary check passed. Direct saved-file checks
confirmed matching HTML/CSV tables, chart data, local links and missing values;
the source JSON was not changed or refreshed.

Run from this repository in PowerShell:

```powershell
$env:PYTHONDONTWRITEBYTECODE = '1'
& 'C:\Users\martell.brighten\Documents\repos\.envs\env1.0\python.exe' -m basis 2027Q1 --as-of 2026-10-12 --previous-as-of 2026-09-16
```

Credentials use the existing `SHOOJU_SERVER`, `SHOOJU_USER`, `SHOOJU_KEY`
environment variables, optionally loaded from this repository's `.env` or the
user's home `.env`. Credentials are never printed. Other repositories' code is
not imported or executed.

The previous date is an optional override. Without it, the extractor selects the
latest valid retained Basis report cutoff before the current reporting month,
then re-reads the requested delivery periods from Shooju at that exact timestamp.
This also works when the delivery quarter rolls. If no report is available, it
tries the latest common reported timestamp for both forecast series within the
preceding 370 days. If neither source supplies a vintage, previous values and
revisions remain null with an explicit limitation. No report date is invented.
Historical explicit dates default to **23:59:59 UTC**.
Today's cutoff is capped at the UTC extraction start, frozen before all reads;
the JSON `asof` fields show the actual query cutoffs and `extraction_started_at`
records the run start. The historical comparison and earlier market sessions
retain their requested cutoff. An explicit earlier clock is preserved. Add
`--cutoff-time 00:00:00` to match the workbooks' date-only forecast archive queries.
Do not mix midnight and end-of-day when comparing snapshots. Market quotes
use the latest available quote session on or before each input date, searching
back at most 31 calendar days. NBP uses the latest complete NBP/TTF monthly strip
with FX on that same date; ZTP uses its latest available quote session and keeps
unquoted tenors unavailable. JSON source fields identify each hub's current and
previous quote dates and archive cutoffs, separately from the forecast as-of.

Each variable prints January–March and the quarter, absolute y/y changes,
previous-vintage values and revisions in its own units. Monthly volume totals
are summed; monthly basis values use an equal-month arithmetic mean. All three
months must exist for an aggregate. Missing data remain `n/a`; zero is valid.
Y/y compares delivery periods at the current cutoff, including any revisions
to the previous year's observations. It is not a forecast-versus-forecast y/y
comparison. Nonzero exit status signals retrieval or metadata validation failures.

## Confirmed series

All flow IDs below start with `teams\natural_gas\EUR\`; all are monthly bcm.

| Variable | ID suffix | Treatment |
| --- | --- | --- |
| UK LNG sendout | `GB_LNG_sendout` | Sum |
| UK continental imports | `GB_continental_imports` | Sum, positive imports |
| UK continental exports | `GB_continental_exports` | Sum, positive exports |
| Norwegian deliveries to UK | `NO\gassco_UK` | Sum |
| Total Norwegian pipeline exports | `NO\gassco_total` | Sum; national context only |
| Belgian LNG sendout | `BE_LNG_sendout` | Sum |
| Belgian exports to Germany/Netherlands | `BE_DE-NL_exports` | Sum; negate stored negative exports for display |
| Norwegian deliveries to Belgium/ZPT | `BE_Norway_supply` | Sum; Belgian balance forecast |

EA forecasts: `teams\natural_gas\price\NBP-TTF` (p/therm) and
`teams\natural_gas\price\ZTP-TTF` (EUR/MWh), monthly. ZTP's source field is blank;
its workbook link and values establish the identity. The UK export series'
generic description incorrectly says imports; its EA client description and
workbook upload mapping establish exports.

Market inputs are the workbook's `F.futcurv` contract families
`UKG UK NBP Natural Gas Calendar Month Futures\SETT` and
`TTF Dutch TTF Natural Gas Calendar Month Futures\SETT`, plus
`ECB_exchange_rates\Euro_to_GBP`. NBP uses the workbook factor
`EUR/MWh × GBP/EUR × 100 × 0.0293` to convert TTF to p/therm before subtracting.
These are contract-family IDs, not guessed point-series SIDs.

The retained legacy `market` ZTP quotes use `Argus\Prices\110730600\8` through `110730603\8` (months)
and `Argus\Prices\110790601\8` through `110790604\8` (quarters). Historical
`contract_obj.forward_year` and `forward_period` identify the delivery period;
the same SID rolls across dates. The quarterly row is the direct quarterly
quote, not the mean of the monthly quotes. Unquoted months remain unavailable.
The workbook's fallback from quarter/season/year quotes and curve shaping are
not implemented. Market y/y is unavailable because expired delivery contracts
are not comparable forward quotes at the same observation date.

## Verification and remaining limits

Live reads verified 13 October 2026 with `get_series`, explicit `df`/`dt`,
`max_points=-1` and `shooju.pd_series`. Catalogue discovery uses `scroll` with
zero points and `fields=['*']`; exact quoted `sid="..."` and explicit SID lists
work. Returned fields include description, unit, frequency, source, source_file,
forecast_start_date and, for quotes, contract metadata. Metadata is retrieved
at the same cutoff as observations.

`@asof:YYYY-MM-DDTHH:MM:SS` returned different Q1 forecasts at August, September
and October cutoffs for every included forecast series. No latest-data fallback
is used. Date-only archives matched midnight, not end-of-day. Q1 NBP's September
comparison and ZTP's **midnight** September comparison reproduce the basis
workbook caches. Current EA basis values, UK LNG/imports/exports, Belgian LNG
and Belgian Norwegian supply reproduce Q1 workbook caches exactly. The saved
Belgian combined-export cache differs from the 12 October end-of-day archive
by up to 0.002104 bcm per month. The balance extension traced this to the
French H-cal feed's cached versus archived values; the exact saved ingestion
cutoff is still unresolved.
Thus retained history works, but arbitrary saved workbook states cannot all be
claimed to reproduce without their precise cutoff.

`BE_DE_exports` and `BE_NL_exports` exist but both return forecast zeros while
`BE_DE-NL_exports` is nonzero. They are excluded pending clarification from the
series owner. `NO\gassco_BE` is actual-only, with no Q1 2027 points; the Belgian
balance's `BE_Norway_supply` is linked to ZPT/Zeepipe in its supply table. These
two definitions are not interchangeable. No claim is made about unlimited
archive retention or original publication timing.

## Manual chart reference

Workbooks in `excel_files`: **Basis** = `Basis report master file MB_COPY.xlsx`,
**UK** = `UK Gas balances MASTER MB_COPY.xlsx`, **Belgium** =
`SO - Belgian Balance MB_COPY.xlsx`. Titles marked † are verified labels from
the July–September 2026 archived slides; the corresponding workbook chart
objects are untitled. Locations were checked through their sheet/drawing/chart
relationships and plotted ranges, not inferred from sheet names alone.

| Chart title / report label | Workbook | Worksheet / chart data |
| --- | --- | --- |
| NBP–TTF spread † | Basis | `NBP` |
| ZTP–TTF spread † | Basis | `ZTP` |
| UK–EU net flows † | UK | `Continent flows` |
| UK receipts from Norway via Gassco † | UK | `NCS chart` |
| UK LNG imports † | UK | `LNG chart` (sendout balance data) |
| NBP–TTF spread model backtest † | Basis | `NBP backtesting` |
| Belgium–Netherlands/Germany net flows (H-cal only) † | Belgium | `Basis report charts`, rows 30–44 |
| Belgium LNG sendout † | Belgium | `Basis report charts`, rows 83–97 |
| France/UK–Belgium net flows (H-cal only) † | Belgium | `Basis report charts`, rows 64–78 |
| ZTP–TTF spread model backtest † | Basis | `ZTP backtesting` |
| Storage | UK | `Balance` |
| LNG | UK | `Balance` |
| NCS | UK | `Balance` |
| UKCS | UK | `Balance` |
| storage inj./withd. | UK | `Storage excl. Rough` |
| Storage fill | UK | `Storage excl. Rough` |

The Belgian DE/NL chart plots **net exports** (`-Balance!AF`), not the clipped
export-leg series: January 2027 can be negative on that chart. UK continental
charts plot net imports (`AI-AK`), matching the JSON sign. Other units and
caption choices should be checked manually when copying charts. The September
deck's slides 2–7 contain the six NBP/ZTP analytical slides. No chart generation
or automatic selection is implemented.

## Physical balance attribution

The same command now prints UK net continental imports (imports minus exports),
quarterly balance components, signed y/y and revision contributions, and monthly
reconstructed-versus-reported residual flows. Positive contributions increase
the net import requirement. Negative net imports denote exports. Missing inputs
propagate into the residual; they are never treated as zero.

UK: `residual = local distribution + industry + power + own use/losses
+ exports to Ireland - UKCS - Norway - LNG - net storage withdrawals`.
This reproduces `Balance!AF163:AH165` before the `AT` imbalance adjustment.
Irish imports are outside this workbook equation and are checked separately;
they are zero at all selected comparison periods. The workbook's Isle of Man
export column is also outside this residual equation, so this is a reconstruction
of the established workbook balance, not an expanded UK accounting boundary.
`NO\gassco_UK` matches `GB_imports_from_NO` for the selected quarter and prior-year
quarter at both vintages, so the existing Norwegian series is reused.

`physical["Norway total pipeline exports"]` uses
`teams\natural_gas\EUR\NO\gassco_total`, in monthly bcm with a summed quarter,
and the same current/previous archive cutoffs and current-vintage prior-year
comparison as the destination receipts. It is the published Gassco pipeline-export
total from the Norwegian flows model, rather than gross production or LNG exports.
It provides national context alongside UK and Belgian receipts and is excluded
from both balance equations to avoid double counting. Changes in destination
receipts can therefore be compared with the total export change before attributing
them to rerouting. This comparison alone is not a causal decomposition.

For Q1 2027, the total matches UK + France/Belgium + Netherlands/Germany + Poland
+ Denmark forecasts at the 10 November and retained 19 October cutoffs. Historical
reported destination sums have small differences from the published total; the
collector retains the direct total and does not force a reconciliation.

Belgium: `H-cal DE/NL residual = sector demand - net storage withdrawals
- Zeepipe - LNG - net imports from UK - net imports from Luxembourg
- net imports from France (H-cal) - net imports from France (L-cal)
- net imports from Netherlands (L-cal)`.
This reproduces `Balance!AF172:AF174`. Low-calorie Dutch inflows and French
Blaregnies L flows are separate terms, not part of the residual H-cal DE/NL
series. Historical Dutch H-cal is `Supply sorted & forecasts!AQ168:AQ170`
(`SUM(AL:AP)`); L-cal is `AR168:AR170` (`SUM(AI:AK)`), with no overlap.
The separate DE and NL series remain diagnostic only; no allocation is
invented from their forecast zeros. `BE_DE-NL_exports` is the **negative leg of
monthly net flows**, stored negative (`Balance!BM = MIN(AF,0)`), rather than a
gross physical export measure. Its displayed positive quarterly total sums
`MAX(-monthly net imports,0)`. For October's vintage this is 2.319937 bcm versus
2.026317 bcm of net exports; the difference is January's 0.293620 bcm net imports.
The export-leg check is separate from residual reconciliation. No gross and net
quantity is combined in the balance equation.

Additional verified IDs all have prefix `teams\natural_gas\EUR\` and monthly
bcm units at both selected vintages:

| Component | UK suffix | Belgian suffix |
| --- | --- | --- |
| Production | `GB_UKCS_supply` | No production term in the supplied equation |
| Local distribution demand | `GB_local_distribution_demand` | `BE_local_distribution_demand` |
| Industrial demand | `GB_industrial_demand` | `BE_industrial_demand` |
| Power demand | `GB_power_demand` | `BE_power_demand` |
| Own use/losses | `GB_other_demand` | No separate term in the supplied equation |
| Total demand check | `GB_total_demand` | `BE_total_demand` |
| Storage, positive withdrawal | `GB_net_storage_withdrawal` | `BE_storage_inj_with` |
| Ireland imports/exports | `GB_imports_from_IE`, `GB_exports_to_IE` | — |
| UK net inflow | — | `BE_UK_net_flows` |
| Luxembourg net inflow | — | `BE_luxembourg_net_flows` |
| France H-cal net inflow | — | `BE_France_net_flows` |
| France L-cal net inflow | — | `BE_France_BlaregniesL_net_flows` |
| Netherlands L-cal net inflow | — | `BE_NL_lcal_net_flows` |
| Reported H-cal residual | — | `BE_DE-NL_net_flows` |
| Unallocated country checks | — | `BE_DE_net_flows`, `BE_NL_net_flows` |

Live verification on 14 October 2026: Q1 2027 monthly residuals reconcile to
reported Shooju flows within 1e-12 bcm for both 12 October and 16 September
end-of-day vintages. Sector totals also reconcile to published total demand.
The prior-year actual balances have gaps: reported minus reconstructed totals
0.185735 bcm for UK and 0.074339 bcm for Belgium. These correspond to the
workbooks' historical imbalance cells (`Balance!AR151:AR153` in UK and
`Balance!AJ160:AJ162` in Belgium, with opposite sign). They are displayed
separately, not silently assigned to any physical driver. Therefore component
y/y attribution sums to the reconstructed change, while the change in the
reconciliation gap bridges it to the reported change. Revisions reconcile fully
for these selected forecast vintages.

Price aggregation is unchanged: EA monthly basis values and the NBP monthly
forward strip use equal-month means in p/therm or EUR/MWh, never bcm-style sums.
NBP TTF conversion uses FX at the same vintage. ZTP's market quarter is a direct
Argus quarterly quote, so it is not an average of monthly quotes. No basis price
models are recreated.

Next step: clarify the Belgian DE/NL allocation only if country-level analysis
is needed. Combined residual-flow analysis already works independently.

## Compact JSON for analytical review

Append `--json` to the existing command. Stdout is one valid JSON object;
default console output remains the readable summary. Both modes save the same
compact JSON under `outputs/basis/`; no raw Basis snapshot file is saved.
The same Shooju reads and unrounded calculations feed both outputs.

`periods` orders January, February, March and the reporting quarter. Each
`values` matrix has rows ordered by `value_rows`: current, previous, absolute
y/y change and revision. `contributions` has y/y and revision rows in the same
period order. `physical` records share the bcm unit and `sid_prefix`; each SID
suffix completes that prefix. Prices have units per hub. Market identifiers
are complete contract-family/SID strings; selected Argus SIDs and FX values
are retained for each vintage. Price differences are EA minus market only
where both exist. This includes the report's quarterly forecast/quote comparison.

Numbers use four decimal places (FX uses five); checks and flags use unrounded
values. Missing values are `null`, never NaN or zero, with missing-period flags.
`asof` is UTC and shows exact cutoffs; the archive query passes that timestamp
without the display's `Z` suffix. When no previous vintage can be selected,
previous values and revisions are null. Units, sign rules, source IDs, gaps and diagnostics are
included once, with no unnecessary historical observations or LLM calls.

### Calculation audit

No demonstrable mapping, unit or sign error was found in the two prior-year
gaps. All extracted components match the workbook's equations. UK Isle of Man
exports are outside that equation and total 0.075460 bcm in Q1 2026; they do
not explain the full 0.185735 bcm gap. They are not added from workbook caches
or used to force closure. Belgian H-cal and L-cal terms are disjoint; its
0.074339 bcm gap agrees with the historical workbook imbalance. Both remain
explicitly unresolved in JSON. Selected Q1 2027 vintages reconcile fully.

Historical price conventions support equal-month means: July 2026's NBP Q4
forecast is 0.580785 p/therm (reported 0.58), whereas day weighting gives
0.591692 (0.59). September's NBP Q4 market mean is 1.250288 (reported 1.25),
versus 1.241141 (1.24) day-weighted; the September EA forecast means also match
the reported NBP 1.32 and ZTP -0.23. ZTP's market comparison uses a direct
quarterly Argus quote. Reports and archives are not universally identical:
the July 15 ZTP archive returns 15 for each Q4 month, inconsistent with the
published -0.29; August's ZTP archive and NBP forward reconstruction also
differ from the printed report. No values are overwritten to match reports.
These older mismatches do not affect the requested September/October Q1 run.

## Publication QA and provenance extension (November 2026)

The existing forecast and physical calculations, CLI arguments and JSON matrices
are preserved. Use `hubs.<hub>.market_assessments` for the Argus benchmark and
`ea_minus_argus` for EA-minus-Argus comparisons. For compatibility, NBP's old
`market` and `ea_minus_market` numbers remain available, explicitly labelled as
supplementary exchange-derived comparisons. They never fill missing Argus prices.
ZTP's existing `market` fields remain available as well.

| New field | Contents |
| --- | --- |
| `previous_vintage_selection` | Selected retained report or common Shooju reported timestamp, or a reason for unavailability |
| `hubs.*.market_assessments` | Current/previous direct quotes, assessment dates, archive cutoffs, provider, session, instruments, units, contract IDs and market-forward revisions |
| `hubs.*.model_provenance` | Current/previous source, model ID/version/specification, explicit run/publication dates, training/evaluation metadata and source links; observed identity changes |
| `hubs.*.forecast_comparison` | References to existing monthly/quarterly forecast and balance revisions, previous timestamp and cross-model flag |
| `hubs.*.model_error` | Analyst-selected NBP workbook MAE, separately validated source metadata if available, rejected statistics with reasons, and historical references |
| `hubs.*.balance.reconciliation_status` | Current, previous and prior-year reconciliation state; missing components stay unavailable |
| `hubs.*.balance.balancing_difference` | Reference to the existing gap with multiplier -1: reconstructed minus reported, not an adjustment applied to forecasts |
| `physical.*.source_metadata` | Available current/previous workbook/provider metadata and explicit assumptions/adjustments |
| `data_quality` | Missing bilateral forecasts, local formula checks and unresolved input-traceability flags |

Argus discovery is restricted to verified NBP month/quarter product codes
`25095`/`25096` and ZTP codes `11073`/`11079`, using midpoint `/8` assessments.
Every populated series must match its provider, product, units and London-close
session. Delivery periods come from the **archived** `contract_obj`, never the
numeric SID suffix. These continuous IDs roll between delivery contracts.
Category, timing and generic description fields contain inconsistencies and are
not used to identify delivery contracts. For example, some legitimate rows lack
`frequency`; the product and contract definitions establish month versus quarter.

Each hub uses its latest relevant quote session within 31 calendar days. The
selected session's unquoted tenors stay null. The quarter is the directly quoted
quarterly instrument, never an average of monthly Argus assessments. Observation
dates and metadata use the same session archive cutoff; no later observations,
latest-data metadata, synthetic replacements or zero filling are accepted.
`--cutoff-time` continues to apply to earlier quote sessions too, so an early
explicit clock can leave an assessment unavailable before its archived arrival.

Automatic comparisons select a reporting cycle before the current calendar
month, rather than a same-month rerun. The exact retained cutoff is preserved,
including its clock. The script uses that cutoff to retrieve all price and
physical series for the **requested** delivery periods; it does not subtract
rounded saved-report numbers or compare different delivery quarters. The archive
timestamp is not represented as a verified publication/model-run time. Retain
`outputs/basis/` between cycles. If a suitable report and source reported dates
are both absent, use the existing `--previous-as-of` override for a known vintage;
otherwise comparisons remain unavailable. Missing model ID/version metadata mean
that `no_observed_change` is limited to the identity fields actually present.

Source `rolling_model_error` metadata, if supplied, must include `value`,
`model_id`, `metric`, `horizon`, `window_start`, `window_end`, `unit`,
`published_at`, `rolling: true` and `approved: true`. Identity, any specified
version, units, window ordering and publication cutoff are checked. This is a
supported metadata input, **not a claim that these feeds currently provide it**.
The focused Shooju catalogue query and available metadata returned no validated
rolling-error record. The Basis master workbook backtesting tabs are not used to
derive independent forecast-error statistics.

On 10 November the analyst selected `excel_files/Regression_NBP-TTF.xlsx`, sheet
`NBP-TTF regression` (not its `_TEST` variant), as the reporting source for NBP
MAE. `hubs.NBP-TTF.model_error.current` now contains the equal-month mean of
the last 12 completed months of row 34 (`error (abs)`), dated by row 10. The
status is `user_specified_workbook_mae`, distinct from `validated` Shooju error
metadata. `source_metadata_validation` retains the separate metadata result.
The full workbook record is also available at `workbook_statistic`, including
file SHA256, modification/read times, source SID/file, cells, monthly actuals,
fitted values, errors and coefficients. No workbook is changed or recalculated.

For the November workbook this is `FU34:GF34`, November 2025–October 2026:
**1.4943979757 p/therm** (1.4944 at report precision). Every residual must
reconcile to row 32 minus row 14 and its absolute value. All 12 consecutive
months must be present and finite; a genuine zero is valid. The current and
future forecast branches, which copy fitted values into the actuals row, are
excluded. Missing/stale workbooks, invalid values, changed formulas or mismatched
forecast-source metadata leave the current value null with a reason. Current
local workbook statistics are never assigned to historical extraction dates or
the previous forecast vintage. Save/refresh the workbook for the extraction
month before scraping; its forecast-start month must match the extraction month.

This is an **in-sample regression residual MAE**, with no independent prediction
horizon or out-of-sample approval established. Its adoption follows the analyst's
source instruction. Automatic market classifications remain null. The source
metadata approval rules above are unchanged for independently validated errors.

The saved regression has zero intercept and coefficients: UK import
`0.02319060205902606`, seasonality `-1.172616974733092`, Bacton utilisation
`-37.87844282012238`, UK export `0.04391115193536364` (`BK24:BO24`). The sheet's
`LINEST` recalculates these, so they are a workbook-version snapshot, not assumed
permanently fixed. The import/export regressors multiply flows (mcm/d) by the
workbook's import/export clearing prices (`Capacity_raw!DY`/`CH`). Utilisation
is net exports divided by `71 - unavailable capacity`, retained only above 0.9;
seasonality is the row 19 indicator carried forward from the preceding year.

Direct Shooju `Argus\Prices\250930600\8@A:M` (monthly average of London-close
day-ahead midpoint assessments, p/therm) matched all 12 workbook actuals on
10 November. Import/export volumes and unavailable capacity also exist in
Shooju. However, a verified direct series for the workbook's tariff-based
clearing prices has not been identified. Replacing the workbook with Python
requires reproducing those calculations as well as versioning the coefficients;
plain import/export volumes with these coefficients do not reproduce this model.
Python multiplication of the four saved regressors by the saved coefficients
reproduced every one of the 12 monthly fitted values exactly.

The refreshed sample is
[`basis-2027Q1-2026-11-10_2026-11-10_16-00.json`](../outputs/basis/basis-2027Q1-2026-11-10_2026-11-10_16-00.json).
All 41 Basis tests passed. All existing physical values/contributions, EA and
market prices, balances and revision checks matched the preceding `15-05`
extract. ZTP error validation and the cross-model revision flag are unchanged.

The analyst-supplied published references of 1.38 p/th and EUR 0.30/MWh remain
historical references with unspecified model identity, window and publication
date. They are not point-in-time usable, current-model validated, or inputs to
automatic bullish/bearish/fair-value classifications. Classifications remain null.

Local UK storage QA reads only dated `Storage excl. Rough` formulas linking the
optimiser output in J to a hardcoded adjustment in P. It records cells, values,
formulas and the workbook hash; no cached forecast values are read or applied.
These are **storage-level**, not direct withdrawal, adjustments. Local files are
not historical snapshots: their assumptions are omitted for historical report
dates or when the file modification time exceeds the cutoff. Even a current
local file is not asserted to match the Shooju model input vintage. France-Belgium
H-cal assumptions remain flagged as incompletely traceable; DE/NL forecast zeros
remain an unallocated country split. Balance gaps are exposed, never forced closed.

### Validation and sample

Run the focused offline suite with the approved interpreter:

```powershell
& 'C:\Users\martell.brighten\Documents\repos\.envs\env1.0\python.exe' -B -m unittest discover -s basis/tests -v
```

`tests/collection_fixture.json` contains only representative dated source values
and metadata; tests never call Shooju. All 32 focused tests passed on 9 November
2026. The suite covers rolling contract mapping,
direct quarterly quotes, missing/zero distinctions, bad metadata, historical
cutoffs, automatic vintage selection and quarter rollover, cross-model changes,
error provenance, balance aggregation and both console/JSON CLI paths.

Live reads on 9 November reproduced NBP's 6 November Jan/Feb/Mar assessments of
4.569, 4.078 and -1.278 p/th, with direct Q1 **2.450** p/th. The 16 October Q1
assessment is **2.670** p/th. The 19 October report cutoff is 11:09:55 UTC; using
end-of-day instead changes its forecasts. At that retained cutoff, the Q1
comparisons are:

| Forecast | Previous | Current | Absolute revision |
| --- | ---: | ---: | ---: |
| NBP-TTF (p/th) | 1.6024 | 1.9567 | +0.3542 |
| ZTP-TTF (EUR/MWh) | -0.2005 | +0.0286 | +0.2291 |

The ZTP revision is flagged as cross-model: the source changes from the Belgian
balance workbook to `ztp_ttf_spread_model`, with `constrained_4_ridge_alpha1` and
107 training rows. This metadata does not establish coefficients, contributions,
model publication time or the effect of retraining.

The live sample is saved in
[`outputs/basis/basis-november-publication-qa.json`](../outputs/basis/basis-november-publication-qa.json).
The previous 9 November extract's 92 current/y/y numerical rows and the 19 October
extract's 46 previous-vintage numerical rows match at existing JSON precision.
Current balances reconcile; historical gaps remain visible. March 2027 ZTP Argus
is unavailable. Current-model rolling error validation, explicit model run/release
times and full French bilateral assumption traceability remain outstanding.

On 10 November, total Norwegian pipeline exports were added as national context.
All 33 Basis tests passed (22 subtests). The refreshed Q1 2027 JSON is
[`basis-2027Q1-2026-11-10_2026-11-10_15-05.json`](../outputs/basis/basis-2027Q1-2026-11-10_2026-11-10_15-05.json).
Existing physical values, market/EA prices, balance calculations and revision
checks match the preceding current extract at the same comparison vintage.
