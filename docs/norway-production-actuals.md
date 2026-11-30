# Forecast snapshot and observed-data boundary

Active Production methodology: [Norway dashboard specification](NORWAY_DASHBOARD_SPEC.md). It supersedes earlier dated-calendar review calculations below; historical evidence remains unchanged.

Live actuals are **enabled** for the nominated daily Shooju aggregate, validated
empirically against the dashboard's existing Gassco-scope Tracking measure.
This does not establish wider NPD saleable-production scope. Monthly field
observations are also enabled through the separate NPD/Shooju boundary below.
Descriptive metadata is advisory; unknown gas-day, destination and
publication characteristics remain unverified.

| Value / source | Definition, frequency, units | Current use / outstanding evidence |
|---|---|---|
| `Production mcm_d!HN466`, original production workbook | November monthly net Gassco-scope forecast, mcm/d | Accepted forecast; original hash and dated maintenance calendar retained. Registration time is a capture date, not a verified publication date. |
| Flows `Tracking!B:K` and reconciled `M:P` | Date-labelled sums of destination observations; mcm/d proxy | Frozen workbook fallback, explicitly labelled. 1 Nov 322; 2 Nov 325. Never labelled latest Shooju production. |
| `teams\natural_gas\EU_dashboard\norwegian_imports_actual` | Shooju / Gassco; daily mcm; metadata describes Norwegian pipeline imports | Enabled after 31-date Tracking comparison across October/November, including separately verified revisions. Wider production scope and physical gas-day semantics remain unverified. |
| `gassco\Zeebrugge`, `Dunkerque`, `Emden`, `Dornum`, `Easington`, `Fields_Delivering_into_SEGAL`, `StFergus`, `St_Fergus`, `Nybro` | Workbook source expressions; inspected Gassco metadata describes intraday actual export volumes in mcm | No new aggregation enabled. Workbook `@A:d` expressions and alternate St Fergus names need a verified aggregation/overlap/day rule before replacement with a production series. Missing terminals cannot be filled with zero. |
| `teams\natural_gas\EUR\NO\gassco_total` | Monthly bcm **forecast**, energy_aspects; exports / gas supply to Europe | Publication check only, unsuitable for daily observed production. |
| `teams\natural_gas\EUR\NO\production_total` | Monthly bcm production series | Not a verified daily actual. |
| `NPD\monthly_total\Gas - saleable` | Monthly saleable production bcm, Norwegian Petroleum Directorate | Compatible reported monthly production definition, different national boundary/frequency from pipeline deliveries. Not substituted into daily chart. |
| `NPD\monthly_by_field\marketed_production`, `gas-saleable` aspect | NPD monthly field saleable production bcm, accessed through Shooju | Enabled for exact provider field identities and complete workbook-mapped groups. Completed-month observations replace corresponding workbook estimates; missing mappings retain explicitly labelled workbook evidence. No substitution into the national daily actuals. |
| Saved Gassco events and daily maintenance profiles | Capacity restrictions, independent cutoff | Existing Maintenance page and workbook-derived calendar unchanged. Capacity is not observed lost gas. |
| Flows / Reviews | Original flows workbook formulas / saved immutable run evidence | Protected flow arithmetic unchanged. Saved replay has no provider reads. |

The original two-date audit remains under
`outputs/norway_review/actuals-integration_20261103-01/`. The broader acceptance receipt,
original metadata, exact requests, source hashes and comparison CSV are under
`outputs/norway_review/actuals-alignment_20261103-01/`.

The current workbook contains only 1–2 November. Registered October Tracking
snapshots extend comparison to **31 dates: 1–29 October and 1–2 November**.
At the 3 November 13:43:11 UTC query, 29/31 dates (93.55%) match within 1e-8 mcm/d,
also at the workbook's hundredth precision. Values are compared unchanged;
display rounding does not explain either remaining difference.

| Date | Workbook | Latest Shooju | Shooju minus workbook | Earlier provider vintage |
|---|---:|---:|---:|---|
| 29 Oct | 335.69 | 335.59 | -0.10 | 30 Oct 09:41:00 reproduces 335.69 |
| 1 Nov | 322.00 | 322.00 | 0.00 | Same labelled date |
| 2 Nov | 325.00 | 322.89 | -2.11 | 3 Nov 11:03:21 reproduces 325.00 |

Both differences are independently checked provider revisions. Current-vintage
MAE is 0.071290 mcm/d, maximum absolute difference 2.11, bias -0.071290
(Shooju minus workbook). No provider dates are missing within the comparison set.
Workbook coverage omits 30–31 October; those provider-only dates are not scored.
Shifting provider dates by -1/+1 days raises MAE to 6.0383/5.7987 mcm/d.
All 31 dates are accounted for, with no unexplained systematic discrepancy.

The 4 November 2026 read reproduced those alignment statistics. A separate live
November capture at 09:59:14 UTC advanced the complete observation cutoff to
**3 November: 324.20 mcm/d** (1 November 322.00; revised 2 November 322.89).
Against the exact same forecast and daily calendar, MTD became **323.03 mcm/d**,
with a calendar-only conditional outlook of **333.992500 mcm/d** and target
**-3.881673 mcm/d**. Matching saved unknown-maintenance risk evidence was absent
for this advanced cutoff; the allowance remains explicitly unquantified. These
are real observations, separate from the earlier synthetic 3 November example.
The original frozen review retains its original maintenance/actuals vintage and
**336.974909 / -0.899265 mcm/d** outlook/target. See the dated comparison,
immutable actuals capture and before/after demonstration in
`outputs/norway_review/actuals-alignment_20261104-01/`.

## Monthly field observations (26 November 2026)

`norway/field_actuals.py` uses the established marketed-production catalogue,
restricted to field-level natural gas in bcm. Returned SIDs, monthly frequency,
actual lifecycle, Norway geography and saleable-gas aspect are checked before
use. Source monthly bcm is converted to mcm/d using that month's calendar days.
All members of an existing workbook field/group mapping must be present for
each aggregated month; missing values are never replaced by zero. The current
review month, future months and explicit forecast-start periods are excluded.

The opening actuals request loads fields once per session/date context;
**Refresh actuals** explicitly retries both boundaries. Navigation and field
edits do not issue new provider calls. Source errors retain dated source evidence
and disclose the fallback. Saved replays do not fetch. Source-content changes
invalidate field recommendations while retaining the original workbook baseline.

The live read at 10:26 UTC on 26 November returned 139 field identities.
Duva's latest reported observation was September 2026: 0.102757 bcm,
or 3.4252333333333334 mcm/d, from
`NPD\monthly_by_field\marketed_production\duva\gas-saleable`.
Its October workbook value, 3.1535761486627827 mcm/d, remains a non-independent
workbook estimate/last forecast. Field history text and hover identify these
separately, including whether reported values came from Shooju or the workbook's
dated `NPD_raw` cache. Retrieval/storage-as-of timestamps are retained; original
publication vintages and finality are not inferred from the word "actual".
The chart legend now calls modelled history **Workbook estimates**, not
"Estimated actuals". August values for Duva, Dvalin and Troll matched the
workbook's NPD raw volumes exactly in the bounded overlap spot-check.

## Behaviour

`production_actuals.py` uses an explicit empirically accepted SID contract.
Source identity, daily frequency, numeric units and date/value integrity remain
required. Original descriptions are retained, without treating incomplete scope
metadata as a blocker to a convincing same-date Tracking match.

Labels remain unchanged. The adapter conservatively excludes the current UTC
calendar date, future dates and explicitly partial points. This is a cutoff
convention, not a claim about the physical gas-day start. No guessed timezone
or network boundary enters the calculations.

With a verified mapping, one session-opening refresh uses the full reporting
month (including overlap for revisions), subject to a 60-minute successful-cache
TTL. Rerenders/navigation never recheck that TTL. Explicit Refresh actuals may
fetch again. Immutable JSON captures under the Git-excluded review `.state`
contain request parameters, full original metadata and dated values, retrieval
time, optional source publication timestamp, missing/excluded dates, previous
snapshot identity, revisions and content hashes. Retrieval is never called
publication. Conflicting duplicates, malformed values, incompatible frequency/
units/identity and empty/truncated responses fail closed and retain the last success.
No carry-forward, monthly-to-daily reinterpretation or intraday averaging occurs.

Actuals attachment uses the existing conditional forecast engine and exact pinned
workbook calendar. Forecast/draft origin stays separate from observed cutoff;
flows and the workbook path are not recomputed from live events. Matching-horizon
maintenance history is first read **offline**, with one bounded live retrieval
when exact horizon evidence is missing. Missing horizon evidence is flagged,
not relabelled as measured zero risk or calibrated by the actuals feed. The
provisional 50% conversion remains unchanged. The national observed-rate
carry-forward term and recovery-fraction controls were removed on 4 November;
only dated incremental known gas changes are accepted against the pinned path.
As observations advance, dated analyst assumptions retain their original audit
window and apply only on surviving future dates. Loss volumes already spread
uniformly by the existing engine retain that daily rate; consumed losses are not
moved onto later dates. This is exposure accounting, not a new loss forecast.

The dashboard retains its accepted forecast across file changes and browser
sessions. Settings → **Reload forecast** is deliberate; existing Register / Use
selected snapshot controls remain. Accepted bundles are append-only under
`.state/forecast_bundles`. Forecast date falls back to the labelled local capture
date when source publication is unknown. Saved refreshed reviews embed the exact
actuals capture; reopening disables refresh and does not transplant newer values.

Missing maintenance-horizon evidence is explicitly unquantified on Production;
the full adjustment and outlook are incomplete until required maintenance
components are quantified. A partial subtotal is audit evidence, not a target.
The frozen original
November handoff and later intraday capture are tested separately: 16 versus 14
mapped fields, with the same monthly baseline but different dated source paths.

Field actuals still require independently matched field identity and provenance.
This integration adopts no new production definition or forecasting method.

## Maintenance-adjusted requirement (4 November repair)

For month length N, complete observed dates E and future dates R, the adjustment
is `sum(actual[d] - pinned_daily[d] for d in E)/N + sum(known_change[d] for d in R)/N
- sum(additional_unknown_gas_loss[d] for d in R)/N`. The outlook is the unchanged
workbook monthly forecast plus this adjustment. Selected monthly field edits
implement it; unallocated residual is adjustment minus selected edits. The
same-day observed-rate diagnostic is never extrapolated over future dates.

Later daily maintenance profiles had changed the Oseberg/Åsgard monthly means;
they were rejected against the workbook but then omitted from its daily shape.
Live opening now recovers only a unique complete saved profile matching each
embedded monthly source, retaining capture hashes. Missing or ambiguous matches
leave the requirement incomplete. The original calendar is shown for all days
on the chart. Latest schedules do not rewrite it. Historical replay is not repaired
or refreshed in place; original saved results remain evidence of their old method.

A new live actuals cutoff makes at most one bounded attempt to load its missing
exact historical risk horizon. Navigation never retries; explicit maintenance
retry uses the actuals cutoff and preserves the calendar. Risk evidence identity
is part of the assessment cache and derived run identity, so a successful retry
appears even when the actuals capture itself has not changed. When a prior
allowance exists but current-cutoff risk remains missing, the risk panel offers
it only as an explicitly dated sensitivity. That selection leaves the current
requirement incomplete; it never substitutes a historical allowance silently.

At the approved 4 November 13:08 actuals capture, 1–3 November values are
322.00, 322.89 and 327.39 mcm/d. The recovered same-day baseline is
326.911673 mcm/d, versus actual MTD 324.093333: diagnostic −2.818340, realised
monthly contribution −0.281834. Exact 27-day archives give a 3.304370 mcm/d
seasonal capacity envelope; provisional 50% gas loss contributes −1.486966
mcm/d over November. The subtotal is −1.768800 **before unresolved incremental
known gas impact**. It is not a complete adjustment. Independent field concerns
remain available; optional balancing is withheld. The prior −0.899265 result
is historical evidence, not an expected result of the repaired calculation.

Daily arithmetic, source receipts, sensitivities and validation are in
`outputs/norway_review/maintenance-residual_20261104-01/report.md`.


## Approved acceptance amendment (5 November 2026)

Unquantifiable incremental known-maintenance gas effects are excluded from the
numerical adjustment and retained as identified risks for analyst judgement.
They are not verified zero losses and do not block a quantified requirement.
With a valid pinned daily baseline and future unknown allowance, the requirement
is realised-days monthly difference + defensibly quantified incremental known
changes - additional future unknown gas loss. Selected monthly field edits
implement that requirement; signed unallocated residual may remain in either
direction. Explicit dated zero, recovery or extra-loss assumptions remain
editable and removable; none is silently selected. No operating persistence.

This supersedes the earlier acceptance rule requiring every material known
impact to be quantified. Historical reports remain evidence of the former rule.
Missing/ambiguous embedded workbook daily deductions or missing unknown-risk
evidence remain separate integrity limitations; no flat daily path or old
workbook path is substituted. The 5 November workbook is distinct from the
original 2 November workbook. Recovery searches saved daily captures for the
same reporting month and accepts only a unique path matching embedded means.

Production exposes all accounting-eligible field controls, conditional ranges,
manual alternatives and a partial waterfall even when a baseline is unresolved.
Fields can apply signed monthly edits directly to the same draft, including
changes below 0.05 mcm/d. Discovery-only cases retain their accounting exclusions.
See `outputs/norway_review/balancing-workflow_20261105-01/report.md` for run evidence.

Re-registering a byte-identical production workbook with a changed flows file
retains the earliest registered production cutoff for profile recovery. Its
validated daily path is not replaced by the later registration timestamp.
