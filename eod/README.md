# Minimal EOD extractor

## TTF dealer gamma and conditional hedging (9 November 2026)

`positioning.dealer_gamma` uses exact Shooju SIDs under
`teams\ea_qa\quant_options\dealers\TTF\`: `dealer_gamma_exposure_m1`–`m4`,
the M1 downside/upside/imbalance components and
`dealer_hedging_flow_aggregated\down_1`–`down_4` / `up_1`–`up_4`.
The two `1sigma` scenarios are optional. All are **model estimates** despite
the source's `actual` lifecycle label. Gamma units are contracts per EUR1 move;
conditional hedging is lots, aggregated over M1–M4 with EA's IV weights.
Positive flow means dealers buy; negative means dealers sell.

Each input retains its UTC observation label, previous comparable value/date,
exact source SID, description, units, `current_tenor`, archive cutoff and any
snapshot identifiers. Model calculation/release times remain null: neither
midnight labels nor catalogue `meta.updated_at` establish publication. Tenors
must match their rolling contract rank and the four-contract flow basket;
verified ICE expiry metadata is respected. Current metadata cannot identify
historical tenors independently. Changes across an inferred roll are withheld.
Gamma daily changes require the preceding weekday; unknown holiday/session
gaps remain null. Flow changes use the preceding comparable model observation
in the **same extracted archive vintage**, not an original-release revision.

Component validation checks total = downside + upside and imbalance = downside
minus upside. Marginal flows subtract consecutive cumulative EUR1 scenarios,
starting from zero move. Asymmetry retains signed down/up estimates and reports
their signed difference and difference of magnitudes. Derived comparisons
require matching dates, contracts, archive cutoffs and any returned model jobs.
Missing, stale (>4 calendar days), invalid or mismatched inputs remain explicit
in `quality`. Future observation labels and source vintages are excluded.
Older saved snapshots replay with dealer inputs unavailable.

`reference_price` uses only an identified fixed-month ICE settlement on the
model observation date and lists the inputs to which it applies. No current
intraday price substitution occurs. CTA remains a separately dated model
position; flows/horizons are not combined. No realised activity, price floor or
market impact is inferred. Absolute strike positions are omitted: percentage
`moneyness_ts` labels do not independently establish euro strikes.

Regression evidence contains actual 5–6 November points retrieved at
`2026-11-09T17:45:24Z` in `tests/fixtures/dealer_gamma_20261106.json`. November 6
M1–M4 gamma was −13.5499, −64.8240, +29.7275, +1.9227; −EUR1 and +EUR4 scenarios
were −52.2329 and +118.4734 lots. A separate live read at the November 6 EOD
cutoff had points only through November 5; those earlier values also differed
from the November 9 archive. The extractor preserves this source-vintage
distinction and does not backfill later data into an earlier cutoff.

Run the focused suite with the workspace interpreter:
`python -B -m unittest discover -s eod/tests -v` (see workspace instructions
for the mandatory absolute Python executable).

Validation/restart: 51 EOD tests passed, including the actual-observation
regressions and missing/date/tenor/sign/staleness/settlement/cutoff cases.
The representative live extraction and replay are in
`outputs/eod/dealer-gamma-verified-20261109.json`, using raw evidence in
`outputs/eod/dealer-gamma-after-20261109.snapshot.json`. Price, physical,
forecast and CTA fields match the independent pre-change extraction at the
same cutoff; original sources and quality entries are preserved. Task branch:
`feature/eod-dealer-gamma`, base `c1416a14fceeee9944411be3be2ab0f9afaa4f60`.
No task commit or push: the existing untracked EOD relocation and unrelated
staged work prevent an isolated implementation commit. The index is unchanged.
Task-only changes and verification evidence are preserved under the ignored
`outputs/eod/dealer-gamma_20261106/` folder; review `task.patch` without staging the relocation.

## Desk context (27 October 2026)

`prices.desk_context` adds a compact front-month handover: requested-session
and previous comparable official settlements, delivery contract, source and
status. A date-labelled settlement has `observed_at: null`; neither the midnight
label nor the extraction clock is a trade timestamp. Missing, expired,
misidentified or cutoff-misaligned observations are not promoted into this view.
The existing settlement selection and numerical fields are unchanged. Scheduled
extractions still cannot supply the current day's official settlement; no price
is substituted. Historical replay retains any genuine requested-date settlement
already present in its evidence.

The context's `unavailable` object gives short reasons for indicative prices,
intraday ranges, session sequences and historical milestones. No new provider
or optional-feed adapter was introduced. Two bounded Shooju sample queries at
2026-10-27 09:53:59 UTC inspected the existing November 2026 ICE family and the
already documented Bloomberg November mapping, for 26-27 October. The nine ICE
series were end-of-day fields, without a high/low mapping or observations in
that sample window. Bloomberg was daily and returned no sample observations.
The previously documented rolling EEX settlement mappings were stale and lacked
verified contract/roll identity. Discovery stopped: this is not evidence that
all providers or all historical dates lack data. No sample quote is an ongoing
feed, and no extrema or narrative are inferred from incomplete coverage.

`forecasts.desk_context` explicitly leaves approved current/prior views, approved
revisions and documented drivers unavailable. Existing Shooju balance/price
archives establish neither published EA approval nor a dated explanation of
drivers. Numerical archive differences remain in their existing quarantine;
they do not become house views or causal explanations. A published-research
integration is deferred, with no approval register or new workflow.

## Curve comparisons and provenance

Schema 3 keeps its existing keys and adds `prices.spreads.Q1-Q2`,
`January-March`, `March-April` and `summer-winter`. Each is first leg minus
second, with `legs`, `value`, `previous_value`, `change`, `status`, `method`
and a nullable `reason`. Each leg includes fixed `delivery_months`, values,
changes and `current`/`previous` observation provenance. Differences are
calculated before four-decimal rounding; displayed numbers may not reconcile
exactly after rounding.

Selection uses the next full forward period: Q1-Q2 and January-March use
next year's January; March-April uses the next March strictly after the trade
date; summer-winter uses the next April strictly after the trade date and the
following October-March winter. It does not combine an underway delivery
period with a forward strip. Both sessions use the same delivery months.

No correctly identified direct ICE quarter/season mapping is currently
available here. Those legs are explicitly synthetic. Monthly weights are
elapsed UTC hours between 06:00 Europe/Amsterdam on the first of each month
and 06:00 on the first of the next month, including DST. March 2027 has 743
hours; October 2027 has 745. This replaces EOD's earlier day weighting, per
[ICE TFM specification 27996665](https://www.ice.com/products/27996665/Dutch-TTF-Gas-Futures).
Basis equal-month averages and direct Argus quarterly quotes are unchanged.

Monthly contracts add `current` and `previous` objects with settlement date,
source references, full contract identities, delivery months and status:
`verified_official_settlement`, `previous_session_official_settlement`,
`synthetic_calculated_value` or `unavailable`. Legacy evidence lacking verified
ICE identity uses `unverified_archive_observation`; it is not promoted to an
official settlement. Synthetic observations expose `inputs_verified`.
An expired, missing or incomplete leg stays null; no older quote is substituted.

`prices.session_coverage` reports unresolved weekdays absent across all fetched
contracts. They may be exchange holidays: this is not a verified session calendar.
Affected previous/five-session comparisons are withheld rather than skipping the
gap. Weekends alone do not trigger this check. A missing point in one contract
still uses the common session and stays null.

Every `forecasts.unverified_archive.snapshot` series adds `provenance`: source,
SID, archive job/snapshot identity, effective archive cutoff, calculation date,
publication time and release state. Retained physical records keep their prior
cutoff when recorded; older retained records without a per-series query cutoff
have null `archive_cutoff` and a separate `snapshot_cutoff` for context. TTF keeps
its separate source vintage. Calculation/publication dates stay
null because archive identities and delivery dates do not establish either.
Release state remains `unverified_archive`, approval is not determined by the
extractor, and diagnostic differences remain quarantined. No approval selector
or published-pending revision input is introduced.

Old snapshots remain replayable; newly required months absent from an old
snapshot yield nulls with reasons. Replay uses the current calculation code,
including the corrected hour weights; it does not reproduce the old day-weighted
numerical results bit for bit. No new dependencies or live pricing sources.

## Output location

New runs default to timestamped JSON under `outputs/eod/`, with raw evidence in
the adjacent `.snapshot.json`. `--output outputs/eod/<filename>.json` chooses an
explicit filename; existing files are never overwritten. Replay inputs may be
anywhere inside this repository, including retained module-owned validation snapshots.
Historical paths below describe the original audit runs.

## 18 October 2026: verified dashboard mappings

Read-only inspection of `gas_python_dash` identified sources now added directly
to this extractor. No dashboard modules are imported, no dependencies were
added, and no dashboard or Basis files were changed. Existing EA storage fields
remain intact; AGSI results are explicitly separate.

- `physical.storage.countries.de/nl.agsi_fill`: one country-filtered AGSI query
  each, retrieving `gasInStorage` and `workingGasVolume` in native TWh under
  `GIE\AGSI\Storage\ByFacility\*`. Percentage is the ratio of summed stocks to
  summed capacities for the same active reporting facilities on the same date.
  The dashboard's 100-day activity criterion is applied relative to the report
  date, historical/decommissioned names are excluded, and its duplicate German
  Nuttermoor H-1 registration is dropped. Conflicting duplicate observations,
  missing capacities or incomplete inventories cannot become partial totals.
  Inventories are never forward-filled; capacity may carry for at most 100 days.
  Latest complete-cohort date and facility count are exposed. This is a reporting
  cohort, not a claim of fixed historical capacity or identity with EA totals.
- `physical.norway.destinations`: France = `gassco\Dunkerque`, Belgium =
  `gassco\Zeebrugge`, Netherlands = the GTS Emden EPT1 ENTSOG entry, and Germany =
  `gassco\Emden` + `gassco\Dornum` minus that Dutch entry, strictly on aligned
  dates. ENTSOG SID:
  `ENTSOG\transport_point\NL-TSO-0001\Emden (EPT1) (GTS)\entry\Physical Flow`.
  Gassco's source unit tag is mcm, but the dashboard's verified convention is
  an intraday **rate**: average available UTC observations into daily mcm/d.
  Preserve original observations in the snapshot. ENTSOG kWh/d uses the
  dashboard's explicit fixed conversion `0.095 / 1e6` to mcm/d. These rates have
  daily and complete weekly comparisons, and are never summed with the separate
  existing Norwegian aggregate's daily mcm quantities. Sample-mean completeness
  is unverified; this does not integrate a complete physical gas-day volume.
- `physical.norway.outages`: one bulk read of
  `teams\natural_gas\EUR\daily_NO\NO_maintenance_*`, validating daily forecast
  mcm/d metadata. Compact rows cover the dashboard's 3 plants, 20 fields and
  8 terminals: report-day value and maximum over the next seven complete daily
  forecast points. They are **EA maintenance forecasts**, not realised losses
  or primary outage announcements. Categories overlap and must not be summed.
  Missing points stay null; actual forecast zero remains zero. Shooju can append
  `@asof:` to returned series IDs; matching strips that query suffix.

Full EU+UK fill remains unavailable: it needs the dashboard's broader facility
splicing and UK National Grid stock/capacity treatment. National fills must not
be used as substitutes. Spire provides another country HDD feed but no verified
previous-run identity; it adds no confirmed comparison beyond the existing
weather section, so no redundant weather series was added. Qatar/Hormuz,
dark-transit and signed dealer-gamma gaps remain unchanged.

Validation: 20 offline tests pass, including rate averaging, full-cohort fill,
capacity age, duplicate conflicts, date alignment, archive-ID handling and
maintenance zero/missing windows. Live report date 18 October, explicitly using
16 October as the settlement session, had no retrieval/metadata errors. Saved
raw evidence: `outputs/eod/source-validation_20261014-18/eod-dashboard-additions-2026-10-18.snapshot.json`; final
deterministic replay: `outputs/eod/source-validation_20261014-18/eod-dashboard-verified-2026-10-18.json`. All 31
maintenance rows have report-day and complete next-week values. AGSI fills are
60.4037% for 45 German facilities and 64.3234% for 6 Dutch facilities, both dated
16 October. Basis script, README and launcher hashes are unchanged. Continue on
`feature/eod-live-market-data`; unrelated staged files remain outside this task,
and no remote publication is authorised.

## 16 October 2026: EA Live data extension (additive schema 3)

Implemented in `eod/extract.py`; the Basis extractor, README and launcher are
unchanged. Existing JSON keys and the ICE settlement policy are retained.
New daily data share `meta.asof_utc`. Observation/model dates are distinct from
archive extraction and unverified publication times. No credentials are stored
in outputs. Raw series, metadata and precision remain in the adjacent snapshot.

Already sufficient: Europe LNG sendout, UK/BE/NL/FR/DE sendout, Norwegian pipeline
imports, Europe inventory, German HDD forecasts, CTA estimate/maximum, and ICE
fixed-month settlements and spreads. Today's existing Europe LNG series is
current; no replacement aggregate, energy-to-volume conversion or extra feed
is needed. The existing NWE5 sum remains a separate geography.

Confirmed additions:

| JSON location | Source / calculation |
| --- | --- |
| `physical.lng` and `physical.norway` | Existing `EU_dashboard\LNG_sendout_actual` and `norwegian_imports_actual`: exact-calendar `change1`, complete current/previous seven-day means with dates, and latest minus exact September 30 / mean minus September 24-30 mean. National LNG fields expose the already fetched `xx_lng_sendout_actual` records; no duplicate calls. |
| `physical.storage.countries.de/nl` | `teams\natural_gas\EUR\DE_storage_underground_stock_level_mcm` and `NL_storage_underground_stock_level_mcm`, daily actual mcm, GIE/MND/EA. Reuse each retrieval for latest inventory, d/d and five prior same-calendar-date national comparisons (mean/min/max and difference). Require all five dates; never interpolate leap day or substitute neighbouring days. |
| `positioning` | Existing `speculative_length\cta` and `maximum_cta_position\0`: exact-calendar d/d alongside the existing previous-observation change. Explicitly model estimates even though source lifecycle metadata says actual. |
| `positioning.strategies` | `teams\ea_qa\paper_balance\ttf\flipping_level\1` through `16` (EUR/MWh) and `flow_to_trade\1` through `16` (lots). Compact rows share column labels, units and SID templates in `sources.cta_strategies`; full metadata stays in the snapshot. Only publish points on the CTA observation date with the same nonempty `snap_job_uuid` and a matched reference contract. No nearest-date or other-run substitution. |
| `positioning.reference_contract` | Same QA prefix + `active_contract`; source description explicitly identifies the CTA active futures contract. Numeric YYYYMM values (live 202611) are validated and exposed as 2026-11 with the original code. Model date is the source observation label; calculation/issuance time remains unknown. |
| `prices.contracts` | Existing verified ICE TFM settlement records: explicit preceding settlement and date, requested settlement date (null if absent), and existing `changes[0]` d/d for the same delivery month. No last-traded fallback. |

Flow units remain **mcm per labelled daily period**, not an inferred instantaneous
mcm/d rate. Means average daily volumes. End-September means compare like windows;
positive `change_since` is latest actual minus September 30. Fetch history back
to the latest completed September and, for the two national inventory series,
five years plus the existing 40-day lag allowance. These add no comparison calls.
The source-defined Norwegian aggregate must not be called continental-Europe-only:
UK destinations may be included; the exact destination membership is unverified.
National storage comparisons use a consistent country/series/unit, not a fixed
facility cohort or a claim of unchanged capacity.

Unavailable / intentionally not inferred:

- Europe, German and Dutch `*_storage_underground_percentage_full` mappings are
  verified daily pct actual series but return no recent observations. Keep null;
  do not divide inventories by a capacity feed of unverified matching coverage.
  Five-year Europe comparisons remain blocked by membership continuity.
- OilX Qatar LNG bilateral/product and cargo-tracking series exist, but aggregate
  departure coverage, overlapping routes/products and event-date definitions are
  unverified. Monthly Refinitiv routes are not daily departures. No partial route
  sum is presented as total Qatari loadings. Inspected Hormuz transit series
  describe **oil tankers**, and no LNG dark-transit mapping was established.
  Optional Asian receipt aggregation was not added without verified coverage.
- Gassco terminal catalogue entries are intraday nominations or rates. They are
  not summed into daily destination actuals; no current outage-event mapping
  has been verified in this workflow.
- Germany HDD is retained as a seven-day forecast, but comparable run IDs and
  issue times are missing; previous-run changes stay null. The stale NWE feed
  remains quarantined.
- Strategy flipping prices and same-date flow-to-trade are structured model
  outputs, **not verified buy/sell scenarios or conditional volumes at those
  levels**. Buy/sell direction and conditional sizes remain explicitly missing.
  The maximum-position feed does not document volatility adjustment; no such
  method is claimed or reconstructed.
- `teams\ea_qa\quant_options\ttf_total_market_gamma_calls/puts` and front-month
  equivalents describe market gamma, not signed dealer exposure. `lots_usd`
  conflicts with EUR/MWh descriptions, and contract/price bands are unverified.
  Dealer exposure, sign and bands remain null.

Discovery evidence (ignored local scratch): `outputs/eod/source-validation_20261014-18/live-extension-catalogue.json`,
`outputs/eod/source-validation_20261014-18/live-extension-source-evidence.json`, `outputs/eod/source-validation_20261014-18/live-extension-storage-quant.json`.
These are retained Shooju metadata/points, not proof of release clocks or complete
tracking coverage. No scraping or manual input system was introduced.

Validation: all 16 offline tests passed. Live extraction at
`2026-10-16T21:11:20Z` had zero retrieval/metadata errors. The final compact
output is `outputs/eod/source-validation_20261014-18/eod-ea-live-2026-10-16.json` (22,718 bytes), replayed from
`outputs/eod/source-validation_20261014-18/eod-live-extension-2026-10-16.snapshot.json`. Calculation checks,
source-reference checks, deterministic replay and compatibility with the older
16 October snapshot passed. Today's ICE settlements remain missing at this
cutoff; the preceding 15 October November settlement is 86.432 EUR/MWh.
Fill percentages, discretionary positioning staleness and the other source
limits above remain explicit. Basis script/README/launcher SHA-256 hashes
match their pre-task values. Implementation branch: `feature/eod-live-market-data`.
Unrelated staged Basis files are outside this milestone; no push is authorised.

## Latest agreed policy: Thursday cutoffs (schema 3)

Live prices now use verified fixed-delivery ICE TFM `settle_price` series under
`ice\eodfut\159\Futures\TFM\YEAR\MONTH\settle_price`. The raw Shooju USD
unit error is retained and annotated; the verified TFM unit is EUR/MWh per ICE
specification 27996665. No CME or commentary-price matching fallback is used.
EEX has no verified current fixed-contract mapping. Missing settlements produce
nulls and quality flags, with exit 0 so other sections still complete.

Balance reads use the latest retained `@asof` version at the exact cutoff, not
a calendar-derived Thursday. A selected physical run must have a common job
identity and complete six-month monthly bcm inputs. TTF forecasts have their
own source vintage. `--previous-snapshot <earlier .snapshot.json>` supplies a
baseline: retain it if the run is unchanged or the candidate is incomplete;
calculate diagnostic differences only when a different complete run is present.
All unverified forecasts and differences remain quarantined from drafting.

Validation on 15 October 2026: both 13:30 and 14:20 Europe/London select archive
job **30225280**, UUID `5f4c97c0-4a4a-4204-8cc3-ae85576d3420`, unchanged from
the 14 October baseline. This run first appears between the tested 12 October
16:00 and 18:00 UTC cutoffs; its editorial vintage/publication remains unknown.
No new Thursday run is present at either tested cutoff, so revisions stay null.
Today's settlements are null at both cutoffs; physical/QA sections complete.
Outputs: `outputs/eod/source-validation_20261014-18/eod-thursday-1330-final.json` and
`outputs/eod/source-validation_20261014-18/eod-thursday-1420-final.json`; live raw snapshots have matching
`-verified.snapshot.json` filenames. Eleven tests, including new/unchanged/
partial model uploads and ICE metadata/missing quotes, pass. A real post-arrival
Thursday revision remains untested because that run is not yet available.

## 15 October 2026 review (schema 2)

The review findings below supersede the initial audit where new sources were
found. The original example and raw snapshot remain unchanged. Revised example:
`outputs/eod/source-validation_20261014-18/eod-reviewed-final-2026-10-14.json`, with adjacent `.snapshot.json`.
Read-only discovery preceded these corrections; no external files were changed.

### Price benchmark and historical availability

November 2026 fixed-delivery comparison, source observation dates (not report
publication dates):

| Source / field | 13 October | 14 October | Archived at 14 October 22:59:59 UTC |
| --- | ---: | ---: | --- |
| Existing CME-labelled `2026-11-01\SETT` | 87.223 | 87.138 | Both present |
| `ice\eodfut\159\Futures\TFM\2026\11\settle_price` | 87.223 | 87.138 | Only 13 October present; 14 October is in latest data |
| Same ICE contract, `close_price` | 86.825 | 87.670 | Only 13 October present; 14 October is in latest data |
| `eex2\future\month\ttf\settlement_price\future_month_1` | unavailable | unavailable | Stopped before this period |
| `teams\external_data\bloomberg\forwards\time_series\2026-11-01\TZT_Comdty` (`PX_LAST`) | unavailable | unavailable | No observations for tested dates |

The supplied approximate published 14 October price, 86.85, is 0.288 below the
settlement. Neither tested 14 October ICE field reproduces it. The 13 October
close is nearby but does not prove a date mismatch or the commentary's quote
definition. The actual 13 October commentary figure and publication timestamps
were not supplied or located. No source was switched and no intraday price was
invented. Matching CME/ICE values are corroboration, not proof of independent
upstream sources or of the commentary's authoritative benchmark.

ICE Shooju metadata incorrectly labels TFM `usd_MWh`; the official
[ICE Endex TTF contract specification](https://greentrace.ice.com/api/productguide/spec/27996665/pdf)
quotes EUR/MWh. This conflict is another reason not to substitute the ICE feed
silently. Audit responses are retained in
`outputs/eod/source-validation_20261014-18/eod-review-price-evidence.json`, with exact query cutoffs and metadata.

For the CME-labelled source, 14 October settlement is absent at 15:00, 17:00 and
20:00 UTC, but present at 22:59:59 UTC. This brackets **retained Shooju archive
availability**, not exchange publication. It cannot reconstruct an earlier EOD
using the late-day value. `--publication-at` now caps the default archive cutoff;
an explicit later `--as-of` is rejected. Unknown publication time remains null,
and publication-time reconstruction remains unverified even when an archive
returns data. Catalogue update times are not substituted for source release times.
`date_to_max=-1d` is no longer treated as a historical release calendar; without
a verified release schedule the extractor does not claim observations are not due.

### Forecasts, physical data and positioning

- Distinct archive snapshots exist at 8 October and 14 October. March 2027
  storage is 24.076722 versus 23.864674 bcm; March TTF is 76.697 versus 74.697
  EUR/MWh. The TTF snapshot IDs are `3deeefbd-0366-46d7-b6e9-65a659d21671`
  and `5b8271ef-eed0-4741-8a01-1641f5f55aef`. These are available versions,
  **not verified approved releases**. All model values are now under
  `forecasts.unverified_archive`, with `usable_for_drafting=false`. EA-minus-market
  comparison is removed. Approved-vintage revisions remain null.
- Inventory is 80,537.0527 mcm on 12 October (two-day observation lag), with
  +111.1329 mcm day-on-day and +1,001.2970 mcm from 5 to 12 October. Seven-day
  stock-level averages were removed; positive changes mean inventory builds,
  not measured injections. ENTSOG withdrawal is -113.9772 mcm on 12 October.
  It does not equal the negative GIE stock change: on 11 October the figures
  are -149.8977 versus -248.2093 mcm. Sign/netting and country definitions cannot
  be resolved from metadata. The series is explicitly unusable for drafting;
  no observed-stock versus model-carryout comparison is made.
- Storage fill alternatives `Europe_storage_underground_percentage_full` and
  the existing EA percentage feed have no recent observations. The EA capacity
  feed has 110.5116 bcm on 12 October, but matching facility/geography coverage
  cannot be verified from the available workbook copies. No percentage is
  manufactured from this ratio; consistent EU+UK coverage remains blocked.
- National LNG actuals are current under the existing EU dashboard mapping.
  `physical.lng.nwe5` sums UK/NL/BE/FR/DE daily mcm only where all five have the
  same observation date; missing components are never zero-filled. This sum
  explicitly includes Germany and is not the old four-country NW EU GIE
  aggregate or all-Europe sendout. Daily volume units remain mcm; seven-day
  means describe average daily volumes. The stale Europe aggregate stays null.
- `teams\weather\ea_model\europe\DE_HDD_forecast` has current archived daily
  forecasts, unit C, and identifies `energyaspects/eu_hdd_forecast` as its source
  repository. It is included as Germany only, with issue time unverified and
  drafting disabled. Other national forecasts exist, but verified NWE weights,
  normal and comparable model-run identities are absent. The stale dashboard
  NWE forecast is moved to `archived_mean7`; its usable mean is null.
- QA maximum: `teams\ea_qa\paper_balance\ttf\maximum_cta_position\0`, daily,
  lots, 20,775.9748 on 13 October. CTA net estimated position is 19,988.5711 lots.
  Their fraction is 0.9621003 (96.21003% by calculation). This matches the raw
  `percent_of_maximum_cta_position\0` series throughout 7–13 October, although
  that series has conflicting units (`number_of` versus client `pct`). The
  extractor derives a **fraction** only for matching dates and nonempty run IDs.
- Trigger series `flipping_level\1` through `flipping_level\16` are daily
  strategy-specific EUR/MWh calculations; strategy 1 is 82.96425 on 13 October.
  They are documented rather than picking one arbitrary strategy as a market
  trigger. CTA/discretionary/maximum are model estimates, not reported holdings.
  Crowdedness is daily, source `pct`, raw 0.72482394; its percentage versus
  fractional-rank scaling remains unverified and it is disabled for drafting.
  All positioning release dates remain unknown; no Friday rule is assumed.
- Curves now label `Q1_2027` and `winter_2027-2028` explicitly and retain all
  delivery months. M1-M2 is November minus December: +0.102 EUR/MWh on 14 October;
  its previous-session change is -0.073. Both differences use fixed deliveries,
  with missing quotes propagated. Seasonal values remain monthly strips.

The output is a partial evidence pack for supervised analysis, **not suitable for
unattended EOD drafting**. JSON declares this explicitly. Price benchmark,
publication time, approved model vintages, storage definitions, crowdedness scale
and weather issuance remain unresolved; stale/unverified fields carry local
status flags in addition to the shared quality lists. Schema 2 intentionally
changes forecast nesting and curve labels to prevent ambiguous consumption.

Review validation: nine offline tests passed; the fresh 14 October extraction
and deterministic replay passed, with no retrieval/metadata errors and valid
source references. Publication lookahead and replay-cutoff rejection checks
passed. The revised JSON is 11,813 bytes; raw snapshots retain precision. NWE5
sendout is 187.4101 mcm on 13 October, seven-day average 199.8080 and week-on-week
average change -5.8214 mcm per daily period. Germany HDD forecast mean for
15–21 October is 7.1237 C degree-days, with issue time still unverified.
QA ratio equality was checked on all five available sessions from 7–13 October
(maximum error zero); exact model/QA responses are retained in
`outputs/eod/source-validation_20261014-18/eod-review-model-evidence.json`. Basis SHA-256 is unchanged from below;
no Basis code or pre-existing staged entries were modified.

Read-only source audit completed 15 October 2026 before implementation. The
existing `basis/extract.py`, README, launcher and workbooks were left unchanged.
No packages, external repository scripts, dashboards or Shooju records were changed.

Run from `gas-reporting` with the workspace interpreter:

```powershell
$env:PYTHONDONTWRITEBYTECODE = '1'
& 'C:\Users\martell.brighten\Documents\repos\.envs\env1.0\python.exe' -m eod 2026-10-14 --output outputs/eod/eod-example.json
```

Use a new filename on every run. This writes compact JSON plus
`outputs/eod/eod-example.snapshot.json`, containing full-precision retrieved points,
metadata, exact archive cutoff, errors and extraction timestamp. Outputs must
resolve inside `outputs/eod/`, whose generated contents are ignored by Git.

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
& 'C:\Users\martell.brighten\Documents\repos\.envs\env1.0\python.exe' -m eod 2026-10-14 --replay "outputs/eod/<saved-report>.snapshot.json" --output outputs/eod/eod-replay.json
& 'C:\Users\martell.brighten\Documents\repos\.envs\env1.0\python.exe' -m unittest discover -s eod/tests -v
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
Historical `retired artifact validate_json.py` results below are retained provenance; that
helper targets the retired root extractor and is not a current entry point. Use
`-m basis` with the approved interpreter and `basis/tests` for current checks.
The historical run passed, including readable/JSON output, both archived vintages,
balance reconciliation, contributions, price differences and missing inputs.
The six EOD offline tests and live historical extraction/replay passed. Final
example: `outputs/eod/source-validation_20261014-18/eod-verified.json` (8,149 bytes), with adjacent raw snapshot.
Basis script SHA-256 remained
`F1EC6C33374E877EBBB18C748B3C36967819DB5BA6461C3AE59361C7B49B8EF8`.

Task branch: `feature/ttf-eod-extractor`. Initial branch was unborn with unrelated
Basis files already staged and further unstaged edits. Preserve that index/work
tree; do not include them in an EOD commit. No remote publication was authorised.
Git author identity was found in norway-gas-routing's local Git configuration
and reused through command-scoped settings for the isolated EOD commit. No Git
configuration or external repository was changed. Commit scope is limited to
`eod/extract.py`, `test_eod.py` and this source audit.
