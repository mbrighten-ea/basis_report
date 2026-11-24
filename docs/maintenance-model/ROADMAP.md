# Gas infrastructure maintenance model

Build one reusable model for gas infrastructure availability, production loss
and supply risk. Norway is the first implementation in `gas-reporting`.
See the [checkpoint](STATUS.md) and [provisional contract](../maintenance-shadow-contract.md).

| Milestone | Deliverable and acceptance evidence | Dependencies and open decisions |
| --- | --- | --- |
| M1. Model foundation | **Accepted.** Standalone capacity, known-loss and vintage outputs reproduced the retained November 2026 calculations. | Provisional contract. The verified scope and evidence remain recorded at commit `93400a7112eff0a39b842b46e483ffed96fa76f3`. |
| M2. Known maintenance validation | **Retrospective evidence complete.** The 2024–25 comparison scored 44 primary scope-months. Nyhamna improved against both comparators, with sensitivity to the notified ceiling. [Review](../../outputs/norway_review/known-maintenance-validation_20261124/review.md) | Operational scoring remains unassessed because two historical notice probes lacked matched origin-known throughput and workbook inputs. Preserve the 2026 holdout. |
| M3. Physical supply-loss model improvements | **Proposed.** Compare a recent Nyhamna throughput reference with the incumbent 12-month P90, holding the notice schedule, network model and other assumptions fixed. Require lower low-maintenance bias and smaller monthly volume error in material outages, with the notified-ceiling sensitivity intact. | Confirm the comparison and time-respecting evaluation design before fitting or testing a change. A workbook forecast claim still needs matched origin vintages. Adoption requires analyst approval. |
| M4. Operational maintenance intelligence and revision analysis | Reproducible paired capacity vintages by season and horizon, with publication/storage cut-offs and supported event attribution. | Agree outcome vintage, origin coverage and scope. Aggregate pairs retain aggregate attribution. |
| M5. Forecasting unannounced maintenance | Compare signed schedule revisions and genuinely new outages with announced-only, seasonal and incumbent baselines on common rolling origins. | M4 establishes the information sets. Agree coverage, performance criteria and an untouched evaluation period. |
| M6. Uncertainty and scenarios | Calibrated joint asset/date scenarios. Evaluate nonlinear physical constraints inside each path before aggregating. | Requires validated outage and physical error scopes from M3–M5. |
| M7. Operational integration and analyst workbench | Reliable refresh, retained vintages and traceable consumption in the balance, Python, approved Shooju outputs and maintenance workbench. | Agree publication scope, owner, units, accounting and double-counting controls. External writes require separate authority. |
| M8. Wider infrastructure coverage | Demonstrate reuse for a second infrastructure type, preferably UKCS where the data support it. | Confirm source timing, physical boundaries and reusable components in the second implementation. |

November 2026 direction change moves the old physical milestone ahead of the
historical-vintage and forecasting work. The physical translation can be tested
with revised, scoped observations now. Operational intelligence and prediction
retain their original evidence requirements. Integration and the workbench share
one delivery milestone. [M1 evidence and deferred experiment](../../outputs/norway_review/maintenance-foundation_20261124-verified/review.md)

Analyst approval governs methodology adoption, holdout release, publication
and material changes to shared contracts.
