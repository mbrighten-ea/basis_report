# Norway production dashboard: functional specification

**Status:** Agreed analytical and interface design. Implementation must be checked against the current repository; this document does not certify that the code already complies.

**Scope:** `gas-reporting/norway`: Production, Fields, Maintenance and Reviews. The Flows page was removed at the analyst's request on 26 November 2026. Its read-only workbook inputs, accounting and saved history remain supported in the backend.

## 1. Purpose and operating decision

The dashboard helps an analyst decide **whether to adjust the monthly Norwegian production forecast in Excel, by how much, and which field assumptions to change**. It is a forecast-review and decision-support tool, not a replacement forecasting system, an automatic field optimiser or a workbook editor.

The Excel workbook is the baseline. It forecasts **monthly-average production (mcm/d)** using field-level depletion curves, operating assumptions, production profiles and maintenance assumptions already incorporated in the workbook. **Excel does not provide an authoritative dated daily production forecast.** Do not create a synthetic daily Excel forecast or compare actuals with an invented daily Excel expectation.

Workbook mapping: use **GASSCO mcm/d** on the matching dated production row for the forecast and field-model adjustments. This is **HN** in the original layout and **HP** in the verified two-column Skarv satellite-split layout. **Current month** is cached actual MTD (**HP** originally, **HR** after the split), never the forecast or an editable adjustment target. The compatibility adapter verifies the split's field and aggregate headers before using shifted columns. Compare actuals over identical completed dates; the workbook actuals source window, frozen Tracking dates and live Shooju dates can differ. Retain and disclose capture revisions rather than relabelling them as forecast changes.

At each review, the analyst considers the latest actual MTD production, the forecast effect of known maintenance and an existing background estimate of future unannounced maintenance. The dashboard estimates the remaining national deviation, identifies reasonable field changes and shows the residual after selected changes. The analyst decides what, if anything, to change **manually in Excel**.

## 2. Decision workflow

1. **Read the current workbook and actuals.** Show the workbook's monthly production forecast and actual reported daily production, with estimated observations identified distinctly. Calculate the realised month-to-date (MTD) average over the available elapsed days.
2. **Establish the current deviation.** Compare actual MTD directly with the workbook's monthly forecast. This is a diagnostic, not automatically the final forecast adjustment.
3. **Assess the known maintenance schedule.** Use existing Gassco event information, field/plant relationships and established production-loss calculations to estimate how maintenance losses may change over the remaining days, including recoveries and newly scheduled losses.
4. **Estimate future unplanned maintenance.** Use the existing historical estimator for expected future events not yet announced. Distinguish this additional allowance from known and already observed maintenance.
5. **Calculate the provisional national adjustment target.** Combine the current deviation and the two maintenance effects, using consistent monthly-average units and signs.
6. **Inspect and select field changes.** Identify fields whose Excel assumptions offer reasonable scope for upward or downward adjustment, considering recent behaviour, decline/depletion, historical ranges, maintenance and operating context. Update scenario totals and the residual immediately. The analyst applies any final changes in Excel outside the dashboard.

**JSON scenarios:** Imported proposals can specify named fields and signed
monthly-average `adjustment_mcm_d` values (feedback schema 1.2), without Excel
cell references or input mappings. Loading maps them into the same dashboard
field choices, tables, totals, charts and waterfall as manual dashboard edits.
The unchanged baseline is the saved immutable forecast snapshot; original Excel
files need not be present. Explicit context/hash and existing field constraints
remain mandatory. Imports never edit, save or publish Excel workbooks.

## 3. Authoritative six-component waterfall

Retain these six accounting components in this order. Backend labels remain stable; dashboard display terminology is specified below. All displayed numerical contributions are **monthly-average mcm/d**.

| Step | Label | Meaning |
|---|---|---|
| 1 | **Current deviation** | Actual MTD average minus original Excel monthly forecast |
| 2 | **Planned maintenance** | Net positive or negative effect of the **known maintenance schedule** over the remaining month, relative to maintenance losses affecting the MTD rate |
| 3 | **Future unplanned maintenance** | Additional expected loss from **future unannounced** maintenance events |
| 4 | **Forecast adjustment target** | Sum of steps 1, 2 and 3 |
| 5 | **Selected field adjustments** | Combined monthly-average production effect of selected field input changes |
| 6 | **Remaining residual** | Step 4 minus step 5 |

**Dashboard display terminology:** The waterfall starts at **Current MTD** and
labels its changes **Known maintenance and outages**, **Future unknown outages**
and **Selected field adjustments**, ending with the **Gap after field changes**
bracket. This gap is the maintenance-implied outlook minus the workbook with
selected fields. The supporting table names the first difference **Current MTD minus
workbook forecast**, so it is not confused with the MTD production level.
Backend classifications, field names and numerical accounting are unchanged.

### Definitions and calculation

Let:

- `F` = original Excel monthly forecast (mcm/d).
- `M` = actual MTD average (mcm/d).
- `D` = calendar days in the review month; `d` = elapsed days represented in MTD; `r = D - d` = remaining days.
- `L_mtd` = estimated **average daily production loss** from the known maintenance schedule over the elapsed period (mcm/d).
- `L_rem` = estimated **average daily production loss** from known maintenance over the remaining period (mcm/d).
- `U_rem` = expected **additional average daily production loss** from as-yet-unannounced maintenance over the remaining period (mcm/d).
- `S` = sum of the actual **monthly-average production effects** of all selected field changes (mcm/d).

For estimators that return the loss *rates* defined above:

```text
1. Current deviation           C = M - F
2. Planned maintenance         P = (r / D) * (L_mtd - L_rem)
3. Future unplanned maintenance U = -(r / D) * U_rem
4. Forecast adjustment target  T = C + P + U
5. Selected field adjustments  S = sum(field monthly-average effects)
6. Remaining residual          R = T - S

Implied maintenance-adjusted monthly estimate = F + T
```

**How to interpret step 2:** If known maintenance losses are larger during the MTD period than during the remaining days, the planned-maintenance bar is **positive** (expected recovery). If larger losses are scheduled for the remaining days, it is **negative**. It is not the total maintenance loss for the month and is not a deduction of every announced capacity reduction from the workbook forecast.

**How to interpret step 3:** Expected future unplanned maintenance ordinarily contributes **zero or a negative value**. The background estimator's definition determines whether day weighting is needed. If it already produces a monthly-average contribution, **do not weight it again**. Do not invent a loss event or assign it to a specific field.

Use the **existing maintenance estimation methodology** and inspect its units, overlap treatment, dates and output basis before wiring these expressions into the waterfall. Capacity unavailable is not necessarily production lost. Do not double-count events already represented in the current production conditions or elsewhere in the calculation. Events with unquantifiable production effects may appear as risks without numerical deductions.

The waterfall treats the current MTD rate as the starting operating level and adjusts it for the **change in maintenance conditions**. The result is a *provisional, maintenance-adjusted* monthly deviation, not proof that every non-maintenance operating condition will remain unchanged. Do not add a seventh operating, depletion or recovery component: depletion and routine production assumptions belong in Excel and are considered when assessing **field adjustment options**.

**Waterfall display rule:** Step 5 is shown as the signed *selected adjustment total*. If drawn as a continuous bridge from `T` to `R`, plot its contribution as `-S` to satisfy `R = T - S`, while clearly labelling `S` itself. A zero residual is useful but **not required**.

### Calculation example (illustrative, not actual Norway data)

Assume `D = 30`, `d = 10`, `r = 20`, current deviation `C = -10.0`, known-maintenance losses `L_mtd = 12.0` and `L_rem = 3.0`, and future unknown loss rate `U_rem = 1.5` (all rates in mcm/d).

```text
Planned maintenance          P = 20/30 * (12 - 3) = +6.0
Future unplanned maintenance U = -20/30 * 1.5   = -1.0
Forecast adjustment target  T = -10 + 6 - 1    = -5.0
Selected field adjustments  S = -3.0
Remaining residual          R = -5 - (-3)      = -2.0 mcm/d
```

This example checks signs, weights and arithmetic; it must not be hard-coded as live data. The prior discussion's dated workbook expectations are **not inputs** to this methodology.

## 4. Production front page

Present the decision in this order, with compact controls and readable units.

### Summary and two top charts

A compact context line displays the review month/as-of date once. A single numerical summary shows **workbook monthly forecast**, **actual MTD average** and **workbook with selected fields**, without a KPI grid. The waterfall supplies the current deviation and maintenance effects.

**Left: Production outlook** (primary, wider chart). Display:

- Actual daily production, with missing and estimated values handled distinctly.
- Expanding actual MTD average.
- Excel **monthly** forecast as a horizontal reference line.
- Maintenance-implied outlook as a separate monthly reference. Show the workbook
  with selected field changes separately when the selection changes the total.
- **Required remaining-days average** to achieve the original monthly forecast, as a distinct forward-looking reference, **not a forecast**:
  `Required rate = (D * F - d * M) / r` for `r > 0`. At month-end, omit this undefined reference.

Do not show a synthetic dated Excel production series.

**Right: Maintenance outlook.** Show daily estimated production losses from known
events and the future unknown outage allowance in mcm/d. Keep detailed Gassco
event and network evidence on the Maintenance page.

Show **Known maintenance and outages** as one filled trace from the reconciled
backend daily loss profile. The Maintenance notice table retains source
classifications and shares of merged losses for accounting. If coverage is
incomplete, identify the plotted subset or mark the profile unavailable.
Show **Future unknown outage allowance** only on remaining forecast dates as a
translucent band with a dashed outline. It represents a statistical period
average. The chart shows daily losses. The waterfall shows the full-month change
relative to current MTD conditions. Large daily losses can therefore coexist
with a positive known-maintenance adjustment when future losses are lower.

### Waterfall and field actions

Place the **six-component waterfall** beneath the top charts, followed by a compact interactive **field adjustment table**. Show the calculated adjustment target, selected total and residual visibly. Field selection/Apply/Edit/Remove/Reset must update these without changing the original Excel forecast or modifying the workbook.

The field table should offer concise reasons, plausible adjustment ranges, an inspectable view of field history and assumptions, and an understandable **monthly-average national effect** for each selected workbook input change. Avoid lengthy raw metadata on the main page. The Fields page provides deeper evidence; the Maintenance page provides event detail.

### Simplified workbench (approved 26 November 2026)

- Keep four top-level pages: Production, Fields, Maintenance and Reviews; no Flows route.
- Reviews contains saved-scenario selection/loading and JSON export/upload/import only. Remove manual Excel attestations, decision forms, proposal/history tables and raw evidence panels from this page. Preserve stored history and the evidence export.
- Default Production field rows focus on material independent suggestions and active selections when these exist. Search and Show all eligible fields expose other adjustments; filtering never clears hidden selections.
- Keep the two top charts, six-component waterfall and reversible field controls. Remove repeated selected-field lists, decorative chart borders and repeated source narration. Retain material incomplete-input and conditional-assumption warnings.
- Load technical field evidence, Production sources and historical maintenance exhibits only when their disclosure is opened. Build ChatGPT evidence only on export, not on every Reviews visit.
- Use concise labels, approximately three significant figures and continuous lines without ordinary point markers. Preserve precise editable values, trace meanings, source distinctions and accounting.
- AppTest and chart/data inspection verify interactions and calculations; browser layout and narrow-screen behaviour await analyst review.

## 5. Field adjustment principles

The goal is to **reduce the expected monthly forecast deviation by changing field assumptions wherever there is reasonable scope**, not to attribute every national deviation to a known field event.

- Consider both upward and downward corrections. Recent field output, historical behaviour, depletion curves, operating ranges, expected recovery and analyst judgement can justify plausible changes; formal independent confirmation of persistence is not always necessary.
- Explain *why* the field assumption is a reasonable adjustment candidate and *how much* scope exists. A field's temporary maintenance-related dip does **not** automatically establish a persistent production decline; recovery should be considered.
- Avoid field changes that are physically implausible or contradictory to available evidence, even if they improve the residual.
- Do not create separate mandatory recommendation classes or allocate estimated unknown maintenance to named fields as though its location is predicted.
- The analyst may choose only some recommendations or leave a non-zero residual. A zero residual does not validate the individual adjustments.
- Preserve the Excel workbook as the authoritative editable forecast; dashboard scenarios are reversible and read-only with respect to Excel.

### Independent suggestions and optional residual scenario (approved 26 November 2026)

The primary field suggestion is a reasonable **field-based** adjustment, not a
share of the national residual. Its sign and size do not change when the target
is missing, zero, smaller or in the opposite direction. Ranges remain inspectable
without a complete national adjustment. Missing targets and residuals remain unknown.

In addition to specific construction/operating corrections, consistent reported
production can support a conditional one-month net adjustment without proving a
workbook error. Require the latest reported month, the three-month median and at
least two contiguous robust trend windows to lie on the same side of the workbook.
Use the nearest median/trend reference, only within the last six reported levels
and with the latest report no more than three months old. Overlapping windows
are corroborating descriptions, not independent observations. Workbook estimates
do not establish this recommendation. Retain recovery/decline judgements already
supported by the field evidence, seasonal programmes, explicit current maintenance,
existing manual judgements, specialised models and unresolved scopes. Existing
physical and remaining-volume checks still apply.

A separate, labelled **Residual scenario (optional)** may size changes against the
national target. Try larger adjustments first within existing evidence tiers,
retain the 0.05 mcm/d minimum automated field change and allow an open residual.
Do not populate the primary Suggested change or unselected draft values from this
scenario. Neither suggestions nor scenarios are selected or written to Excel automatically.
The optional preview uses the current selected fields and exclusions, exactly as
the Fill remainder action does; unselected independent suggestions are not pins.

## 6. Data and implementation boundaries

- Reuse the current workbook readers, established actual-production feeds, known-maintenance logic, historical unplanned-maintenance estimator and field analysis wherever suitable. This spec does not authorise replacing accepted methodologies.
- Keep observations, estimates, historical model expectations and analyst-selected scenario changes identifiable. Respect actual observation dates, review as-of date, frequency and units. Do not silently treat missing production as zero.
- Check whether scheduled maintenance is already reflected in relevant workbook assumptions and in the current MTD condition; avoid numerical double-counting. Preserve existing quantifiable event-loss and overlap rules rather than converting Gassco capacity one-for-one into production loss.
- Do not introduce a daily workbook forecast, extra waterfall component, automatic forecast acceptance, new optimisation or additional forecasting model without an agreed change to this specification.
- Prefer simple, traceable Python and the existing Streamlit architecture. Preserve backend accounting and the core review controls within the simplified four-page workflow above. Do not change the source Excel workbooks.
- Normal in-scope defects may be fixed directly. A consequential change to accepted calculations or an unresolved failed acceptance check must be surfaced for an explicit analyst decision; do not silently relax the requirement.

## 7. Acceptance checks

A Production review is fit for use when:

1. The current deviation uses **MTD versus the monthly forecast**, with no invented daily workbook expectations.
2. Planned-maintenance effects are signed correctly for both recovery and new losses, weighted across elapsed/remaining days, and do not double-count production impacts.
3. Future unplanned maintenance uses the existing estimator, correct period weighting and zero/negative sign.
4. The six waterfall figures reconcile exactly before display rounding: `T = C + P + U` and `R = T - S`.
5. Positive, negative, partial and zero selected field changes behave correctly, with no forced balancing and no Excel writes.
6. Top charts and field controls are usable in a real browser, including changes of review month, field selection and Reset; displayed values agree with the underlying calculations.
7. The analyst can understand in a few minutes what the current deviation is, how maintenance changes it, which field edits are plausible and what remains unresolved.

**Agent guidance:** Before changing the Norway dashboard, read this specification and relevant repository instructions. Verify the current code against it rather than assuming compliance. A proposed departure in calculations, information hierarchy or protected boundaries requires explicit user approval.
