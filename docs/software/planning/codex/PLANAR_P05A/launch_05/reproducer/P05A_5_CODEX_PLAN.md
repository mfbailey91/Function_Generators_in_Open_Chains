# P05A.5 · Get the planar 2R study to a run decision

17 December 2026 · [PR #35](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/pull/35) · [Reviewed source 6e459d35](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/commit/6e459d35f7b8487be3e42544e1ce6c64c061abea) · Proposed Codex work order

**Make the next decision about running the experiment.** Build and exercise the real worker, independent replay and resource admission paths while fixing the defects that affect them. Return exact launch commands, the measured limits for each proposed probe, and a specific disposition for each missing input. Continue the campaign software work in parallel. Avoid another general review cycle.

**Today the scientific runs are held.** The rehearsal deliberately rejects both full shapes. The admission checker also rejects writes for calibration, deterministic results and derived review. The current session cannot verify the Mac’s processor and capacity. The registered project scope is software only and the resource allowances are empty. These are separate barriers. A faster machine alone would leave the code and authorization barriers in place.

## 1 · Decide early whether the study fits

Start the host check immediately. Do this concurrently with the first software tests. Use one numerical thread and one worker. Stay outside every registered output tree. Record the actual source, runtime, BLAS/LAPACK, storage, processor and available capacity. Run the project’s own execution identity check. On Darwin it requires the processor model, active and installed logical CPUs, physical cores and physical memory. This session returned `unverified_processor_or_capacity`. Record inaccessible fields and the failing operation. A missing reading says nothing about how much RAM is installed.

| Proposed run | Grid / edge samples / ticks | Modeled simultaneous bytes | Bytes left before early stop | Recommendation |
| --- | --- | ---: | ---: | --- |
| Timing | 65 / 32 / 512 | 534,046,300 | 1,345,001,892 | First candidate if qualified |
| Spatial | 129 / 32 / 256 | 1,674,998,855 | 204,049,337 | Check feasibility immediately |

These are **partial reservations**. The 2 GiB ceiling leaves a 256 MiB watchdog reserve, giving 1,879,048,192 bytes for preflight. The table uses the P05A.4 concurrency assumptions. Compare costs at matching lifecycles. If unavoidable additional costs at peak overlap exceed the residual, reject that design promptly. A smaller observed peak leaves qualification open until the remaining costs have credible upper bounds. Do not add peaks from mutually exclusive phases or present a sampled maximum as a bound.

1. Profile the actual supervisor and the actual worker entry point with a no-solve startup, isolated small fixture, normal exit and forced stop. Measure generation and independent replay separately. Include libraries, heaps, all simultaneous children, staging and serialization, proof, retry, sealed verification, polling growth and teardown. Bound unsampled allocations. Distinguish observed and bounded costs for CPU, wall, work, live memory and retained, temporary and combined storage.
2. Use the existing qualification worksheet and independently checked deployment inputs. Record which term fails or remains unknown in each phase. If the present environment cannot attest capacity, finish the executor, tests and portable measurement command. Do not invent a processor identity or borrow a historical runtime.
3. Deliver an exact feasibility decision per shape, even when the answer is held. If timing qualifies and spatial fails, state whether a timing-only measurement still informs a documented next decision. Avoid spending a timing allocation solely to unlock a calibration that remains impossible. A separately reviewed concurrency change may be considered on measured evidence. Do not weaken the memory guard.
4. Prepare one prospective decision sheet covering the clock, host, finite generation, replay, retry, verification and stop allowances, CPU and wall caps, storage, work, maximum attempts and total owner-authorized spend. List unknowns explicitly. Present both probes together where possible. Never turn an estimate into an approved allowance.

**When a forecast becomes defensible.** After an admitted probe, report elapsed time to a verified result or censor and the measured stage breakdown. Forecast each campaign only from matching resource keys and independently supported bounds. For serial execution, sum nonoverlapping wall costs, including setup, replay, retry reserve and verification. Show the assumptions, coverage and outstanding keys. A 5/4/16 rehearsal or a single large pilot cannot establish the full runtime.

## 2 · Implement one vertical path and its tests

Work on `codex/planar-load-paths` at the reviewed commit or a verified descendant. Keep the unrelated V4.7 worktree untouched. Read the checkout instructions and active planning files in order, then the PLANAR_PATHS source plans, applicable ADRs, PLANAR_P05A mission, progress, run log, resource plan, corrective_03, qualification_04 and the attached independent review. Respect all current holds. Give each source file a single integration owner.

| Parallel work | Primary owner and files | Required result |
| --- | --- | --- |
| Execution and inputs | Worker owner · `p05a_diagnostic.py`, `p05a_protocol.py`, `calibration_probe.py`, new runner and thin CLI | A registered run resolves its inputs from the repository. A supervisor launches the exact worker. Independent replay uses a fresh process. |
| Publication and sealing | Archive owner · `p05a_recovery.py` | A refusal leaves a recoverable state. Every authorized finalization can be independently read. |
| Limits and charging | Meter owner · `p05a_meter.py`, `p05a_supervisor.py`, `p05a_work.py`, `p05a_timing_proof.py` | The real writer, worker, proof, retry and readback share enforceable limits. Coordinate ledger fields with the archive owner. |
| Admission and campaign | Admission owner · `audits/planar_p05a.py`, `audits/p05a_qualification.py`, `calibration_resources.py`, `p05a_calibration.py`, review adapters | Stage-specific checks and tested execution routes through deterministic output and independent derived review. |
| Independent checks | Reviewer · tests and external evidence only | Validate rejection causes, positive controls, interrupted runs, host assumptions and the decision sheet. |

### Deliver the missing execution path first

- Keep the hard rejection in the rehearsal adapter. Implement an admitted worker path for the two registered IDs. Factor shared calculations so isolated and admitted executions exercise the same numerical kernels. Keep admission, root selection and settlement under supervisor control. No test flag, environment switch or arbitrary output path can grant production access.
- Provide a read-only preflight that lists *all* unsatisfied conditions for each registered ID without creating a root, reserving an attempt or running a solver. Check deployment, protocol, graph, tasks, execution identity, budget, source cleanliness, authority, required predecessors and storage. Show the concrete launch, resume, replay and verify commands in the handoff. Verify that unauthorized invocation fails before mutation.
- Use a disposable registry, authority and repository in tests. Drive the real admission code, worker, replay, package seal and reader at reduced dimensions. Exercise an interrupted first publication and a new attempt that pays for all work and writes only missing shards. Check unknown spending, lost receipts, alternate roots, resource stops and finalized-package refusal. Confirm zero production writes throughout. A test double must never replace the function under test.
- Implement stage-specific campaign and review adapters behind the existing nonpilot refusal. Require a verified exact resource roster and budget for each campaign, and independent calibration evidence before deterministic admission. Exercise full roster arithmetic, missing and duplicate keys, incompatible source and cache records, failed numerical conditions, clean positive fixtures, and a separate, immutable derived review. Retain the refusal for unrecognized or incompletely qualified cases. No dummy admissions in tracked configs.
- Spell out **how qualification receipts are obtained** before a campaign can be funded. Use verified matching phase measurements or the existing independently checked same-key coverage proof where permitted. Show remaining profiling costs, source and protected destinations for any separately authorized qualification. Do not depend on outputs that could only come from the still-blocked campaign.

### Close the specific P05A.4 failures

The unchanged review packet has 23 tests. Six diagnostic tests, six archive tests and three limit tests failed at the reviewed revision. Preserve all eight passing neighbors. Add maintained tests for each cause before fixing it. Run the external packet unchanged against the committed candidate.

| Problem to close | Implementation and acceptance test |
| --- | --- |
| Changed physical problem | Independently reconstruct the approved protocol, task bank, endpoints, model, graph digest and dimensions at **both** generation and readback. Permit only the reduced fixture’s declared numerical changes. Recompute identities from contents. Change +Y to +X and 0.25 to 0.21 with fresh caller contracts. Reject each on both boundaries, including the case where the graph digest is unchanged. |
| Contradictory work evidence | Validate the typed ordered events required by each actual solver branch, by attempt, phase and scientific key. Reconcile pass totals, holds, cells, reconstruction and terminal counts with independent proof records. Reject 6,602 versus 6,601 relaxations, negative holds, zeroed cells and missing passes. Keep legitimate single-pass, structural and incomplete cases. Never hard-code the observed event count. |
| An unaffordable publication | Before any irreversible append, reserve every live combination of payload, draft, links, journal, old and replacement checkpoints, settlement, recovery and sealing metadata. Check retained, temporary and combined limits. The 200-byte slack case must refuse before a custody event and retain incurred charges. The 5,000-byte case must succeed. Reopen both twice. Test exact boundaries and crash points. |
| Meter follows a copied directory | Bind each live reservation to the writer’s locked directory identity and authenticated provenance before launch. Recheck through settlement. Reject a same-suffix copy and root substitution. A 100,000-byte publication cannot settle with only 1,816 bytes retained. Preserve legitimate sealed clone reads. |
| Irreversible false completion | Share a complete inventory and identity check between writer, interrupted cleanup and reader. Validate before seal intent and again after the final local change immediately before external finalization under the lock. An extra file or empty folder, or a changed ledger or journal after manifest link, must leave authority unfinalized. Retain unexplained files for investigation. |
| Limits bypassed | Manage or explicitly discard inherited stdout and stderr. Charge concurrent temporary storage, including 1,048,577 bytes against a 1 MiB cap. Evaluate elapsed time again at reap. Keep the real 4 ms test and add deterministic clock-boundary cases. Preflight topology before allocating hop arrays and refine before labels. A one-byte limit returns typed incomplete even at horizon one. |

Enforce cumulative work across fresh verifiers, retries, replay and sealed reads. Debit phase and aggregate attempts, cells, relaxations and cost before work. Test a work allowance of one attempt inside a recovery allowance of three. Recover original publisher identity across restart. Independent reads must use their own authorized accounting outside the sealed archive. Require a durable external authority, exclusive worker enforcement and independently auditable charges across the full lifecycle.

On the qualified host, require a new interpreter for independent verification. Preserve authenticated read-only clone handling. Keep live host checks for generation, resume and unfinished cleanup. A claim of cross-host portability requires a separate two-environment test using recorded source and deployment evidence. Defer that claim and unrelated optimization if same-host independent verification satisfies the contract.

## 3 · Scientific execution after positive admission

This section defines the route after the owner adopts the prospective design and finite allowances. The current work order authorizes software and isolated tests only. No need to request routine approvals between stages already covered by a valid future instruction. Respect each stage’s separate resource registration and dependency gates.

| Sequence | What constitutes evidence | Stop rule |
| --- | --- | --- |
| Timing probe | 175/175, application 000, 65/32/512. Generate 18 primary and 12 timed rows. Independently replay the same 30 keys and verify sealed bytes. | Record any censor, failed proof, missing key, identity change or spending uncertainty. |
| Spatial probe | Same physical task at 129/32/256 with its own budget. Verify another 30 keys. | A timing success supplies no spatial qualification. |
| Calibration | Qualify 150 resource keys. Execute 2,160 primary and 720 timed attempts in 44 planned shards. Independently reproduce all 40 comparison groups. | Failed or unresolved refinement blocks promotion. Retain the discrete result and denominators. |
| Deterministic 2R | Qualify 102 resource keys and a separate budget after acceptance. At the frozen 65/32 anchor run 17 cases × 128 tasks × 3 arms × 2 domains × 3 policies = 39,168 primary attempts. Replay and verify. | Account for every attempt, including adverse and unresolved outcomes. Keep controls and sensitivities separate. |
| Closeout | Separately admit the derived review. Reconcile manifests, all denominators, exclusions, uncertainty, resource costs and paired differences by bank, case and domain. Deliver U/Q/X views, force and loss traces, reproducible commands and a claim ledger. | Keep owner review pending. No inference to a mechanism population. |

Keep the physical deadline at 1.5 times straight joint distance divided by 0.10. The 128/256/512 clock ladder with reference 256 remains prospective. Refine grid, edge samples and clock one at a time. Preserve feasibility classification and permit no unexplained status flips. Require at least 95% of common finite nonzero comparisons within 2% per objective and domain, with absolute tolerance 1e−8 at zero. Use the unchanged configured tests, exact timing proof and rank rules. Report the tails and every denominator change. The final deterministic matrix contains primary routes. Timing sensitivity belongs to the calibration evidence needed for promotion under this design.

**Bounded exit.** If no supportable resource envelope exists, deliver the verified P05 coarse chapter with 12 tasks, 216 primary attempts, 72 pairs and 69 common finite comparisons. Keep three unresolved expanded-domain loss optima visible. Preserve `incomplete_execution` for the full study. A new reduced experiment or a change to the timing requirement would need a separately declared prospective design before seeing new outcomes. Avoid extending the work solely for general infrastructure, V4.7, C++ conversion or P06.

## 4 · Reproduce and hand off

Baseline commit `6e459d35f7b8487be3e42544e1ce6c64c061abea`. Use Python 3.11.15, NumPy 2.4.6, SciPy 1.17.1, threadpoolctl 3.6.0, pytest 9.1.1, one-thread OpenBLAS and the project’s OMPL dependencies. Use Node 24.24.0 for the offline inspector. Set PACK to the extracted packet path outside Git. Use a distinct clean checkout for the baseline if necessary.

```sh
export PYTHONDONTWRITEBYTECODE=1 MPLBACKEND=Agg
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
export VECLIB_MAXIMUM_THREADS=1 BLIS_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1
export PYTHONPATH="$(pwd -P)/tests/planar_paths:$(pwd -P)/src${PYTHONPATH:+:$PYTHONPATH}"
P=docs/software/planning/codex/PLANAR_P05A
(cd "$PACK" && shasum -a 256 -c SHA256SUMS)
(cd "$P/qualification_04" && shasum -a 256 -c verification/SHA256SUMS)
python -B "$PACK/check_p05a5.py" status
python -B "$PACK/check_p05a5.py" baseline
```

On the committed candidate, run these commands in fresh processes. The complete suite can use reconciled disjoint file groups with each collected ID accounted for.

```sh
python -B "$PACK/check_p05a5.py" candidate
python -B -m pytest -q -p no:cacheprovider "$P"/qualification_04/reproducer/test_p05a3_*.py
python -B -m pytest -q -p no:cacheprovider "$P"/corrective_03/reproducer/test_p05a2_review.py "$P"/corrective_03/reproducer/test_p05a3_fixture_control.py
python -B -m pytest -q -p no:cacheprovider tests/planar_paths tests/v4/test_v4_production_guard.py
python -B -m pytest -q -p no:cacheprovider
```

- Verify all 23 external controls with the intended rejection causes, both previous 21-case suites, 89 inherited P05A.4 cases and new tests. Reproduce the clean and interrupted 5/4/16 control with 123 nodes, 792 directed edges, 18 + 12 keys in each phase and scientific digest `e4714cc597f974f5c420ed40654c46686d2cdc768cc1aab5cfa6623fb01bfe03`. Prove matching scientific fields if separately versioning metadata.
- Run Ruff, formatting and strict mypy over changed code and the existing quality gates. Follow `qualification_04/VERIFICATION.md` for protocol, P01–P05, compatibility, candidate, clock, science and timing parity readbacks. Preserve 36 predecessor locks. The two original probe checks must each exit 1 with the expected censor, 33 historical locks, missing witness and zero verified rows. Reconcile the prior 2,890 IDs and additions. Report the known missing live V4.7 archive separately from any six-input hash-verified replay.
- Protect all historical inputs, revisions and results. The P05A.4 tree is `f3a910c258f4bc2e8067f55f7c609a78e89be09c`. Keep every reserved root empty. Verify paths, ancestors, symlinks and authenticated resume before any write. Never overwrite or reopen completed evidence. Commit tests and source before independent evidence. Record source and evidence identities separately.
- Record progress and run log updates. Put new receipts under a fresh `PLANAR_P05A/launch_05/` planning directory. Include raw checks, costs, code and evidence IDs, and one table giving each missing item, responsible party and executable next command. Distinguish implemented, verified, admitted, attempted and scientifically accepted. A held decision with a remaining software defect must identify the defect.

**Return one decision to the owner.** Give the first runnable probe with its exact finite envelope for adoption, or identify the specific unavailable capability or unaffordable bound and give the bounded closeout. Preserve the five reservations, zero scientific counts and `not_run` numerical status until a subsequent authorized execution changes them.
