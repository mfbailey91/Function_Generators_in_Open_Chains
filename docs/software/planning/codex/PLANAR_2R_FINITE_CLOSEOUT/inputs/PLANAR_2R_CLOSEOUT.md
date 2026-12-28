# Study B, reduced mechanism campaign and finite 2R closeout

**Codex execution plan · 28 December 2026 · P05B / P05R**

Run the missing 65/32/256 experiment first. Use it to separate the influence of the time discretization from the spatial grid. Then measure how consistently travel, sustained load and fixed-feed loss differ across the frozen mechanism and task selections. Finish with an interactive atlas and a reviewable decision on the finite 2R chapter.

| Order | Deliverable | New objective slots | Evidence used for comparison |
| --- | --- | ---: | --- |
| 1 | Study B · 65/32/256, then 65/32/128 | 12 + 12 | 12 timed rows from v6 and 12 from Study A |
| 2 | Reduced multi-mechanism study R · 33/16, 65/16, 65/32 | 3 × 432 | Within-study paired results and 144 separately tracked control bundles |
| 3 | Finite 2R atlas and closeout | 0 | Sealed evidence, readbacks, measured controls and provenance |
| **Total** | **Two independent scientific runs** | **1,320** | **No repeated 512-tick or 129-grid run** |

Study A now means the completed 129/32/256 spatial diagnostic. The earlier handoff called the proposed multi-mechanism experiment “A”. This plan calls it **R** to avoid that collision. The new outer mission is `planar_2r_finite_closeout_v1`. Its reduced claim covers three symmetric mounted cases and eight distinct tasks. V4.7, the reserved P05A calibration and deterministic matrices, and population claims keep their current status.

## 1. Start from the verified evidence

Use [the Study A publication](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/commit/4db19c047a865e576579a757fe8a2b372bc8c6a3) on `codex/planar-load-paths`. Verify the revision after fetching. Create an isolated continuation `codex/planar-2r-finite-closeout` at that commit. If the continuation already exists, inspect its ancestry, actual progress and receipts before doing anything that could start work. Keep the user's local V4.7 checkout and the archived Study A work and evidence checkouts untouched.

Read project instructions and the active mission in order, then `PLANAR_PATHS/inputs`, the P05 review, `PLANAR_P05A` mission, progress, v6 and spatial evidence, and ADRs 027, 028, 029 and 036. Record the reduced scope, any explicitly accepted operating limits and the continuation branch before execution. Use a separate mission log, progress file and protected roots. Keep the historical contracts and data immutable.

From the unpacked handoff directory, set `REPO` to the absolute continuation checkout. Use the qualified Python 3.11 environment.

~~~sh
set -eu
: "${REPO:?Set REPO to the clean continuation checkout}"
git -C "$REPO" merge-base --is-ancestor 4db19c047a865e576579a757fe8a2b372bc8c6a3 HEAD
shasum -a 256 -c SHA256SUMS
python3 -IB check_scope.py --repo "$REPO"
python3 -IB test_scope.py --repo "$REPO"
D="$REPO/docs/software/planning/codex/PLANAR_P05A"
(cd "$D/timing_v6/verification" && python3 -IB procedures/reconcile.py.txt)
(cd "$D/spatial_v1/verification" && python3 -IB procedures/reconcile.py.txt && python3 -IB procedures/compare.py.txt | cmp - comparison.json)
~~~

These commands only check existing data and the handoff. There is no reduced production command at the pinned revision. Implement the two specific adapters below and record their real launch, status and readback commands in the new runbook. Do not invoke the old 30-row CLI to inspect, start or resume new work.

## 2. Implement the shortest safe route to execution

- Adopt `design.json`, `blocks.csv`, `fresh_keys.csv`, `control_keys.csv`, `comparisons.csv` and `timed_references.csv` under the new mission. Bind their checksums, the pinned upstream inputs, geometry registry, exact solver settings, environment, resource schedule and authority. Keep `load_p05a_protocol` and the internal `planar_2r_p05a_v1` identity. The outer mission has its own digest. Replacing the solver ID can bypass P05A-specific scientific checks.
- In `src/inequality_mechanisms/experiments/planar_paths/` reuse the numerical kernels, graph construction, operand validators, streamed timing proofs, process supervision and evidence readers. Add a thin scoped driver with distinct plan, preflight, run, status, offline verification and report commands. Register only `p05b_timed_01`, `p05r_primary_01` and a derived atlas under fresh sibling roots within `results/planar_paths/planar_2r_finite_closeout_v1/`. Extend `audits/v4_production_guard.py` and mission registration before any writes. Reject occupied roots, protected ancestors and symlink aliases.
- Keep established 30-row and 2,880-row validation paths intact. Use separately bound family, settings, proof inventories and receipts for B and R. Build all requested workers, readers and output schemas before launch. A short isolated fixture for each family must exercise the actual generation → independent replay → sealed reader → offline result path. Exercise an intentional failure and verify zero credit.
- Commit source first. Identify and check the exact clean source, then commit the matching registration separately. Verify the source and admission differ only as declared. Use durable private host storage for launch state and receipts. No secrets in Git. Snapshot at phase boundaries, keep a read-only watcher and never redispatch a running or spent identity. Publish evidence in separate commits after verified readback. Leave the reviewed evidence and dashboards unchanged.

## 3. Study B · isolate the clock and the grid

**Question.** Do the detour, ranking, wait substitution and modeled loss persist when only one numerical choice changes?

Freeze `span_j1_175_j2_175 / application / application_000`, mounted endpoints from the bank, direction (0, 1), force 0.25, feed reference 0.10, and exact deadline 9.293210426824375 scenario seconds. Retain normalized effort and rate constraints, verified branch rules, charged stationary waits, positive integer move durations and exact horizon arrival. At clock K use deadline/K. All settings below hold edge sampling at 32.

| Compare coarse → fine | Held fixed | Purpose | Cells |
| --- | --- | --- | ---: |
| 65/32/128 → 65/32/256 | Grid 65 | Coarse clock sensitivity | 12 |
| 65/32/256 → 65/32/512 v6 | Grid 65 | Decision on 256-tick loss accuracy for this task | 12 |
| 65/32/256 → 129/32/256 Study A | Clock 256 | Grid sensitivity at the same deadline and tick size | 12 |

**Execute 256 first, then 128 within each fresh phase.** The two fresh settings and two archived settings give 48 unique timed observations. They form 36 comparisons because the new 256 result is shared. The original v6 versus Study A difference alone changes two factors. These three comparisons still do not identify a grid–clock interaction everywhere.

1. In `calibration_probe.iter_calibration_case` select the single exact task **before** the cold lattice or solver. The ordinary timed iterator expands to four tasks. The single-task probe also requests primaries by default. Use timed-only execution with `include_primary=False`, `include_timed=True` and verify the actual dispatch list. Per clock use 3 arms × 2 domains × 2 policies. No primary objective, other task, 512 or 129 solver call.
2. Match B's spatial graph to v6, including 22,203 nodes, 159,456 directed edges, graph digest, exact task attachments and physical identities. The 129-grid record has a different graph by design. Cross-check physical inputs, cost semantics, solver compatibility and model digests across archives. Preserve original provenance with an explicit key crosswalk. Archived primaries are outside B. A mismatched reference leaves that comparison open.
3. Use `TimingWorkContract` per phase and shape. The existing task-only work map cannot distinguish the two clocks. Bind graph, horizon, arm, domain and policy in all proof and wait/no-wait joins. Require 24 independently validated timed outcomes per writer, including a checked optimum or typed outcome for each. Revalidate both sets in the sealed reader. Keep exact-horizon reachability, optimistic bounds, unresolved and infeasible statuses distinct. Verify inclusion of no-wait schedules and feasibility of a doubled schedule where the graph and physical model match.
4. Report losses and signed work, copper and drag, U travel, Q length and extrema, time outside historical B, exact waits, longest move, minimum moving speed and duration-weighted 10th percentile and median. Compute times from the piecewise schedule, splitting boundary crossings. Compare ordered Q vertices after collapsing waits and compare RMS/max Q separation at 513 fractions of elapsed time and separately Q arc length. Preserve true motion at slow speeds. State whether rankings or path choices change, even when loss passes.
5. Issue separate clock and spatial verdicts. A passing 256→512 test supports a task-specific loss claim only for covered comparisons. A coarse-clock failure or changed ranking remains visible. Do not use either to suppress R. Publish B's verified packet, limits and exceptions before advancing normally.

## 4. Study R · paired mechanism behavior

**Question.** When does a four-bar change the route, and what travel, capacity or fixed-feed loss does that buy compared with its matched gearbox?

| Dimension | Frozen selection |
| --- | --- |
| Cases | `span_j1_095_j2_095`, `span_j1_145_j2_145`, `span_j1_175_j2_175`. Use the actual mounted bounds. Labels indicate span. |
| Tasks | `neutral_000`–`003` and `application_000`–`003` repeated in each case. Exact starts, goals and direction components in `blocks.csv`. |
| Arms | Four-bar, span-matched gearbox, identity on shared Q. Do not refit the gearbox in B. |
| Domains | Historical B and the full paired certified extension. Retain the B vertices, edge rules, spacing, seams and exact attachments. |
| Primary objectives | Minimum U arc length, maximum sampled sustained directional load with inherited tie rules, minimum normalized loss at fixed feed. Independently optimize each. |
| Settings | 33/16 → 65/16 for grid effects, then 65/16 → 65/32 for quadrature effects. Report at 65/32 regardless of sign or numerical verdict. |

- Build 9 case–setting batches per writer. Each batch carries 8 physical tasks × 3 arms × 2 domains × 3 objectives = 144 outcomes. That gives 432 per setting, 1,296 per writer. Reuse setup only inside an exact input identity. In particular `neutral_002` has a tiny nonzero X component. Do not round it into the application direction.
- In `calibration_batches.py` and `calibration_probe.py` share the primary path, set timing inapplicable and serialize `timed_ticks=null`. Do not instantiate a timing engine or enter timed search or proofs. Keep the old single-axis guard unchanged. Use the exact three-setting allowlist with the reduced comparison pivot **65/16**. The historical guard anchored at 65/32 rejects 33/16.
- Use `expected_attempt_keys` and `frozen_input_digests` for the calibration roster with timing off and the new workload digest. Keep `execution_for_row`, fresh `ExpectedGraphCache` per phase and `validate_execution_operand`. Extend family-specific observation metadata to reflect only executed work. Keep route demand, safe request, sampled versus certified endpoint flags, ideal unbounded outcomes, feasible incumbents, optimality gaps and signed power checks. Apply the existing fixed-feed scenario, including force 0.25, joint feed 0.10, unit winding coefficients and viscous coefficients 0.05.
- **Capture the atlas data during the 65/32 pass.** Budget one separate control bundle per case–task–arm–domain, 144 total. Retain indexed direction-specific force maps and failure masks, ordered U/Q/X paths, weakest point and limiting actuator, effort and speed histories, matched-route and direct controls. Reuse `search/widest.py::load_travel_frontier` at 0.25, 0.50, 0.75 and 1.00 plus unconstrained and both route limits. Keep unreachable and unresolved thresholds. Verify monotonicity where defined. Reuse arrays and store shared maps once by digest. Reconstruct traces on the actual admitted domain. Do not clip excursions to B or interpolate a frontier from two optima.
- Replay each arm's chosen physical Q routes under the other paired transmission where valid. Use equal physical paths to separate transmission effects from route choice. Keep failures explicit and control records outside primary denominators. Use true fixed-feed durations for loss. Travel/load paths without time use arc length or clearly identified fixed-feed replay. Do not imply a timed result on the other 23 blocks.

## 5. Make the decisions explicit

Use the existing `acceptance.py` classifications and thresholds on the declared joins. Keep generation, independent replay and sealed verification distinct. Completeness, numerical stability and scientific direction are separate fields.

- Match by stage, case, bank, task, arm, domain and objective, with the two declared settings in `comparisons.csv`. B has 3 steps × 2 domains × 2 policies = 12 groups of three. R has 2 steps × 2 domains × 3 objectives = 12 groups of 72. Check all **900 paired comparisons**. Never pool groups to rescue a failure.
- For common finite nonzero optima require `abs(fine − coarse) / coarse ≤ 0.02` on at least 95% in each group. With three comparable values all three must pass. With 72 require at least 69. For either value zero require every absolute gap ≤ 1e−8. Matched infeasible and ideal-unbounded outcomes stay outside numerical denominators. Preserve all counts. Fail a group if it lacks any common finite pair, a status, value kind or feasibility classification changes, feasibility remains unresolved, or an expected optimum is unavailable. Missing records also block completion.
- For B require all four 256→512 groups for the 256-tick loss verdict. Report 128→256 and the four spatial groups separately. For R require both refinement steps per objective and domain to call it stable on the tested steps. Publish worst differences, sign reversals, ties, denominator changes and unresolved exceptions. Do not relax tolerances, switch settings or replace tasks after seeing results.
- For each R setting, enumerate 144 four-bar/gearbox contrasts. Show raw four-bar minus gearbox and percentage relative to a positive gearbox value on comparable optima. Lower favors travel and loss, higher favors capacity. Report identity separately. Summarize all four feasibility cells, unknowns and common finite counts per case × bank × domain × objective. Show the four task-level values, median and range in each stratum. Show the change from B to full at fixed case, task, arm and objective. A gain in one optimum does not mean that one route achieved every optimum.

## 6. Operating proposal for the execution session

**This plan grants no launch authority.** The included paste-ready instruction can give Codex one bounded start per study if the owner explicitly sends it. No predecessor allowance carries forward. These figures cap the proposed attempts. Actual running times remain uncertain. Both B clocks share B's one start and all R batches share R's one start.

| Proposed envelope | Per numerical phase, CPU / elapsed h | Preparation, transitions, offline and reporting, CPU / elapsed h | Total CPU / elapsed h |
| --- | ---: | ---: | ---: |
| Study B | 10 / 14 | 2 / 6 | **32 / 48** |
| Study R | 7 / 10 | 3 / 6 | **24 / 36** |

Each study includes three numerical phases, one generation, one fresh independent replay and one sealed reader checking both writers. Count supervision and teardown inside each phase. Meter first charged preparation through offline settlement and reporting. Do not add overlapping counters twice or transfer unused allowances. Runs are sequential. The ceilings sum to 56 CPU-hours and 84 elapsed hours. The larger historical v6 job used 43.58 CPU-hours and Study A used 11.42. Neither measured the new shapes.

- Propose the same monitored operating limits as the successful spatial run for both new scopes, **4 GiB tree ceiling, 3.5 GiB early stop**, replacing the previous smaller handoff's proposed 2 GiB ceiling only for these new studies if explicitly adopted. One worker, one numerical thread on the qualified host. Target 200 ms samples. Use the larger civil or monotonic gap. Charge gaps over 2 s in full. Stop above 5 s individually or 10 cumulative flagged seconds per phase. Account for every process and phase. Keep sleep prevention outside the numerical worker tree. Sampled monitoring can miss transient peaks.
- Before each launch, qualify actual shape, work, archive, retained and temporary storage, reader reserve, phase ceilings, dependency versions and host. Include B proofs and R control costs. Qualify exactly the work in the two new rosters. Record the projection and uncertainty, no completion guarantee. If a phase cannot fit, identify the exact limiting term and preserve independent work. Do not silently downsize, overspend or consume starts for reconnaissance.
- No numerical retries, no automatic restarts. On resource, authority or integrity failure, stop the affected work, retain immutable partial records and spent-start status, identify remaining keys and provide the narrow reproducer. If B cannot finish, settle its status and allow independently authorized R to proceed when its own inputs and controls are intact. A shared integrity problem blocks dependent work. An unfavorable or resolution-limited numerical result is a valid finding.

## 7. Finish the finite 2R chapter

Build a self-contained, browser-tested `index.html` from sealed data, plus downloadable CSVs, decision JSON, a one-page research summary, claim ledger, checksums and reproduction commands. Use the existing Study A index as a visual reference where available. Do not require an old temporary file to rebuild the report.

1. **Planning first.** Lead with how often the four-bar saves travel, sacrifices capacity or reduces modeled loss. Include counts, magnitudes, paired plots by bank and case, uncertainty, exceptions and counterexamples. Compare the clock and grid runs in a separate timed panel. Show whether each conclusion survives the tested numerical changes.
2. **Explore the motions.** Include synchronized U/Q/X views, range overlays, the force map and limiting point, speed and effort histories, load–travel curves, motion versus exact waits, and copper/drag accounting. Offer all 24 blocks. Apply the pinned per-bank selection rules on 65/32 full-paired load contrasts for fixed ID, endpoint-limited, closest to zero, most adverse negative and exploratory 145/145 examples. Show absent categories and duplicate labels. Never rebrand closest-to-zero as a true tie.
3. **Audit.** Test the actual rendered page and exports against fresh readback, including filters, endpoint geometry, schedule playback, missing values, chart labels, mobile layout and offline use. Put CPU, memory, phase receipts and hashes in a secondary panel. Keep model limitations visible. Three selected symmetric cases cannot establish population or asymmetric performance. Fixed-feed and exact-deadline losses answer different questions.
4. **Decide.** Require both archives, offline verification, all 1,320 fresh slots, 144 control bundles, 900 classified comparisons, passing correctness controls, atlas checks and an honest limitation ledger. If all tested groups pass use `reduced_verified_stable_on_tested_steps`. If verification is complete but numerical limits remain, use `reduced_verified_with_limitations` and restrict claims to the represented cases and settings. If required evidence is missing, a control fails, or comparisons cannot be interpreted, use `incomplete_execution` and identify the gap. Deliver the available findings either way. Record the reduced review decision separately and leave owner acceptance pending.
5. Commit the derived packet separately, record source, admission, evidence and report revisions without circular hashes, and open a draft PR on the continuation branch when available. Do not merge or tag. Do not count these results toward the 2,880-row calibration, 39,168-row deterministic campaign or V4.7. Stop before 3R, dynamics, games or a new campaign.

See `RUNBOOK.md` for implementation tests, handoff checks and delivery files. The immediate next action in an approved Codex run is to implement these two scoped adapters, verify the fixtures and launch B. Avoid a general hardening sprint.
