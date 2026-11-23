# Norwegian production: findings and improvement register

**Recorded:** 29 October 2026.
**Purpose:** Retain confirmed defects, source inconsistencies, unresolved hypotheses and tested improvement ideas separately from field methodology. A register entry is not authority to change a workbook or an accepted forecast.
**Evidence:** The supplied 29 October audit package. This document organises that audit; it does not independently re-run the workbook inspection or external research.
**Authoritative workbook SHA-256:** `4a90b6e0a511e6cba6ddc1bfe263c4edbd29e31bff974319959b14d93e956d33`.

## 1. Keep evidence strength and resolution status separate

**Finding type:** formula/accounting defect; source or scope inconsistency; methodology weakness; suspected forecasting problem; demonstrated recurring forecast error; optional improvement.

**Evidence state:** confirmed in the named snapshot; supported diagnostic; hypothesis; insufficient comparable evidence.

**Resolution state:** open; investigating; proposed fix; tested; accepted; resolved; rejected; deferred.

A resolved code or formula issue needs a relevant regression check and acceptance of the affected change. A forecasting hypothesis needs a fair comparison against a baseline. One unusual month, a high historical range or several copies of the same workbook does not establish systematic forecasting bias.

Existing project findings/ticket records should be reused if present. Otherwise this is a proposed single register. Do not create an additional log for every experiment.

## 2. Initial register

### N-001: REV is subtracted twice from the pipeline aggregate

- **Type / evidence / status:** Formula anomaly; confirmed in audited snapshot; open.
- **Location:** `Production mcm_d!HN465`, referencing `EB465` twice.
- **Observed effect:** REV is zero in the current row, so the current aggregate has no numerical error from this duplication. Its resulting aggregate coefficient is -1; adding REV output would reduce the pipeline aggregate under the recorded formula.
- **Decision implication:** Do not present REV as ordinary positive pipeline adjustment capacity. Confirm the intended scope/coefficient before any repair.
- **Next bounded action:** Workbook-owner review of the intended inclusion, then an isolated coefficient/reconciliation test and authorised correction if appropriate.
- **Evidence:** `REPORT.md`, section 5; underlying formula records in `field_audit.csv` / original audit package.
- **Related acceptance case:** S04; aggregate reconciliation and coefficient invariants.

### N-002: Troll annual-volume helper is not day-weighted

- **Type / evidence / status:** Accounting defect relative to integrated monthly volumes; confirmed in audited snapshot; open.
- **Location:** `Production mcm_d!M465`.
- **Observed effect:** 43.268499 bcm using the existing unweighted monthly-rate average versus 43.282757 bcm using month-specific days. Difference 0.014257 bcm.
- **Decision implication:** Small accounting discrepancy, not evidence for a material field-production revision. New annual-budget checks should integrate monthly rates correctly.
- **Next bounded action:** Obtain owner approval for any source-formula change; test month-length/leap-year cases independently.
- **Evidence:** `REPORT.md`, section 5.
- **Related acceptance case:** T03.

### N-003: August raw-to-model historical coverage discrepancy

- **Type / evidence / status:** Source-to-model inconsistency; arithmetic reconciliation confirmed, ultimate scope treatment unresolved; open.
- **Observed effect:** Raw August gas sums to 341.643935 mcm/d versus 338.261677 mcm/d in `H463`, a 3.382258 mcm/d difference.
- **Components:** Troldhaugen, Alve Nord, Idun Nord, Orn and Tyrving account for 1.014097 mcm/d without separate terminal name/group mapping. Eirin, Symra and Verdande account for 2.368161 mcm/d where historical model components are blank.
- **Decision implication:** This is not an established October pipeline deficit. Route exclusions, host/group definitions and any compensating assumptions must be reconciled before adding gas to the forecast.
- **Next bounded action:** One source-to-component crosswalk, including target-aggregate inclusion and explicit host/satellite exclusions. Continue other valid field diagnostics meanwhile.
- **Evidence:** `REPORT.md`, section 3; source-coverage outputs in original package.
- **Related acceptance cases:** S01-S05.

### N-004: Skarv satellites commissioning context conflicts with available evidence

- **Type / evidence / status:** Date/source inconsistency; confirmed conflict in audited materials; open.
- **Location:** `GN6` and `GN465`, plus raw source observations for Alve Nord, Idun Nord and Orn.
- **Observed effect:** Model start October 2027 and October 2026 forecast zero. The source contains August production and the audit records an operator startup announcement dated 26 August 2026.
- **Decision implication:** A commissioning/scope review is warranted; neither a gas-production rate nor a pipeline increment follows automatically from that timing conflict.
- **Next bounded action:** Resolve project membership and dates, then test a separately labelled ramp/profile using observed gas volumes.
- **Evidence:** `REPORT.md`, section 3; original package `EXTERNAL_EVIDENCE.md`, EXT03.
- **Related acceptance cases:** S01, S03, R03-R04.

### N-005: Symra and Eirin start/history treatment needs correction review

- **Type / evidence / status:** Commissioning/history inconsistencies; confirmed conflicts in audited materials; open.
- **Observed effect:** Symra model start June 2027 versus positive August observations and an April 2026 startup announcement. Eirin model start November 2025 versus the May 2026 operator announcement. Relevant historical component cells are blank despite raw observations.
- **Decision implication:** Fixing timing is different from forecasting the gas rate; scope and source mapping still matter.
- **Next bounded action:** Reconcile date parameters, historical population and group/host relationships without modifying original files automatically.
- **Evidence:** `REPORT.md`, sections 3-4; EXT04-EXT05 in the original package.
- **Related acceptance cases:** S01-S03.

### N-006: Gina Krog helper may be stale or scope-mismatched

- **Type / evidence / status:** Suspected forecast-construction problem; supported diagnostic, cause unresolved; open.
- **Observed effect:** Audited October forecast 7.484725 mcm/d versus August field actual 2.976645. The August projected helper remains 7.218131. It recursively uses modelled values and an inherited manual input. Eirin's host routing is relevant to scope.
- **Decision implication:** A material downward/scope investigation is warranted, even if the national residual is positive. No precise correction is yet established.
- **Next bounded action:** Compare licence-field gas with helper scope and inspect manual-assumption lineage. Test a coherent re-anchoring only after that distinction is explicit.
- **Evidence:** `REPORT.md`, section 4, Gina Krog; EXT05.
- **Related acceptance cases:** A01, S03.

### N-007: Norne low underlying helper merits investigation

- **Type / evidence / status:** Suspected anchoring or scope issue; supported diagnostic, cause unresolved; open.
- **Observed effect:** Approximately 0.051 mcm/d underlying less 0.042 maintenance gives 0.009 net, versus August field actual 0.639.
- **Decision implication:** The maintenance deduction is not the main explanation for the low projected underlying value. Norne host and Verdande field volumes must remain distinct.
- **Next bounded action:** Trace the helper reference and field scope; retain zero/missing distinctions; test alternative anchoring only as a separate case.
- **Evidence:** `REPORT.md`, section 4, further examples.
- **Related acceptance cases:** A01, S02-S03.

### N-008: Seasonal historical anchors can generate wrong-regime uplifts

- **Type / evidence / status:** Candidate-method weakness; demonstrated current-snapshot example plus exploratory historical evidence; proposed replacement not deployed.
- **Example:** Aasta workbook 16.236414 is consistent with recent declining references. The old seasonal anchor 23.839129 produced a midpoint target 20.037772 without evidence for a return to the older regime.
- **Historical diagnostic:** On 20 common revised-data origins for Aasta, six-month trend MAE 1.389 mcm/d versus seasonal median 3.912. This is not a point-in-time backtest of the complete EA forecast or adjustment engine.
- **Decision implication:** Require regime and recent-trend checks before accepting old seasonal levels. Do not permanently ban seasonality or choose trend for every field.
- **Next bounded action:** Implement the construction/regime-aware path in isolation and test both declining and genuine seasonal/swing cases.
- **Evidence:** `REPORT.md`, sections 4 and 6; original historical-comparison outputs.
- **Related acceptance cases:** R01-R07; I01.

### N-009: Maintenance and existing manual relief can be misinterpreted

- **Type / evidence / status:** Interpretation/double-counting risk; mechanisms confirmed in the audit, not a claim that all current formulas are defective; open as a required safeguard.
- **Examples:** Heidrun's October deduction uses the current-source branch, not its inactive historical fallback. Ormen Lange's deduction already combines additions with a negative manual offset. Halten's generic profile is not its own previous-year observation. Fram, Duva and Njord already contain positive manual adjustments.
- **Decision implication:** Reproduce the active construction before proposing a release, re-anchoring or further uplift. Keep a correction of an earlier explanation distinct from a source-workbook correction.
- **Next bounded action:** Add active-branch, offset-once and template-versus-own-history tests to the isolated path.
- **Evidence:** `REPORT.md`, section 4; `DESIGN_AND_TESTS.md`, maintenance and profile cases.
- **Related acceptance cases:** M01-M06, P01-P02, A02, I03.

### N-010: Sparse history and custom formulas need explicit handling

- **Type / evidence / status:** Coverage/adapter limitations; confirmed in audit; open.
- **Examples:** Sindre's last numeric source observation is April; Aerfugl Nord has zero-forecast/positive-source questions; Gjoa uses a specific same-month growth formula; Visund Sor is blank in the current component.
- **Decision implication:** Do not force these into generic trend or decline families and do not silently treat missing observations as zero.
- **Next bounded action:** Preserve field-specific scope/quality notes and add only the adapters needed to reproduce actual formulas. Allow unresolved cases to remain investigable.
- **Evidence:** `REPORT.md`, sections 2, 4 and 8.
- **Related acceptance cases:** S05, V03 and unrecognised-construction checks.

## 3. What counts as a consistent forecast error

No new claim of persistent operational field-forecast bias is established by this register. The audit identified arithmetic defects, snapshot inconsistencies and diagnostic weaknesses; these are different from demonstrated recurring forecast errors.

When comparable outcome evidence is available, append to the relevant issue rather than opening a new issue for each run. Record the frozen forecast origin, forecast horizon, target/source definition, actual vintage, baseline and candidate versions, signed error, absolute error and important failure case. Preserve one sign convention, for example forecast minus actual.

A repeated finding across workbook snapshots is persistence of an issue, not several independent forecasting failures. A repeated same-direction error across distinct completed field/month targets is stronger evidence, but still requires scope and vintage checks. Nearby monthly origins and fields sharing facilities are dependent.

Do not define arbitrary universal minimum counts. Report the actual sample, horizon coverage, mean signed error, MAE/RMSE, fraction improved and large deteriorations. Retain counter-evidence, rejected explanations and changes in regime. Do not choose a method from the same small sample and present its selection score as independent validation.

This is a development record, not a required new Reviews-page workflow. Existing historical evidence and run outputs should be linked when useful; routine analyst use should not acquire extra form-filling.

## 4. Resolution and learning loop

A material finding should point to its reproducible evidence, the smallest useful next test, the affected field/case family and the criterion for resolution. Promote an enduring lesson into the field-method guide only after the evidence supports it; link back to the original finding. Keep unresolved hypotheses clearly provisional.

Fixes to source workbooks, shared contracts, accepted forecasting settings or production defaults require the relevant approval. Exploring an alternative does not adopt it. A rejected experiment is a useful resolved finding when it establishes that the baseline should be retained.

Prioritise active material scope/construction problems, then known latent defects, then forecast-improvement hypotheses. Do not let dormant low-impact defects prevent an otherwise valid conditional field review. Do not continually re-investigate unchanged evidence without a new decision or source.


## Implementation evidence and resolution criteria

The experimental implementation does not close or approve these findings. Evidence: outputs/norway_review/case-review_20261029-01. Tests: norway/tests/test_case_catalogue.py and test_case_integration.py. No recurring operational forecast bias is established.

| Finding | Case IDs | Resolution criterion |
|---|---|---|
| N-001 | S04 | Workbook-owner approval and regression of the intended coefficient; original source arithmetic remains reproducible. |
| N-002 | T03 | Owner approves an annual-helper repair; independent diagnostics integrate month-specific days. |
| N-003 | S01-S05 | Licence/group/route crosswalk resolves positive omissions and blank components without duplication. |
| N-004 | S01, S03, R03 | Commissioning, group identity and gas scope verified; no rate inferred from resources. |
| N-005 | S01-S03 | Start/history treatment and Eirin/Symra gas scope reconciled. |
| N-006 | A01 | Helper versus licence/host scope reconciled before quantitative re-anchoring. |
| N-007 | A01, S02-S03 | Norne/Verdande source and missing-history mapping reconciled. |
| N-008 | R01-R07, I01 | Compatible forecast/outcome comparison supports replacement, retaining adverse cases. |
| N-009 | M01-M06, P01-P02, A02, I03 | Active branches and offsets proven once for each changed case; adoption separately reviewed. |
| N-010 | S05, V03 | A specific adapter/source mapping reconciles the affected case; missing remains distinct from zero. |

## 30 October 2026 software interpretation update

N-008/N-009: the legacy residual budget, halfway moves and historical-median
recommendation path are retired. Historical net observations are no longer treated
as gross production and deducted for current maintenance again. Heidrun, Kristin,
Ormen Lange and Dvalin now expose their historical net evidence separately from
the current underlying-minus-effective-deduction construction. Unsupported loss
normalisation is not executable allocation scope. No source formula or accepted
maintenance conversion is repaired by this change.

Evidence: `outputs/norway_review/field-workbench_20261030-01/range-reconciliation.csv` and
`test_current_field_evidence.ComparableRangeRegression`; generalised net/loss and
source-replacement tests in `test_field_allocation.MaintenanceAndProfileTests`.
N-001/N-002 remain source-owner findings; N-003–N-007/N-010 remain scope/lifecycle or
coverage investigations where their evidence is unresolved. This update does not
close source findings or establish recurring forecast bias or forecasting gains.


## N-011 — Recovery assumptions need field-gas confirmation

Current review, 30 October 2026. September workbook estimates now affect the
operating assessment but remain dependent estimates. Fram's August weakness has
no verified field-gas loss attribution; Troll C/host capacity is not a loss rate.
Draugen restart is not confirmed by a scheduled end, power-transmission testing,
or company-level sales. Solveig's operating recovery is relevant counter-evidence
to extrapolating an old low; boe and area efficiency are not field-gas output.
No decline settings or workbook estimates were automatically repaired.

Primary sources actually read:

- [Aker BP Q3 2026 report, p8, published 29 October](https://mb.cision.com/Public/1629/4416733/a54df8560290e8ae.pdf).
- [OKEA Q2 2026 report, pp4/12/14, published 16 July](https://okea.no/wp-content/uploads/2026/07/Q2-2026-Quarterly-report.pdf).
- [OKEA 27 October trading update](https://okea.no/2026/10/okea-third-quarter-2026-trading-update/): no field-specific restart confirmation.
- [Directorate Fram description, retrieved 30 October](https://www.norskpetroleum.no/en/facts/field/fram/).
- [Equinor Troll description, retrieved 30 October](https://www.equinor.com/energy/troll): Fram tieback to Troll C.
- [Directorate Vega description, updated 20 February](https://factpages.sodir.no/en/field/PageView/OrderedBy/ByDateUpdatedMax/4467595): pressure depletion, processing at Gjøa and prioritisation within host gas capacity.

Resolution: dated licence-field gas/restart evidence or a clearly retained
conditional scenario. Operator descriptions are stored with publication/effective
dates; later publications do not enter earlier origins. The Vega directorate
page timed out; the alternative Directorate FactPages description was read and
verifies the Gjøa relationship, without establishing current headroom.

## N-012 — MTD refresh windows reconciled, Excel preserved

Current production/flows hashes and the detailed attribution are in the recovery
handoff. The production MTD uses 30 daily labels; Tracking contains 29. The exact
route series at the flows cutoff reproduce Tracking. A later read reproduces
the production cache and reveals the extra 30 October volume and revisions on
29 October. No balancing constant, new day exclusion or Excel repair is needed.
Dashboard MTD, expanding MTD, required remaining rate and target retain their
coherent loaded Tracking context. Flows keeps its own published supply baseline.
Same-window source revisions are shown separately in source information. Future
pairs without a compatible explanatory capture receive one specific mismatch
notice and residual-filling suggestions are labelled unvalidated.

## N-013 — Dependent estimates and recovery are separate decisions

2 November 2026, same current workbook pair and 29 October cutoff as N-012.
Draugen and Njord's low completed-month formula estimates do not independently
confirm restricted October output. Their workbook recovery is retained as the
central field view unless dated, scope-matched contrary evidence establishes a
different rate. Draugen's locally recorded planned interruption permits a lower
confidence delayed-recovery sensitivity; its executable endpoint is capped by
the 25% software safeguard, not a verified physical limit. Fram's formula
persistence remains inspectable without automatic allocation. Solveig's local
recovery update remains counter-evidence to extrapolating its earlier low.

Two-sided analyst scenarios and automatic eligibility are now separate records.
Insufficient eligible scope leaves a visible residual instead of filling it from
unconfirmed formula persistence. Zero independent correction, unknown physical
capacity and non-zero optional flexibility are distinct results. No source Excel,
depletion parameter, accepted maintenance default or saved review was repaired.
The existing N-011 sources are reused; none was retrieved again for this task.
