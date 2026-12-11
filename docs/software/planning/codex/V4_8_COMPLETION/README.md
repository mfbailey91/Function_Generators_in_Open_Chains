# Codex completion package — V4.4 through V4.8

**Prepared:** 2026-12-08. **Status:** execution package ready; research execution
has not been performed by preparing this package.

**Branch:** `codex/v4.8-completion-drive`

**Base:** `64cdc0822b4775368f530955dc146e1ec2a29ef6` (merged current V4.4 work)

**Repository:** <https://github.com/mfbailey91/Function_Generators_in_Open_Chains>

## Owner instruction and scope

> Take this current and create a codex package on a new branch to attempt to
> drive to V4.8 without interruption. We will rip on codex to "completion then
> review".

This authorizes an autonomous implementation and evidence attempt through the
existing bounded planar-2R V4 program. It supersedes the older requirement for a
new owner activation between V4.4, V4.5, V4.6, V4.7, and V4.8. It does not remove
mathematical validation, dependency gates, artifact protection, or final review.
The package does not authorize broader robot dimensions or physical models.

## Launch prompt

Paste this into a Codex task attached to this repository and branch:

```text
Execute the V4.8 completion mission on codex/v4.8-completion-drive.
Read AGENTS.md and docs/software/planning/codex/V4_8_COMPLETION/README.md,
mission.json, progress.json, EXECUTION_RUNBOOK.md, and the stage sprints.

The owner authorizes the complete V4.4-to-V4.8 sequence. Work continuously:
repair the five known V4.4 findings; implement and validate tracking; build
continuous flow; freeze and run the integrated task banks; run the bounded
paired population and confirmation study; produce the V4.8 scientific and
reproducibility review packet. Run internal checks, repair failures, and
advance automatically. Do not stop after one fix, one commit, or one sprint.

Use the existing architecture and accepted U->Q->X mathematics. Preserve all
frozen evidence and inherited scientific thresholds. Commit source before
generation and evidence afterward. Record failures and inconclusive findings
honestly. Do not call an unrun campaign or partial matrix complete.

Update progress.json and RUN_LOG.md so work survives runtime/context limits.
If resumed, continue the actual unfinished work rather than restarting.
Push reviewable commits to this branch. At the end produce the final review
packet and a draft PR if available; do not merge. Human review remains pending.
```

The prompt delegates the full mission. It cannot override a Codex runtime,
network, credential, or resource limit. If one occurs, leave a reproducible
checkpoint and use the same prompt to resume; do not label the attempt complete.

## Package map

| File | Purpose |
| --- | --- |
| `mission.json` | Baseline, scope, dependencies, result roots, frozen tree identities, and terminal requirements. |
| `progress.json` | Mutable execution checkpoint; initially every mission stage is unstarted. |
| `RUN_LOG.md` | Commands, decisions, source/evidence commits, gate results, blockers, and next actions. |
| `EXECUTION_RUNBOOK.md` | Verified current commands, environment setup, production protocol, and resumption. |
| `KNOWN_V4_4_FINDINGS.md` | Concrete correction targets and required adversarial acceptance cases. |
| `ACCEPTANCE_AND_REVIEW.md` | Completion criteria and the final review handoff. |
| `PACKAGE_REVIEW.md` | Independent review of this instruction package, corrections made, and preparation validation. |
| [V4.4 sprint](../../sprints/v4/SPRINT_V4_4_VELOCITY_DIFFERENTIAL_IK.md) | Finish verifier/view corrections, tracking, paired results, and closeout. |
| [V4.5 sprint](../../sprints/v4/SPRINT_V4_5_POTENTIAL_FLOW.md) | Potential functions, coordinate controls, integration, and flow evidence. |
| [V4.6 sprint](../../sprints/v4/SPRINT_V4_6_INTEGRATED_APPLICATION_STUDY.md) | Neutral/application tasks and an integrated four-column study. |
| [V4.7 sprint](../../sprints/v4/SPRINT_V4_7_PAIRED_POPULATION.md) | Calibration, pilot, fixed production, held-out confirmation, and inference. |
| [V4.8 sprint](../../sprints/v4/SPRINT_V4_8_TRADE_SPACE_CLOSEOUT.md) | Claim ledger, synthesis, reproducibility, and review handoff. |

## Initial state

The baseline already contains V4.0–V4.3B foundations and retained force evidence;
V4.4 instantaneous APIs, smoke, atlas, and reference helpers also exist. Five
V4.4 review findings remain. The latest reference helpers define common physical
tasks and a start-continuous circle, but no tracking runner or tracking evidence
exists at the baseline. V4.5–V4.8 are specifications in this package, not executed
studies. Preserve that distinction in every status report.

## Automatic sequence

1. Bootstrap the environment and verify immutable inputs.
2. Repair V4.4, build tracking, run and verify its required studies.
3. Complete V4.5 flow controls and evidence.
4. Freeze V4.6 tasks before comparative use, then produce the integrated report.
5. Freeze V4.7 population, estimands, policies, and seeds before production;
   execute the required production and confirmation matrices.
6. Complete V4.8 synthesis and reproducibility, independently audit the candidate,
   repair any defects, and prepare owner review.

Passing a stage gate advances execution; it does not require an owner message.
Do not rewrite historical "no automatic activation" statements: their historical
meaning is preserved and the new authorization is recorded in ACTIVE_SPRINT.md.

## Scope of completion

The target is a reproducible planar-2R demonstration of planning, velocity/IK,
static force, and potential-flow effects, including task-dependent tradeoffs and
a controlled population study. Favorable results are not required. Neither are
3R/6R, obstacles, dynamics, actual motor sizing, mechanism synthesis, or hardware.

All required evidence and checks must exist before `ready_for_review` is recorded.
An incomplete study may still have useful software and diagnostic results; call
it `blocked` or `in_progress` and identify the missing deliverables. Never replace
scientific completion with a documentation-only closeout.

## Progress record contract

Mission states: `package_ready`, `in_progress`, `incomplete_execution`, `blocked`,
`ready_for_review`. Stage states: `not_started`, `in_progress`,
`incomplete_execution`, `blocked`, `internally_complete`. An external runtime or
resource interruption with missing required work is `incomplete_execution`, not
a completed study. Owner review stays `pending` during this mission.

For an internally completed stage:

- `completed_work_packages` lists every stage ticket, including a baseline
  ticket closed by reference to its existing acceptance and any required repair.
- `evidence` lists each declared result root with its `root` and 64-character
  SHA-256 `files_digest`; a real `manifest.json` must exist there.
- `gate_records` contains the **final passing execution of each required gate**,
  with `command`, `exit_code: 0`, and repository-relative `log` path. Preserve
  prior failures and repair attempts in `RUN_LOG.md` and retained attempt logs;
  do not erase them or mix them into the final accepted gate summary.
- `blockers` is empty; every prerequisite is internally complete.

The package checker rejects missing evidence references and false stage
completion, but does not recompute scientific acceptance. Independent stage
verifiers, executed tests, and the final audit remain required.
