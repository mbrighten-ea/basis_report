# Maintenance model checkpoint — 24 November 2026

The [roadmap](ROADMAP.md) defines a reusable gas infrastructure maintenance and
supply-loss model. Norway is the first implementation. Before work resumes,
check the active milestone, its evidence and any decision still needed.

**M1 accepted.** Commit `93400a7112eff0a39b842b46e483ffed96fa76f3` exposes the
established engine through `norway.maintenance_model.run_model` and its
[provisional output contract](../maintenance-shadow-contract.md).
The retained November replay reproduced 60 approved daily rates and both
monthly reviews. St Fergus remains a routing risk. The approved Sleipner D7A
calculation is conditional on its evidenced notice and feed.
[M1 technical evidence](../../outputs/norway_review/maintenance-foundation_20261124-verified/review.md)

**M2 retrospective validation complete.** The 2024–25 study scored 44 of 96
scope-months across Nyhamna feeds, Oseberg, Troll and Visund. The primary
cohort covers 23.5% of reported national saleable volume over the period.
Nyhamna monthly MAE was 4.88 mcm/d without deduction, 4.37 with capped capacity
and 2.92 with binding and overlap. On the strict ceiling-compatible subset the
latter two scored 3.01 and 3.00 mcm/d respectively. Oseberg was nearly tied.
Troll and Visund had too few isolated months for a broad conclusion.
Nyhamna low-maintenance error averaged +3.62 mcm/d after adjustment.
Ormen Lange contributed the largest pre-deduction reference excess.

- [Technical review](../../outputs/norway_review/known-maintenance-validation_20261124/review.md)
- [Interactive report](../../outputs/norway_review/known-maintenance-validation_20261124/report.html)
- [Dataset and provenance](../../outputs/norway_review/known-maintenance-validation_20261124/validation.json)
- [Verification receipt](../../outputs/norway_review/known-maintenance-validation_20261124/verification.json)

The accepted calculation uses notice revisions and minimum absolute availability
within a node. Nyhamna adds plant loss only to the surviving three-feed
production envelope with volume factor 1. The analytical comparison uses
monthly saleable gas, with 2026 excluded. Direct plant throughput, compensation
and rerouting remain unquantified. Two historic notice captures lacked matching
point-in-time throughput inputs, so operational forecast accuracy remains open.
Twelve incumbent workflow regression cases still depend on the missing
`norway-2026-11_2026-11-12_09-15.json` fixture.

**Next authorised action** is analyst review of M2 results. The next proposed
experiment, subject to approval, compares six-month and 12-month P90 references
for the Nyhamna feeds with identical notices and loss rules. Use low-maintenance
bias and material-outage volume error to decide whether a shorter window
warrants further work. Keep unannounced-maintenance forecasting deferred.

Git restart point is branch `feature/norway-known-maintenance-validation`
based on the accepted M1 commit. Reproduction commands are in the technical
review. The source captures and generated evidence are local under `outputs/`.
