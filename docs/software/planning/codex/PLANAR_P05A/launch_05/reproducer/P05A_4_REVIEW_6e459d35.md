# P05A.4 independent implementation review

17 December 2026 · [Draft PR #35](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/pull/35) · [Reviewed revision 6e459d35](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/commit/6e459d35f7b8487be3e42544e1ce6c64c061abea) · [Changes since P05A.3](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/compare/cbe52ac457f2eacaf17de95f95beb867e2326a6e...6e459d35f7b8487be3e42544e1ce6c64c061abea)

**Request changes. Keep both proposed diagnostics held.** The reduced run is reproducible. It does not yet demonstrate that every accepted result belongs to the intended physical task, or that every paid publication can be recovered under its own storage allowance. Address these issues before spending time qualifying a machine for the full grids.

## What the positive result establishes

Both fresh rehearsals on the reviewed head verified 18 primary and 12 timed keys in each phase. The interrupted run preserved the first publisher and wrote only the missing generation shard on retry. Independent replay and clone readback returned the same scientific digest as the clean run, `e4714cc597f974f5c420ed40654c46686d2cdc768cc1aab5cfa6623fb01bfe03`. The measured enclosing CPU times were 28.86 and 36.73 seconds on the reduced control. They are not estimates for production.

The problems below were found with additional controls outside the checkout. The ordinary run reproduced the recorded result. I found no evidence that its force was actually changed or that a wrong scientific result was published. The pilot roots are still reserved. Some defects involve older code exercised by the new path.

## High priority findings

### 1. A changed physical task can pass generation and readback

[Contract construction](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/6e459d35f7b8487be3e42544e1ce6c64c061abea/src/inequality_mechanisms/experiments/planar_paths/p05a_diagnostic.py#L108) · [Scope validation](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/6e459d35f7b8487be3e42544e1ce6c64c061abea/src/inequality_mechanisms/experiments/planar_paths/p05a_diagnostic.py#L160) · [Measured graph check](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/6e459d35f7b8487be3e42544e1ce6c64c061abea/src/inequality_mechanisms/experiments/planar_paths/calibration_probe.py#L707)

On the 175/175 application 000 fixture at 5/4/16, I varied a single input in memory, kept the protocol digest and supplied task-bank hash unchanged, rebuilt the work contract and used the same modified object at both ends. In both cases the adapter accepted all 30 rows.

| Input | Expected | Supplied | Measured graph prefix | Accepted science prefix |
| --- | --- | --- | --- | --- |
| Control | Original | Original | `9bf123fb` | `e4714cc5` |
| Force direction | [0, 1] | [1, 0] | `875fd9b9` | `16673acf` |
| Force magnitude | 0.25 | 0.21 | `9bf123fb` | `a397be40` |

The caller can redefine the expected problem when constructing the contract. The reference graph digest in the scope check is used only for dimensions. The magnitude change even preserves graph identity. Both altered cases failed when the reader was explicitly given the original inputs. This distinguishes shared input drift from a failure of the numerical proof itself.

**Required correction.** Reconstruct the allowed reduced protocol from verified repository inputs at both boundaries. Permit only the declared numerical reductions. Verify actual task-bank contents, model, endpoints, direction, magnitude and independently derived graph identity. Test generation and readback separately with refreshed caller-side digests.

### 2. A publication can become permanently unfinishable

[Preflight](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/6e459d35f7b8487be3e42544e1ce6c64c061abea/src/inequality_mechanisms/experiments/planar_paths/p05a_recovery.py#L1160) · [Publication and checkpoint order](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/6e459d35f7b8487be3e42544e1ce6c64c061abea/src/inequality_mechanisms/experiments/planar_paths/p05a_recovery.py#L1198) · [Resume](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/6e459d35f7b8487be3e42544e1ce6c64c061abea/src/inequality_mechanisms/experiments/planar_paths/p05a_recovery.py#L1744)

The real provider accepted an external publication for a 1,046,560-byte payload in the isolated 1 MiB fixture. The initial check left 200 bytes of retained capacity. The journal and checkpoint then consumed the space needed to finish linking. The meter recorded one custody event. Settlement refused the pending shard. Two reopens hit the same storage cap. A control leaving 5,000 bytes succeeded and reopened twice.

**Required correction.** Before the first irrevocable append, bound each live combination of staged bytes, previous and next ledgers, journal growth, links and required settlement metadata. Reject an unaffordable publication before the external event. Preserve already incurred CPU charges. Prove that either a clean refusal or a completed publication remains recoverable.

### 3. The meter can observe a different checkout from the writer

[Root selection](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/6e459d35f7b8487be3e42544e1ce6c64c061abea/src/inequality_mechanisms/experiments/planar_paths/p05a_meter.py#L393) · [Reservation match](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/6e459d35f7b8487be3e42544e1ce6c64c061abea/src/inequality_mechanisms/experiments/planar_paths/p05a_meter.py#L430) · [Settlement](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/6e459d35f7b8487be3e42544e1ce6c64c061abea/src/inequality_mechanisms/experiments/planar_paths/p05a_meter.py#L656)

After reservation, a second checkout containing a copy of the active archive at the same relative path satisfied the meter. The writer published 100,000 bytes in the original root. The meter reported **1,816 retained and combined bytes** from the other root. The writer settled, sealed and passed sealed readback. The control measured 103,452 bytes. This is an accounting error. The writer's independent archive-size guard still exists.

**Required correction.** Bind the active meter to the writer's actual locked directory or authenticated directory identity. Reconcile retained payload lower bounds with the publication inventory. Keep the existing portability policy after authenticated finalization.

### 4. Finalization can authorize a package the reader immediately rejects

[Terminal check](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/6e459d35f7b8487be3e42544e1ce6c64c061abea/src/inequality_mechanisms/experiments/planar_paths/p05a_recovery.py#L731) · [Final append](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/6e459d35f7b8487be3e42544e1ce6c64c061abea/src/inequality_mechanisms/experiments/planar_paths/p05a_recovery.py#L1365) · [Reader inventory](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/6e459d35f7b8487be3e42544e1ce6c64c061abea/src/inequality_mechanisms/experiments/planar_paths/p05a_recovery.py#L2272)

A stray log file or empty folder before seal allowed the durable authority to append `finalize`. Sealed verification then rejected the directory. In separate fault-injection cases, a ledger or journal change immediately after the manifest link produced the same terminal contradiction. The clean control passed. These are false completion records. The reader did catch the defects.

**Required correction.** Share a complete terminal-state validator between the writer, interrupted cleanup and reader. Check the roster before seal intent and validate ledger, journal, manifest, shard identities, links and required members immediately before finalization. In every failed case the authority must remain unfinalized.

## Other reproducible gaps

| Priority | Evidence | Correction |
| --- | --- | --- |
| High · [Producer evidence](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/6e459d35f7b8487be3e42544e1ce6c64c061abea/src/inequality_mechanisms/experiments/planar_paths/p05a_diagnostic.py#L316) | Matching row and terminal counts changed from 6,602 to 6,601 passed despite a recorded pass count of 6,602. Keeping only 24 of 122 events also passed. Negative hold counts and zeroed cell counts passed separately. A terminal-only count change was correctly rejected. | Check required event order, exact integer types, pass totals and terminal balances per key and attempt. Reject inconsistent events before they are accepted as evidence. The tests vary incoming telemetry, leaving the external store intact. |
| Medium · [Inherited worker output](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/6e459d35f7b8487be3e42544e1ce6c64c061abea/src/inequality_mechanisms/experiments/planar_paths/p05a_meter.py#L543) | A captured 1,048,577-byte output exceeded the temporary limit by one byte. Explicit capture censored the worker. Inheriting the same type of output stream reported zero temporary bytes and completed. | Require managed capture or discard by default. Handle inherited file streams consistently. |
| Medium · [Wall deadline](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/6e459d35f7b8487be3e42544e1ce6c64c061abea/src/inequality_mechanisms/experiments/planar_paths/p05a_meter.py#L590) | The 4 ms cap stopped a 100 ms sleep. A 6 ms sleep exited between polls and was classified complete after 15.40 ms of measured wall time. | Check elapsed time when reaping, before declaring success. Preserve the measured charge and a conservative stop disposition. The exact timing depends on scheduling. |
| Medium · [Topology memory](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/6e459d35f7b8487be3e42544e1ce6c64c061abea/src/inequality_mechanisms/experiments/planar_paths/p05a_timing_proof.py#L570) | On a 51-node, 264-edge graph, a one-byte local working limit still constructed hop bounds and returned a complete structural shortage at horizon one. The shortage is mathematically valid. The memory ceiling was not enforced during setup. | Preflight topology before allocation and apply the refined bound before cost or label allocation. A rejected budget must produce a typed incomplete disposition. |

## Readiness limits identified by code inspection

- **Aggregate work.** [Contract arithmetic](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/6e459d35f7b8487be3e42544e1ce6c64c061abea/src/inequality_mechanisms/experiments/planar_paths/p05a_work.py#L115) checks capacity at construction. [Reservations](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/6e459d35f7b8487be3e42544e1ce6c64c061abea/src/inequality_mechanisms/experiments/planar_paths/p05a_recovery.py#L1026) limit overall attempts and CPU. A new verifier has a fresh work counter. The production design still needs durable phase and aggregate charging across retries and sealed verification. This was already acknowledged in the implementation review.
- **Portability.** [Sealed readback](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/6e459d35f7b8487be3e42544e1ce6c64c061abea/src/inequality_mechanisms/experiments/planar_paths/p05a_recovery.py#L2121) requests read-only admission. The [pilot branch](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/6e459d35f7b8487be3e42544e1ce6c64c061abea/src/inequality_mechanisms/audits/planar_p05a.py#L314) still requires [the current machine fingerprint](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/6e459d35f7b8487be3e42544e1ce6c64c061abea/src/inequality_mechanisms/audits/planar_p05a.py#L414) and current executable trees. The isolated same-host clone substitutes its own registry, so it does not establish cross-host pilot portability. Verify the recorded source and deployment evidence for a sealed package and require live host matching for execution and resume. No admitted production archive was available to test.

## Decision and verification record

The worksheet reproduces a 1,879,048,192-byte preflight ceiling. The timing and spatial partial reservations are 534,046,300 and 1,674,998,855 bytes, leaving 1,345,001,892 and 204,049,337 bytes for all unbounded costs. The host still reports `unverified_processor_or_capacity`. I would fix the input and publication boundaries first, then enforce cumulative work and measure startup and shutdown on a qualified machine. Keep the current solver, independent proof and acceptance thresholds.

All 89 maintained P05A.4 tests passed on this head, including the four rehearsal cases. The two external 21-case suites also passed. The fresh review checked all 81 packet hashes, the candidate state, both conditional worksheets and the reduced controls. The [historical full-suite record](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/6e459d35f7b8487be3e42544e1ce6c64c061abea/docs/software/planning/codex/PLANAR_P05A/qualification_04/verification/software_gate.json) is inherited. I did not rerun all 2,890 IDs. The live V4.7 archive exception remains separate. The five registrations are reserved with zero verified scientific rows or campaign attempts. No tracked files, registrations or frozen evidence were changed.

The accompanying packet contains 23 additional checks. Fifteen assertions exposed gaps and eight neighboring controls passed. These are distinct test cases, several covering the same defect. Use the recorded case names and failure reasons to distinguish a fix from an unrelated early rejection.
