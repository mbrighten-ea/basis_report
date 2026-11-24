# Gas infrastructure maintenance model

The analytical product tracks changes in infrastructure availability, forecasts
future restrictions and estimates how much gas they can remove from supply.
Norway is the first implementation in `gas-reporting`. Consumers should use
the model outputs for these calculations. See [STATUS.md](STATUS.md) for the
current checkpoint and the [provisional contract](../maintenance-shadow-contract.md).

| Milestone | Deliverable and acceptance evidence | Dependencies and open decisions |
| --- | --- | --- |
| M1. Model foundation | Standalone callable and representative capacity, loss and revision outputs. Reproduced the retained November profiles and monthly accounting, verified explicit gaps and independent Python consumption. See [acceptance evidence](STATUS.md). | Retained captures, approved workbook references and existing engines. Contract is provisional. |
| M2. Historical maintenance intelligence | Repeatable paired capacity vintages, coverage by season and horizon, publication and storage cut-offs, and an audit of event attribution where supported. | Establish enough comparable daily origin/outcome pairs and an agreed outcome vintage. Adopt wider event scope only with evidence. |
| M3. Predictive maintenance model | Run the signed schedule-revision experiment on common rolling origins. Show forecast improvement against credible baselines or retain the baseline with evidence. | M2 must establish information sets and usable horizons. Agree minimum coverage, material improvement and an untouched evaluation period before modelling. |
| M4. Physical supply-loss model | Test throughput and overlap improvements against observed comparable production with non-maintenance assumptions held fixed. Document what remains counterfactual. | Qualify production observation boundary, scope, throughput and routing. M2 is required for vintage-safe inputs; comparable capacity cases from M3 help isolate forecast error. |
| M5. Uncertainty and scenarios | Calibrated, jointly simulated risks across assets and dates. Evaluate nonlinear network constraints within each scenario. | M3 and M4 define meaningful errors and scopes. Determine usable probability and calibration sample. |
| M6. Operational integration | Reliable refresh, retained vintages and a successful downstream consumption check with signed scope, units and double-counting controls. | Agree version and publication policy, approved Shooju SIDs, operational owner and downstream treatment. Obtain external-write authority separately. |
| M7. Analyst workbench | Monitor, compare and investigate the model's outputs in one workflow while preserving approved workbook review. | M6 supplies consistent contracts. Demonstrate analyst acceptance and one calculation boundary. |
| M8. Wider infrastructure coverage | Implement a second infrastructure type, preferably UKCS if its notices, vintages and physical boundaries are suitable. | Confirm data access and source meaning. Reuse proven primitives without treating different networks as physically interchangeable. |

Keep the initial sequence. Historical information availability gates the
forecasting experiment. A physical validation design can be prepared alongside
that work once authorised, and must hold the outage scenario fixed when
testing the physical model. Evidence of a useful second implementation should
drive any broader extraction of shared code.

Milestones 2–8 are development direction. Methodology, forecast adoption,
holdout release, publication and material contract changes require the
analyst's approval.
