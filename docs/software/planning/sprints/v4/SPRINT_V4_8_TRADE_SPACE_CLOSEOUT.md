# Sprint V4.8 — Cross-column trade space and review handoff

- **Status:** authorized for the continuous V4.8 completion attempt; implementation and evidence pending.
- **Authorization:** the owner's 2026-12-08 instruction, recorded in [the execution package](../../codex/V4_8_COMPLETION/README.md).
- **Depends on:** verified V4.4–V4.7 evidence and unchanged predecessor identities.
- **Work packages:** V4-800–V4-809.
- **Fresh result root:** `results/v4_review/v4_8_trade_space_closeout/`.
- **End state:** complete implementation and evidence **ready for owner review**, without automatic merge or a claim of human acceptance.

## 1. Scientific purpose

Explain what the same kinematic transmission changes across planning, velocity generation and tracking, static force, and continuous flow. Identify application-specific benefits, costs in other columns, policy dependence, and unresolved limits.

Mixed or null findings are acceptable. Completion requires trustworthy evidence and a faithful account, not a finding that four-bars are better.

Scope remains the declared planar 2R robot, certified monotone population, normalized actuator domains, fixed physical tasks, and explicit numerical policies. Do not claim dynamic/energetic superiority, human-joint equivalence, collision benefit, redundant/spatial generality, or universally reduced planning complexity.

## 2. Audit evidence before synthesizing

Build a machine-readable inventory joining every cited result to:

- source revision and environment;
- geometry, mechanism, mount, certificate, and rank policy;
- exact task and task-bank digest;
- arm, column, solver/controller, and numerical policy;
- artifact path and digest;
- attempted/successful/failed/missing status;
- estimand, denominator, uncertainty, and limitations.

Distinguish four evidence classes throughout:

1. Historical retained results with their original scope and known defects.
2. New corrected deterministic controls and atlases.
3. Completed population and independent confirmation.
4. Proposed, unavailable, blocked, or incomplete work.

Do not relabel a historical figure as newly corrected evidence. Derived views of frozen raw data need their own root, generator identity, and manifest. The early A*/Dijkstra plots are historical motivation, not V4.4 tracking or V4.7 population evidence.

V4.8 may assemble an honest partial handoff when a predecessor is blocked. Its `ready_for_review` status nevertheless requires all mandatory predecessor gates and matrices. Report assembly cannot manufacture missing evidence.

## 3. Required synthesis

### 3.1 Shared physical explanation

Lead with the common map

\[
U \xrightarrow{g_m} Q \xrightarrow{f} X,\qquad J_{xu}=J_fJ_g.
\]

Connect findings to their declared objects: actuator-travel metric and goal representation for planning; velocity pushforward and inverse policy for tracking; effort pullback for force; mobility and gradient definition for flow.

Separate intrinsic geometry, task distribution, and solver/controller policy. A change in node expansions, reference scaling, graph representation, or damping is not automatically a change in physical capability.

### 3.2 Cross-column comparisons

Join common mechanism/task records and display:

- actuator travel versus terminal force;
- actuator travel versus tracking demand/error;
- tracking performance versus flow convergence/travel;
- directional velocity versus directional force at the same physical state and declared normalization;
- corresponding success/failure and coverage measures.

Separate neutral/application tasks and common-physical/capability-normalized tracking. Put conditional comparisons beside unconditional status rates. Use actual values, common axes, units, and declared scales.

Do not introduce a universal combined score. Pareto-style views need explicit metric directions, uncertainty, and missingness. Dominance claims require defined metrics on the same tasks and policies. Unbounded, missing, or failed values are not favorable finite scores.

### 3.3 Representative examples

Freeze this deterministic example-selection rule before rendering:

1. Identity/control example.
2. Median mechanism in each pre-outcome geometry stratum.
3. Largest absolute paired effect for each primary metric, explicitly labeled an extreme.
4. A singularity, failure, or resolution-sensitive example for each relevant failure family.

Break ties by stable IDs. Distinguish illustrations from typical-effect estimates. Link every example to its raw record and paired comparison.

## 4. Claim ledger

Create `claims.json` and a readable table with:

| Field | Meaning |
| --- | --- |
| `claim_id`, `text` | Stable ID and precise claim |
| `scope` | Robot, population, physical tasks, column, policy, comparison |
| `estimand` | Formula, normalization, denominator, failure treatment |
| `evidence` | Exact artifact/record IDs and digests |
| `uncertainty` | CI or deterministic/refinement bound |
| `confirmation` | Independent confirmation or explicit absence |
| `disposition` | `supported`, `qualified`, `inconclusive`, `contradicted`, `not_tested` |
| `limitations` | Selection, coverage, singularity, numerics, implementation, external validity |

Predetermine claim families: four column effects, declared task dependence, descriptor relationships, and tradeoffs. Evidence may change a claim's disposition; it must not silently change the target population or metric.

Use `qualified` for policy/subset/numerical/finite-bank limitations and `not_tested` for unavailable secondary comparisons or held extensions. A unit test cannot support a population-effect claim.

No new literature-novelty claim is required by this package. If the report adds external technical claims, cite primary sources and distinguish project measurements from literature context.

## 5. Paper-ready deliverables

Produce a substantive Markdown research report covering:

1. Research question and explicit transmission role.
2. Physical model, coordinates, mounts, normalized inputs.
3. Design and fairness controls.
4. Shared geometry and deterministic validation.
5. Planning and representation/solver limitations.
6. Velocity/IK and tracking.
7. Static force, rank attribution, numerical diagnostics.
8. Continuous flow and coordinate controls.
9. Neutral/application-conditioned comparisons.
10. Population, uncertainty, failures, independent confirmation.
11. Cross-column findings and tradeoffs.
12. Limitations, negative results, and evidence needed next.
13. Reproduction commands and source/evidence identities.

Keep full machine-readable tables and publication-quality vector/high-resolution figures. Each caption specifies axes, units, sample count, eligible subset, policy, normalization, and uncertainty. Diagnostic outliers remain accessible when regular-range plots use separate scales.

Provide a navigable HTML report with task/mechanism selection and canonical-record inspection. Review paired scales, keyboard operation, legends, orientation, labels, empty/error states, and actual joins. Claim browser execution only if observed; otherwise the required UI gate remains open.

PDF export is optional. Full reports, figures, and reproduction must not depend on a PDF tool.

## 6. Reproducibility and independent review

Implement and document a real reproduction entry point supporting:

- read-only schema/source/digest verification;
- a small deterministic validation run in a fresh isolated root;
- full frozen-campaign resume with exact remaining IDs;
- derived-report regeneration from retained raw rows.

A fast check is not a full campaign rerun. Record environment and skipped capabilities. Missing optional tools cannot turn an unexecuted scientific comparison into a success.

Use a separate reviewer process/agent when available. Supply design, source, raw records, and claims; ask it to challenge equations, identities, summaries, and conclusions. This internal review does not require human stage approval.

Independently reconstruct at least:

- selected U/Q/X maps and Jacobians from serialized mechanisms;
- paired task/reference equality;
- representative force/velocity/inverse-demand quantities;
- tracking/flow metrics from trajectories;
- population estimates, denominators, and confidence intervals;
- headline figure/table/claim references.

Repair defects and rerun affected gates. Retain failed audits and corrections. Changes affecting raw science require a new source/evidence attempt, not edits to historical records.

## 7. Work packages

| ID | Deliverable | Internal acceptance |
| --- | --- | --- |
| V4-800 | Evidence inventory/dependency lock | Required stages present; identities verified; historical/new/incomplete separated |
| V4-801 | Cross-column records and joins | Duplicate, mismatched-task, swapped-arm, and missing-record mutations fail |
| V4-802 | Primary comparisons/uncertainty | Frozen estimands/denominators; no hidden filtering |
| V4-803 | Examples and paired inspection | Reproducible IDs; canonical access; common scales/units |
| V4-804 | Claim ledger/scope audit | Every headline claim traceable; confirmation and limits explicit |
| V4-805 | Full report and figures/tables | All four columns, application/population evidence, mixed/negative findings |
| V4-806 | Executable reproduction/resume | Fresh isolated validation and read-only evidence check observed |
| V4-807 | Independent technical/artifact/visual audit | Findings recorded and repaired; no unresolved defect invalidating headline evidence |
| V4-808 | Next-extension decision | Evidence-based question/recommendation; no extension implementation |
| V4-809 | Committed regression, closeout, handoff | Exact final revision/digests; completed/open matrix; owner review pending |

## 8. Dimensional decision

Recommend one next extension, the question it answers, and why existing 2R evidence cannot answer it. Consider 3R redundancy, spatial geometry, obstacles, dynamics, and hardware separately.

Posture selection requires redundancy; energetic claims require dynamics/actuator models. Do not automatically open every extension or activate any in authorization. Improving existing evidence before adding dimensions is acceptable.

## 9. Honest completion and handoff

Set each passed implementation stage to `internally_complete`. The final mission state is `ready_for_review` with `owner_review: pending`; internal stage completion does not imply owner acceptance.

Create the concise repository review entry at `docs/software/architecture/notes/V4_8_COMPLETION_REVIEW.md`, linking the mission state, branch/commit, retained results, claim ledger, passed/open gates, and exact reproduction/resume commands.

The retained package contains the manifest, resolved config/source/environment locks, evidence inventory/join audit, claim ledger, uncertainty/coverage/failure summaries, report/figures/tables/inspector, independent findings/dispositions, reproduction/resume commands, final committed regression/quality results, predecessor-preservation check, next-step recommendation, and `REVIEW_HANDOFF.md`.

Keep the project on the mission branch. Commit source and evidence in reviewable stages. Do not merge, publish a paper, claim owner acceptance, or alter main.

Use two status axes:

- **Execution:** `ready_for_review`, `incomplete_execution`, or `blocked`.
- **Scientific conclusion:** supported, mixed, null/inconclusive, or contradicted, per claim.

`ready_for_review` requires actual implementation, mandatory campaign execution, and passed internal gates. Favorable findings or every precision target passing are not prerequisites. Missing mandatory matrices, unverified artifacts, unresolved numerical convergence, or unobserved required UI checks prevent this status.

After all required gates pass, set the mission ready for owner review and stop. Owner acceptance and merge are separate decisions.
