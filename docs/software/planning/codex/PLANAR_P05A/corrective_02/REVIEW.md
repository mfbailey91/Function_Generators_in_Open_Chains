# P05A.2 calibration integrity and portable evidence

The software candidate is [draft PR #35](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/pull/35), source `bc0897023b3a6280ac805d73e5d88f18c6d61eae`, reviewed against `834b416942548e330aafbf7609af8f9cd668e3fa`. All five P05A run IDs remain reserved. Owner review is pending.

## Calibration integrity

| Gate | Verified behavior |
| --- | --- |
| Graph and case binding | The measured v3 graph binds the realized registry case, mounted endpoints, direction, arm order, grid, quadrature, canonical array dtypes, directed edges, travel columns and domain membership. Each validation phase independently resolves the underlying geometry. A bounded cache holds one lattice and one attached task at a time. |
| Native moving control | At grid 5, quadrature 4 and 16 ticks, the 095/095 and 145/145 cases each accepted all 30 outcomes. Their graphs have 51 and 83 vertices. Their four-bar historical-B timed losses were 0.0338474880 and 0.0452535653 in these isolated controls. |
| Clock and stationarity | Moving outcomes require exactly the declared positive horizon and the frozen physical deadline. Directed moves and single-tick waits replay on the named arm. A zero-tick record requires coincident endpoints on one graph vertex and an independently recomputed effort certificate. |
| Structural timing status | A forged shortage or disconnection cannot override independently reconstructed graph hop bounds. The 095/095 control succeeds at 16 ticks and reports a genuine structural shortage at one tick. |
| Primary objectives | Travel sums the selected arm's directed edge costs. Sampled load recomputes endpoint and edge demand, capacity and the exact-product safe request. Fixed feed validates the physical route, duration, rate, effort, work, loss, and optimistic bound. Independent searches check the represented primary optima. A verified incumbent retains its diagnostic path while the reduced score stays unavailable. |
| Synthetic inventory | Each phase contained 2,160 primary and 720 timed attempts. The coherent control reconciled 40 groups and 2,304 comparisons and selected 65/32. Matching contradictory load operands, jointly forged generic and repeated load scores, and zero moving clocks blocked acceptance. Tests also corrupt each phase alone. |

The native stationary controls returned these dispositions after serialization and independent validation in both domains and both timing policies.

| Force | Fixed feed | Timed | Finite score |
| --- | --- | --- | --- |
| 0.25 | `zero_motion` | `zero_motion` | 0 |
| 0.5 | `unresolved_feasibility` | `unresolved` | Unavailable |
| 0.501 | `infeasible` | `infeasible` | Unavailable |

The independent review also reproduced a remaining timing limitation. Moving a zero-cost wait to a physically feasible loaded hold changes the timed loss from 0.0577882506 to 0.0710554971. Both readers can still accept the latter as globally optimal if the record labels it an optimum and repeats the same value as the bound. P05A.2 verifies the selected timed steps and their costs. An independent global timed-optimality proof remains open. See [the independent review](INDEPENDENT_REVIEW.md).

## Portable evidence and spend

Active writing and resume retain the original file-device and inode checks. Sealed readback uses confirmed source identity, the independent finalization history, regular-file inventories, and exact bytes. The native task was solved for generation, solved again for the same-phase retry, and solved separately for replay. The package was sealed and verified from a fresh `git clone --no-local`. The clone had the same manifest, publications and charges. Its 30 native slots are a partial software inventory.

Both local journal files can roll back together. The independent history detects that condition and refuses a write. Compare-and-append prevents competing checkout roots from reissuing an attempt. The isolated recovery tests cover a settled 100-microsecond interruption, missing roots with history, unavailable supervisors, competing reservations and process death around durable reservations, settlements and sealing. The fixture exercised separate 10-second generation, 10-second replay and 1-second retry limits. Production metering remains unbound. See [the recovery matrix](RECOVERY.md).

## Verification

- The external baseline reproduced 11 named failures and five passing controls, with no skips. The final software checks passed all 16 maintained equivalents. The unchanged external file reported eight passes and eight failures on the final candidate. The failures use the older graph, stationary or supervisor interfaces. The retained log and maintained cases show which assertions exercised the corrected behavior. See the [before-and-after map](verification/behavior_map.json).
- The focused planar and production guard suite passed 355 tests. Full regression reconciled 2,743 distinct tests with zero skips. The inherited V4.7 custody test failed in the live checkout because its historical launch receipt was absent. It passed against a six-file, hash-checked isolated fixture made from archived bytes.
- Ruff, formatting, strict mypy and the V4.2B, V4.3A and V4.4 quality checks passed. The P00 through P05 readbacks passed their documented gates.
- P04 timed streaming matched all 12 retained blocks, with 432 fixed-feed and 144 timed results. Three nominal and six timed optima remained unresolved. Streamed replay used 194.258 CPU seconds and peaked at 558,317,568 bytes of process RSS. That measurement is from the retained coarse controls.
- P02 checked 78,336 geometry rows and 313,344 arc fractions under the compatibility policy. Each historical P05 probe returned the expected exit 1, `censored`, with only `witness` missing, 33 historical locks and zero verified rows.
- All 36 predecessor locks held. The frozen v1 results, historical P05 audit and P05A.1 corrective packet retain Git trees `1eff6f8f10f18c8e2692cc33848dd98d48464b96`, `6a59175a6a566be1d2c47d53d1ff1dea2a39b00f` and `4596df286436bafad1761742ac48b7fc75ae1899` respectively.

[Software gate commands and results](verification/software_gate.json) · [Readbacks](verification/readbacks.json) · [Original reproducer](reproducer/test_p05a1_review.py)

## Scientific holds

Diagnostics remain at **0/60**, calibration at **0/2,880**, and deterministic execution at **0/39,168**. Resource evidence remains at **0/150** calibration keys and **0/102** deterministic keys. P05 remains `incomplete_execution` and V4.7 C4 remains closed.

Streamed timing masks its owned wait buffers before storing them. The 2 GiB ceiling and 256 MiB reserve checks cover solver components. Generation and replay still require independent whole-process memory qualification, a deployed and reviewed supervisor and meter, explicit clock adoption and registered phase allowances.

## Reproduce

Use the clean source revision and the recorded environment with one thread per numerical library. Run the exact commands in the software and readback receipts. The native miniature graphs and Git publication tests use test-owned temporary roots. The command for the unchanged baseline checker only applies to its pinned predecessor revision. The two historical probe commands verify their archived censors and return exit 1. Verification commit `0b8703eb6e29fd181555ea5211c6960fc0f01d70` is separate from the source candidate.
