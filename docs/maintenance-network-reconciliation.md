# Known maintenance: network and workbook reconciliation

The [standalone maintenance model](maintenance-shadow-contract.md#standalone-maintenance-model-provisional-contract-01)
exposes this workflow's known-loss calculation, asset capacity schedules and
vintage comparisons to Python consumers. See the [model checkpoint](maintenance-model/STATUS.md)
for the retained replay and forecasting evidence.

## 27 November 2026 robust adjustment

The D7A treatment now admits duration-only revisions of reviewed events
automatically. The seven-feed reference is the validated current workbook
total, not the approval-time 14.681454 mcm/d. Troll `2026-380` revision 002
uses its notified 17.0 mcm/d unavailable capacity provisionally, with the
16.0 sensitivity. The rules and the uncertainty classes are in the
[shadow contract](maintenance-shadow-contract.md#input-uncertainty-classes-27-november-recommendation).
Decisions and evidence are in `STATUS.md`.

## 26 November 2026 approved scope extension

The analyst approved the same conditional D7A local-feed assumption for
Sleipner `2026-379` revision 002: 6.1 mcm/d unavailable from 24 November
05:00 UTC to 26 November 05:00 UTC, with technical capacity 13.2 and
available capacity 7.1 mcm/d. The workflow admits this exact notice alongside
`2026-378` revision 001, using the existing interval and overlap engine.
Dates, capacities, revisions and the seven-feed reference are checked before
applying the assumption. Unreviewed changes remain unresolved. Meter and
gas-volume attribution remain conditional; transit remains excluded.
See the [dashboard checkpoint](norwegian-review.md) for the current calculation.

## 23 November 2026 dashboard follow-up

**Decision at that checkpoint.** The analyst approved D7A for Sleipner notice `2026-378`
revision 001 for decision support. The conditional November waterfall now
includes this stream. The source trace and the block described below record
the review before approval.
[Approved waterfall and daily stream ledger](../outputs/norway_review/maintenance-workflow_20261118/sleipner-2026-378-approved-waterfall.json)

The active registration `2ab7f5df804fecdcafea99e23d6fb9ec3ac3501c98fe0b42b91c9cfcdd8209a9`
matches both default file hashes. In **Norwegian production model.xlsx**,
`Production mcm_d!E466` identifies November 2026 and `HN466` caches
**320.2043019720236 mcm/d**. Its formula is
`=HG466-BC466-EB466-FD466-FF466-CK466-FS466-EQ466-CG466-EB466`. The
embedded file save and local capture times are 09:36:36 and 09:45:57 UTC on
23 November. The established reader reproduces the aggregate, including the
workbook's repeated EB subtraction. `HP466` is cached source MTD
322.537826087 mcm/d. The flows workbook was saved 16 November at 09:46:31 UTC
and registered with the production workbook on 23 November. Its
`Forecasts!D135` identifies November, and `E135` pulls its independent
Gassco upload cache by INDEX/MATCH for 324.058912291 mcm/d.

`ui_session.current_workbooks` previously treated unchanged default-file hashes
as evidence that the selected session bundle matched those defaults. This let
an explicitly selected older snapshot survive **Reload forecast**. The reload
now checks the selected bundle's source hashes. Initial reproduction already
selected the latest registered pair.

The 23 November verification captured actuals through 22 November at
10:37:32 UTC and Gassco notices at 10:37:35 UTC. The capture contains 129
capacity-series records and 33 adjudicated notices. All 21 capability
series returned successfully. MTD averages **320.621818182 mcm/d**. The chart
and waterfall use the same merged stream ledger and represented actual dates.
The known-loss timing change for quantified restrictions is
**+2.367324154 mcm/d**, with MTD and remaining planned/announced loss rates of
28.927329913 and 20.049864334 mcm/d. The future-unknown rate of
0.728125 mcm/d over eight remaining days contributes **−0.194166667 mcm/d**
on a monthly basis.

Sleipner **2026-378 rev 1** is an active unplanned record in Gassco's Fields and
Processing Plants table. From 22 November 05:00 to 23 November 05:00 UTC,
technical/available/unavailable capacity is **13.2/7.7/5.5 mcm/d**.
`maintenance_workflow.calculate` admits the triplet but has no approved
production mapping for the notice's host and connected streams. The old
message came from the archived inactive-node description. It now identifies
the live notice. The workbook's Sleipner field column cannot establish the
notice's full compatible feed, binding loss or incremental overlap. The known
waterfall contribution, conditional outlook, target and remaining adjustment
remain unavailable. Inactive points and identified export-route effects stay
outside that completeness block. The 18 November capture had no such active
Sleipner notice.

| Oslo date | Troll | Ormen Lange | Visund | Shown daily loss (mcm/d) |
| --- | ---: | ---: | ---: | ---: |
| 20 Nov | 45.681 | 5.520 | 13.112 | 64.313 |
| 21 Nov | 44.931 | 5.520 | 13.112 | 63.563 |
| 22 Nov | 19.931 | 5.520 | 13.112 | 38.563 |

Troll's maintenance-free reference is 132.980687 mcm/d and its technical
capacity 137.3 mcm/d. The binding 2026-375, 2026-375-A and 2026-375-B
intervals have 87.3, 88.3 and 121.3 mcm/d available. On 21 November the
first two bind for 6 and 18 hours respectively. On 22 November the second
and third bind for 6 and 18 hours. The overlapping 375-B record begins
during 375-A and contributes only when it becomes binding. Ormen Lange
2026-259 binds at 16.9 against Q=22.420478 and C=22.9. Visund 2026-367
binds at zero against Q=13.112 and C=13.2. Both bind throughout these three
days. Nyhamna has zero incremental plant loss on these dates in the
surviving-feed ledger. Routing displacement stays outside the production sum.

Holding the workbook and 22-date observation window fixed, the 18 November
notice snapshot yields 18.632478 mcm/d on each of those dates. The newer
notice snapshot gives the three totals above with either registered workbook.
The spike reflects the subsequently captured Troll notice family and its
revisions. Chart stacking obscured the accounting split and did not inflate
the sum. The combined trace uses one copy of the merged profile. A failed
live read can retain compatible dated operational evidence with its original
timestamps. Without a verified capture, the review does not use the research
inventory as today's schedule. Settings **Update external data** explicitly
refreshes the physical workflow's notice capture.

The current AppTest replays the fresh provider responses through the dashboard
and checks the workbook reference, both maintenance chart views, actuals refresh,
maintenance retry and Settings external refresh. The 15 focused presentation
and loading tests passed, including field selection, edits, removal and reset.
The 18 November backend
reproduces exactly from its original captured inputs. All 29 evidence hashes
in its manifest still match. The older v10/v11 runner needs the missing
`norway-2026-11_2026-11-12_09-15.json` export. A separate legacy dashboard
test still expects a 320 px production chart where the existing chart uses 340 px.

[23 November source capture](../outputs/norway_review/maintenance-workflow_20261118/follow-up-20261123-sources.json) ·
[Workbook trace, interval and stream ledgers, waterfall and Plotly evidence](../outputs/norway_review/maintenance-workflow_20261118/follow-up-20261123-results.json)

### Sleipner notice 2026-378

Revision 001 is a Gassco **Gas production field unavailability** record in
**Fields and Processing Plants**, with reason **Corrective maintenance** and
market participant EIC `21X-NO-A-A0A0A-2` (Gassco AS). The stored field
`affected_asset_or_unit` reads `Sleipner`. The matching three source series
share the interval 22 November 05:00 to 23 November 05:00 UTC and the 13.2,
7.7 and 5.5 mcm/d capacity triplet. The source gives no affected train,
metering point, feed allocation or inlet versus sales-gas basis for the triplet.
[Gassco notice](https://umm.gassco.no/details?id=5b52ad36-179d-4648-896f-e21121e535f2)

The Directorate ties Sleipner Øst, Gungne, Sigyn, Gudrun and Gina Krog to
Sleipner A, with Vest and Utgard using Sleipner T for processing. Loke and
Alfa Nord are parts of the Sleipner Øst development. Equinor confirms Eirin's
export route through Gina Krog and Sleipner A. Gassled §3.5.6 defines D7A on
the local export pipes from Sleipner A and D7B at the riser's bypass junction.
The figure distinguishes Sleipner production from Troll and transit paths.
Gassco's network also shows Langeled arriving from Nyhamna at Sleipner.
[Directorate field description](https://factpages.sodir.no/en/field/PageView/All/43478) ·
[Sleipner Vest](https://www.norskpetroleum.no/en/facts/field/sleipner-vest/) ·
[Eirin first gas](https://www.equinor.com/no/nyheter/20260505-eirin-feltet-produksjon) ·
[D7 metering boundaries](https://gassco.eu/wp-content/uploads/2026/01/Gassled-Terms-and-Conditions-01.01.2026-with-Appendices.pdf#page=106) ·
[Gassco network](https://gassco.eu/en/about-us/where-we-are/pipelines-and-platforms/)

The seven local workbook components all enter HN once. Their
maintenance-free references are SLEIPNER `BP466` 3.421315, GUNGNE `DG466`
0.240056, GUDRUN `DF466` 1.780116, SIGYN `ED466` 0.027537, GINA KROG
`AI466` 7.362030, UTGARD `FQ466` 0.412400 and EIRIN `GR466` 1.438000 mcm/d.
`BQ466` and `BR466` have no current values. `BP466` retains its 1.9 mcm/d
addition and the accepted reference neutralises the 0.183333 mcm/d deduction
in `BS466`. The combined candidate reference is 14.681454 mcm/d. The
individual Sleipner workbook line alone is below 7.7 mcm/d and cannot establish
headroom for the host.

None of those seven fields belongs to any currently quantified stream.
During the notice, overlapping restrictions include Ormen Lange `2026-259`
(16.9 available), Troll `2026-375-B` (121.3 available), Visund `2026-367`
(zero available), and Nyhamna `2026-93` (60 available, all in mcm/d).
The Nyhamna ledger shows surviving feed 41.212124 mcm/d and zero incremental
plant loss through the notice window. Dornum `2026-136` has zero unavailable
exit capacity. These records account for their own upstream streams. The
riser topology gives no event-date allocation of surviving Troll or Langeled
gas to the restriction. The ledger cannot establish that overlap removes
Sleipner's possible incremental loss.

**D7A scenario evaluated before approval.** If the notice limits only the local marketed
host stream and the listed fields are its complete feed, applying the existing
equation with alpha=1 yields `min(14.681454,13.2)-min(14.681454,7.7)=5.5`
mcm/d during the 24 hours. The formula's loss range at that basis is 0–5.5
mcm/d for the isolated notice, depending on compatible throughput. This case
has 18 restricted hours on 22 November and six on 23 November in Oslo time.
Daily increments are therefore 4.125 and 1.375 mcm/d. With the 22-date cutoff
that adds `(8/30)*(4.125/22-1.375/8)`, or **+0.004167 mcm/d**, to the
known waterfall effect. The single-entry case gives known **+2.371491**,
future unknown **−0.194167**, outlook **322.799142** and residual **+2.594840**
mcm/d with zero selected field edits.

Before approval the authoritative replay kept known effect, outlook and residual
unavailable. The 11:13:21 UTC actuals read matched all 22 complete observations
from the preserved snapshot; there is no later complete observation for this
replay. The workbook, all 29 original evidence hashes and the Git index
were checked.
[Accounting and replay evidence](../outputs/norway_review/maintenance-workflow_20261118/sleipner-2026-378-accounting-check.json)

**Approved conditional calculation.** The Production waterfall and Maintenance
detail identify the local D7A export assumption and α=1.00. The notice ledger
retains Gassco's original asset and unplanned classification, a null confirmed
physical attribution, and the modelled allocation. The seven-field reference
is read at workbook precision. The interval ledger adds **4.125 mcm/d** on
22 November and **1.375 mcm/d** on 23 November. All other stream ledgers
match the pre-approval replay. With 22 observed days, known losses average
**29.114830 mcm/d** over the observed days and **20.221739 mcm/d** over the
eight remaining days. The resulting known contribution of **+2.371491 mcm/d**
and future allowance of **−0.194167 mcm/d** give a conditional outlook of
**322.799142 mcm/d** and a remaining adjustment of **+2.594840 mcm/d**
with zero selected field adjustments. Gassco's event-to-meter relationship
remains unresolved. Another active Sleipner restriction, a revised scope or
an unavailable approved feed reference requires separate review.

A fresh read on 23 November retrieved actuals at **11:40:16 UTC** and
notices at **11:40:18 UTC**. The latest complete actual remained 22 November.
All 129 Gassco series agreed by identifier, metadata and hourly values, and
all 21 capability series agreed with the earlier capture. The provider
returned the notice series in a different order, giving the raw response a
different snapshot ID. The daily profile and six waterfall steps matched
exactly across the two captures.
[Fresh source capture](../outputs/norway_review/maintenance-workflow_20261118/sleipner-2026-378-refreshed-inputs.json)

**Chart-height check.** The isolated assertion still expects 320 px.
The 12 November verification records a 224 px plot area in both panels.
The chart helper reserves 24 px above and 92 px below it, giving the
existing 340 px figure. This expectation predates the 23 November chart
changes. Fourteen focused loading and presentation tests passed in this
follow-up. The older v10/v11 replay's missing 12 November export remains a
separate fixture issue.
[12 November render checks](../outputs/norway_review/production-ui_20261112/correction-render-checks.json)

## Active workbook-reference workflow (18 November 2026)

The authorised Production workflow now uses the consolidated interval backend.
The dated sections below preserve earlier research conclusions under their
original inputs; they do not describe the current dashboard implementation.
Evidence: [review](../outputs/norway_review/maintenance-workflow_20261118/review.md),
[results](../outputs/norway_review/maintenance-workflow_20261118/results.json),
[verification](../outputs/norway_review/maintenance-workflow_20261118/verification.json).

`maintenance_references.workbook_references` reconstructs maintenance-free
monthly expected field rates by neutralising separate maintenance terms through
the existing workbook expression evaluator. Manual offsets, caps, decline and
other inputs stay in force. Troll's active regression maintenance input is
neutralised and its helper is reevaluated; the regression itself is preserved.
Where no separate term is demonstrated, the existing field forecast is Q.
A group requires every mapped constituent. Oseberg's incomplete workbook group
retains its labelled historical P90 exception; licence output is not allocated
to the full node. Historical P90 diagnostics retain current quality gates and
actual source dates, with no scoring on the protected holdout.

At merged restriction intervals, the existing physical engine calculates
`max(0,min(Q,C)-min(Q,A))`. Overlaps are resolved before loss; signed releases
require an identifiable capacity state. Rich-gas groups retain alpha=1 centrally
and 0.9/1.0/1.1/1.2 sensitivities. This is an explicit inlet/marketed assumption,
not a measured conversion. The monthly Q is constant within intervals, not a
synthetic daily workbook forecast. Source inconsistencies are not repaired.

The central profile contains disjoint own-production groups for Dvalin, Visund,
Ormen Lange, Oseberg, Troll, Asgard, Kristin and Njord. Nyhamna contributes only
additional loss after surviving upstream feeds and is zero in this capture.
Shared field membership is checked. Additional induced gas-lift/corridor losses
are outside this conditional own-entry scenario. St Fergus/export displacement
and Dornum remain separately attributed route risks. New unsupported production
restrictions remain unknown; no arbitrary fixed80 is applied to plants or exits.
Only the existing reviewed direct-stream reserve fallback remains eligible.

For the 17 observed dates through 17 November: MTD is 327.853529412, workbook HN
324.058912291, known loss rates 23.407087617 MTD and 19.302293190 remaining.
The resulting known change is `13/30*(23.407087617-19.302293190)` =
**+1.778744252 mcm/d**. It combines scheduled and already-announced unplanned
events once. Realised losses are already contained in MTD; neither a full-month
substitution nor the old known-maintenance adjustment is added.

The existing exact 13-day historical estimator returned 1.804583333 mcm/d of
additional unknown capacity exposure. Its existing 50% production-loss
assumption gives **-0.390993056 mcm/d**, weighted by 13/30 once. If exact-horizon
history is unavailable, the authorised deterministic fallback pools same-season
classified daily exposure, including zeros and one longest complete window per
historical month; at least three eligible months are required. No current-year
holdout outcomes are used. Missing history produces an unavailable component.
This fallback is tested but is not used in the fresh capture.

Thus the conditional full-month outlook is **329.241280608 mcm/d**, or
**+5.182368317** versus the unchanged workbook. Analyst-selected monthly field
effects reduce that residual once without altering the outlook. No forecast is
automatically applied or persisted. Daily/category/notice profiles, source
attempts, raw responses, conversions and original v11 evidence remain available
for future analysis through the [backend contract](maintenance-shadow-contract.md).

Fresh approved reads succeeded for actuals, Gassco and all 21 capability sources.
The latter still end in August, with September/October missing: successful
retrieval does not imply a new observation. Registered workbook bytes match the
current files and predate the fresh actuals/notices. Publication vintages are
qualified independently. Pinned v10/v11 definitions reproduce exactly; changes
from their P90 subsets arise from workbook Q, explicit central rich groups and
the advanced actual cutoff, not forced regression matching.

## Preserved earlier reconciliation

Review cutoff: **2 November 2026**. Local saved evidence only; public references below were supplied in the task and were not fetched. Production workbook SHA-256: `a943ea6012687e2bd6644f62e690e96b5f8e69fc1c76f5c3a9c101faa1108e89`.

**Interpretation.** Capacity availability is an asset envelope, not realised field gas lost. The 16 reproduced field net formulas redistribute maintenance already included in the monthly workbook. Their combined remaining-versus-elapsed production-rate change is +16.066964 mcm/d (+13.116964 Oseberg, +3.25 Åsgard, −0.30 Dvalin). This is not a full-month increment. The workbook monthly mean remains 337.874173 mcm/d. Recovery is conditional, not confirmation of restart.

The selected extra known adjustment defaults to no extra deduction; the physical unmatched effect remains **not determined**. Future unknown maintenance is a different portfolio scenario: 3.259124 mcm/d remaining capacity × provisional 50% gas-loss share × 28/30 = −1.520925 mcm/d full-month effect. That share is never applied to all known events.

## Event links (all 11 saved records)

The same field recovery appears on each relevant event row for traceability; **do not sum these rows**. A field-level formula is evidenced; a structural association alone does not establish a dated event's causal gas loss. Full source IDs, revisions, dates and cells are in `event-network-mapping.csv` in the evidence handoff.

| Event / published | Asset and network level | Workbook link | Status / unresolved increment |
|---|---|---|---|
| 2026-259 / 2026-10-29 | Field → Nyhamna processing (user-supplied structural reference) | Production mcm_d!BJ466 → Production mcm_d!BI466 | Workbook field link evidenced; shared plant allocation unverified. Extra physical effect not determined. |
| 2026-222-A / 2026-10-22 | Field → Åsgard Transport → Kårstø (user-supplied structural reference) | Production mcm_d!AG466 → Production mcm_d!AF466 | Workbook field link evidenced; dated corridor routing unverified. Extra physical effect not determined. |
| 2026-69 / 2025-01-14 | Receiving terminal / exit; Norwegian upstream allocation unresolved | No unique direct net deduction established | Capacity triplets evidenced; field/corridor mapping unknown. Extra physical effect not determined. |
| 2026-358 / 2026-10-30 | Field / host → OGT corridor (user-supplied structural reference) | Production mcm_d!U466 → Production mcm_d!Q466 | Workbook link evidenced; event-family attribution plausible but unverified. Extra physical effect not determined. |
| 2026-358-B / 2026-11-01 | Field / host → OGT corridor (user-supplied structural reference) | Production mcm_d!U466 → Production mcm_d!Q466 | Workbook link evidenced; event-family attribution plausible but unverified. Extra physical effect not determined. |
| 2026-362 / 2026-11-01 | Field; shared host and export path not reconciled in saved inputs | No unique direct net deduction established | Event identity evidenced; incremental workbook production mapping unknown. Extra physical effect not determined. |
| 2026-358-C / 2026-11-01 | Field / host → OGT corridor (user-supplied structural reference) | Production mcm_d!U466 → Production mcm_d!Q466 | Workbook link evidenced; event-family attribution plausible but unverified. Extra physical effect not determined. |
| 2026-361 / 2026-10-30 | Receiving terminal / exit; Norwegian upstream allocation unresolved | No unique direct net deduction established | Capacity triplets evidenced; field/corridor mapping unknown. Extra physical effect not determined. |
| 2026-93 / 2026-10-19 | Shared processing: Ormen Lange / Polarled feeds (user-supplied structural reference) | No unique direct net deduction established | Structural association supplied; dated binding production effect unknown. Extra physical effect not determined. |
| 2026-360 / 2026-10-30 | Shared processing facility; Åsgard Transport association supplied | No unique direct net deduction established | Structural association supplied; dated binding production effect unknown. Extra physical effect not determined. |
| 2026-170 / 2026-10-08 | Field; downstream host / route not reconciled in saved inputs | Production mcm_d!BY466 → Production mcm_d!BX466 | Workbook field link evidenced; host attribution unknown. Extra physical effect not determined. |

## Direct workbook identities

Each daily gas-model deduction is evaluated through its original net formula (including clipping and existing manual offset once). Centred daily deviations are added once per unique +1 net national contribution. Facility and upstream-route profiles are excluded from independent national summation. Values below are monthly gas-model deductions, not inferred conversions from the public asset-capacity events.

| Field | Embedded deduction | Matched daily mean | Deduction → net cell | Monthly source |
|---|---:|---:|---|---|
| OSEBERG | 1.032500 | 1.032500 | Production mcm_d!U466 → Production mcm_d!Q466 | maintenance!C97 |
| AASTA HANSTEEN | 0.000000 | 0.000000 | Production mcm_d!AD466 → Production mcm_d!AC466 | maintenance!D97 |
| ÅSGARD | 0.216667 | 0.216667 | Production mcm_d!AG466 → Production mcm_d!AF466 | maintenance!E97 |
| GINA KROG | 0.000000 | 0.000000 | Production mcm_d!AJ466 → Production mcm_d!AI466 | maintenance!G97 |
| GULLFAKS SØR | 0.000000 | 0.000000 | Production mcm_d!AO466 → Production mcm_d!AN466 | maintenance!H97 |
| HEIDRUN | 0.000000 | 0.000000 | Production mcm_d!AR466 → Production mcm_d!AQ466 | maintenance!I97 |
| HEIMDAL | 0.000000 | 0.000000 | Production mcm_d!AU466 → Production mcm_d!AT466 | maintenance!J97 |
| KRISTIN | 0.000000 | 0.000000 | Production mcm_d!AX466 → Production mcm_d!AW466 | maintenance!K97 |
| KVITEBJØRN | 0.000000 | 0.000000 | Production mcm_d!BA466 → Production mcm_d!AZ466 | maintenance!L97 |
| MARTIN LINGE | 0.000000 | 0.000000 | Production mcm_d!BD466 → Production mcm_d!BC466 | maintenance!M97 |
| NORNE | 0.000000 | 0.000000 | Production mcm_d!BG466 → Production mcm_d!BF466 | maintenance!N97 |
| ORMEN LANGE | 6.000000 | 6.000000 | Production mcm_d!BJ466 → Production mcm_d!BI466 | maintenance!O97 |
| SKARV | 0.000000 | 0.000000 | Production mcm_d!BM466 → Production mcm_d!BL466 | maintenance!P97 |
| SLEIPNER | 0.000000 | 0.000000 | Production mcm_d!BS466 → Production mcm_d!BP466 | maintenance!Q97 |
| VISUND | 0.000000 | 0.000000 | Production mcm_d!BV466 → Production mcm_d!BU466 | maintenance!R97 |
| DVALIN | 0.280000 | 0.280000 | Production mcm_d!BY466 → Production mcm_d!BX466 | maintenance!F97 |

Troll's active regression path is also reproduced: `regression_Troll inputs!I75 = L42 + L43*C75 + L44*D75`; the matched TROLL model-deduction coefficient is −0.9712455161 and the current matched deduction is zero. Kollsnes helper `E75` is not used in that active formula. This is workbook calibration, not a general capacity conversion. Inactive Gullfaks is not an extra contribution; Gullfaks Sør uses its actual mapped source.

## Material unresolved cases

- **Oseberg:** Three overlapping records, not three independent gas losses. Saved field-model deductions differ from simple event maxima/sums; use the workbook path once.
- **Åsgard:** Field deduction ends 2 Nov. Kårstø event must not be added without dated binding throughput/routing.
- **Dvalin:** 24–25 Nov field deduction is embedded. Asset technical capacity is not this field gross/net production.
- **Ormen Lange:** 6.0 mcm/d workbook field deduction throughout November; do not add Nyhamna 19.8 or its upstream 6.0 again.
- **Nyhamna:** No separate direct Nyhamna net field formula. Overlap with Ormen Lange/upstream path; plant throughput, feed shares and restart response missing.
- **Njord:** 1–2 Nov event is already within national observations. No verified explicit daily Njord deduction among the 16; avoid a second elapsed loss or assumed future release.
- **Kårstø:** 3–4 Nov capacity event. Field split, contemporaneous throughput, routing and overlap with other paths unresolved.
- **St.Fergus:** Two 4–5 Nov restrictions are receiving-level envelopes, not additive Norwegian field cuts. Alternative exits are not verified for those dates.

The eight site reader cases remain unresolved for compatible throughput / effective routing / baseline attribution. All 11 capacity triplets now match, including both St Fergus records; there is no remaining parsing mismatch to repair. Åsgard and Njord have no remaining affected hours after the cutoff, so future-capacity ranges are absent despite matched elapsed-event triplets. An available schedule must remain visible regardless of throughput evidence.

Oseberg illustrates why records cannot simply be added: the saved workbook field-model daily deductions are 10.55, 16.00 and 4.425 mcm/d on 1–3 Nov; the overlapping event records and upstream profile differ. The upstream profile is 10.55, 16.00 and 17.70. No exact event-family-to-net-field conversion is proven by those different definitions. The already embedded field path is used once; event IDs are audit links, not independent deductions.

Separate net delivery series cannot establish unconstrained plant throughput, binding utilisation, feed allocation or viable alternative export routes without dated routing evidence. No new topology or physical production forecast has been inferred. Partial recovery and a dated analyst extra known-effect assumption remain reversible controls.

## Observation provenance: Draugen

`NPD_raw!AB445` contains August volume 0.020893 billion Sm³, matching the user-supplied Factpages figure; 31 days gives 0.673967741935 mcm/d. It is a numeric source observation. The task supplies an August preliminary publication date of 22 September 2026, before the cutoff; the workbook itself lacks independently captured publication-vintage metadata. September `CO464` and October `CO465` are carried-forward formulas (October includes +0.3 manual input); they are estimates, not independent range observations. Their original formulas and source metadata remain in technical exports. Chart classification follows these sources, not a fixed month cutoff.

## Supplied structural references (not retrieved in this replay)

- Gassco transport map: https://gassco.eu/en/transport-map/
- Processing roles: https://gassco.eu/en/about-us/where-we-are/processing-plants/
- Nyhamna 2026 Appendix D asset-availability definitions and uncertainty: https://gassco.eu/wp-content/uploads/2026/01/Nyhamna-Terms-and-Conditions-01.01.2026-with-Appendices.pdf
- Directorate pipeline-system explanation: https://www.norskpetroleum.no/en/production-and-exports/the-oil-and-gas-pipeline-system/
- Draugen Factpages, supplied August cross-check: https://factpages.sodir.no/en/field/pageview/all/43758
- Supplied August publication reference: https://www.sodir.no/en/whats-new/news/production-figures/


## V11 stream-accounting proposal (18 November 2026)

[Review](../outputs/norway_review/maintenance-backend_20261118-v11/review.md) and
[ledger](../outputs/norway_review/maintenance-backend_20261118-v11/stream-accounting.csv).
Earlier findings remain preserved; this adds research accounting, not adoption.

The conditional MTD subset uses disjoint Dvalin, Ormen Lange, Visund, Oseberg-group
and Troll streams, plus incremental Nyhamna after surviving upstream feed. It uses
fifteen actual represented dates through 15 November, not the capture day or a
daily Excel forecast. Oseberg timing does not replace its licence deduction; Troll
regression remains unchanged. Their additions +2.6358354838709674 and
+0.03302467037890421 extend the original -1.7922277771804063 to +0.8766323770694658
mcm/d. No full-month substitution is also applied.

All 33 points/26 notices remain visible. Asgard/Kristin/Njord alpha=1 and inherited
sensitivities stay isolated pending joint corridor/gas-lift attribution.
St Fergus/Dornum remain route quantities. Nyhamna zero remains conditional on its
feed mapping. National bar, target and residual stay null; the matching future-
unknown allowance is also unavailable. Scheduled/known-unplanned allocation shares
already-merged losses for bookkeeping, not causal inference.

Future months require a dated compatible baseline and effective embedded output
losses; raw deduction inputs before clipping are insufficient. No December forecast
is extrapolated. Source staleness, publication vintages and field-to-pipeline
gas-day limitations remain explicit. Optional interval evidence preserves default
historical calculations. Detailed records are retained for a later Maintenance
page. No operational consumer/page was changed. Analyst approval is required
before operational replacement.
