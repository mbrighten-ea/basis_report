# Maintenance model checkpoint · 24 November 2026

The [roadmap](ROADMAP.md) defines a reusable gas infrastructure maintenance,
forecasting and supply-loss model. Norway is the first implementation.

**M1 acceptance evidence is in place.** `norway.maintenance_model.run_model`
exposes the accepted Norway interval, throughput and overlap calculations in a
[provisional output contract](../maintenance-shadow-contract.md). It also
exposes the separately scoped MTD outlook when observed production and forecast
inputs are supplied. Existing dashboard and workbook interfaces retain their
established calculations and protected inputs. Standard-library Python can
consume the exported JSON.

- The retained 18 and 23 November 2026 captures reproduced all 60 approved daily
  rates and both monthly reviews. Mean overlap-adjusted known loss in the
  declared production scope rose from 21.628343 to 26.743339 mcm/d for November.
  The worked Sleipner estimate is conditional on the approved D7A local feed for
  `2026-378` revision 001. St Fergus remains a separate routing risk.
- The 17 November and 7 December 2025 archived aggregate vintages show a
  +6.261538 mcm/d remaining-days revision. The existing estimator reproduced
  4.049885 mcm/d of signed revision and 1.747115 mcm/d of new-unplanned exposure
  at that origin. The target definitions differ. Archived reporting times and
  event coverage limit attribution. The protected 2026 outcomes were excluded
  from the development calculation.
- The standalone verifier checked 4,080 daily rows and their monthly aggregates,
  six chart traces, the monthly table, local evidence links and 18 file hashes.
  Three dedicated contract tests and 23 presentation and refresh tests passed,
  including both retained dashboard AppTest replays. The broader regression run
  had 365 passes, 20 subtest passes and four skips. One failure and 12 setup
  errors share the pre-existing missing `norway-2026-11_2026-11-12_09-15.json`
  fixture documented in the [reconciliation record](../maintenance-network-reconciliation.md).
  The report's rendered appearance remains for analyst review.

[Technical review](../../outputs/norway_review/maintenance-foundation_20261124-verified/review.md) ·
[Interactive report](../../outputs/norway_review/maintenance-foundation_20261124-verified/report.html) ·
[Model JSON](../../outputs/norway_review/maintenance-foundation_20261124-verified/model.json) ·
[Verification receipt](../../outputs/norway_review/maintenance-foundation_20261124-verified/verification.json)

Conditional production estimates use the declared ledger scope. A national
loss total, dated future outages, numeric rerouting and calibrated uncertainty
remain unavailable. The history reproduced here establishes a starting point
for a forecasting experiment. Skill, calibration and coverage at long horizons
remain open.

**Next authorised action:** Analyst review of the M1 evidence and contract.
The proposed next task, subject to approval, is a bounded M2 inventory of
matched daily origin and outcome vintages, starting with 1–7 and 8–30 days.
Agree horizon coverage, outcome finality and the protected evaluation period
before fitting a candidate. Reproduce M1 with the commands in the contract.

Git restart point is `feature/norway-maintenance-model-foundation`, replay base
`ad3230ca4718de2cd8563472e6dddc4a952fcf54`. Exact runtime code and input hashes
are in the model JSON. The retained evidence is local under `outputs/`.
