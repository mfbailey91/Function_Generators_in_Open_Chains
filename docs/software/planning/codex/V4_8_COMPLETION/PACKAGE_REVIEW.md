# Execution-package preparation review

**Date:** 2026-12-08. **Disposition:** package ready to execute; research stages
remain unstarted in `progress.json`.

This is a review of the Codex instructions, contracts, and preparation utilities.
It does not accept V4.4–V4.8 implementation or claim any new scientific result.

## Independent instruction review and resolutions

| Finding | Resolution |
| --- | --- |
| Occupied-root prohibition conflicted with long-run resume. | Fresh generation refuses occupied roots. Explicit validated resume may append missing work in an identified incomplete package, after source/config/bank and completed-shard checks. Completed shards/packages remain immutable. |
| Sprint disposition `incomplete_execution` was absent from the progress checker. | Added consistently as an allowed mission/stage state; it cannot satisfy a completed dependency or review readiness. |
| Failed gate history could prevent a repaired stage from completing. | Defined `gate_records` as final passing required-gate executions; failed attempts and corrections remain in RUN_LOG.md and retained attempt logs. |
| Optional OMPL capability could block the primary native four-column matrix. | New V4.6/V4.7 OMPL runs are explicitly supplementary. Capability absence is recorded and supports no new OMPL claim; primary native-column gates remain required. |
| A smoke and full study could compete for one occupied output root. | Registered separate V4.5 and V4.6 smoke roots; completed smoke evidence is not extended in place. |
| Task-bank freeze could be read as occurring after mechanism calibration. | V4.6 freezes task membership and physical values before any per-mechanism evaluation. Numerical calibration can choose only the declared resolution settings. |
| Preparation-state tests could prevent progress from advancing. | Tests accept every valid mission state and construct independent unfinished fixtures to test false-completion rejection. |

The independent review also checked the flow-policy algebra, common physical
domain, pairing and task scaling, mechanism-level population units, fixed-N
production/confirmation, and historical evidence protections. Numerical defaults
remain prospective and require the actual implementation/calibration gates.

## Preparation validation

- Package checker passes: all local package/sprint links resolve; output roots
  do not overlap; the initial progress is consistent; all 14 baseline result
  trees and two frozen tracking contract blobs retain their Git identities.
- Nine focused preparation/lifecycle tests pass. Five test the package and
  mutation/refusal behavior; four check current/historical authorization and
  closeout-document consistency. No historical scientific package is regenerated.
- Scoped Ruff lint and formatting pass for the preparation checker and changed
  test files. Whitespace checks pass.
- An initial lint pass found import ordering and line-length issues; formatting
  and the import fix resolved them before the passing gate.
- The focused pytest run emitted one third-party AnyIO pytest-plugin deprecation
  warning. It did not alter test outcomes.

Exact focused test selection:

```bash
python -m pytest -q \
  tests/v4/test_v4_8_completion_package.py \
  tests/v4/test_v4_3_activation.py \
  tests/v4/test_v4_3_closeout.py::test_historical_closeout_does_not_reauthorize_original_work \
  tests/v4/test_v4_3_closeout.py::test_closeout_records_verified_package_identities \
  tests/v4/test_v4_009_closeout.py::test_v4_0_closeout_did_not_auto_authorize_later_columns
python scripts/check_v4_8_completion_package.py
python -m ruff check scripts/check_v4_8_completion_package.py tests/v4/test_v4_8_completion_package.py tests/v4/test_v4_3_closeout.py
python -m ruff format --check scripts/check_v4_8_completion_package.py tests/v4/test_v4_8_completion_package.py tests/v4/test_v4_3_closeout.py
git diff --check
```

The preparation environment used Python 3.12.16, pytest 9.2.0 and Ruff 0.17.6,
with validation-only dependencies installed outside the repository. Codex should
create and record its own real project environment using EXECUTION_RUNBOOK.md.

The full scientific regression suite, retained scientific artifact verifiers,
new tracking/flow/application/population runs, and browser review were **not**
performed by preparing this package. They remain explicit execution work.

## Practical limit

The population matrix is substantial. Its production-plus-confirmation flow
upper bound before early termination and valid caching is approximately 368.64
million integration steps at the default timestep. Calibration must measure
runtime and storage before the full campaign. The 24 CPU-hour / 8 GiB campaign
envelope is a bounded attempt, not a promise that the full study will fit.
Resource exhaustion must checkpoint an incomplete campaign and cannot be
reclassified as an inconclusive completed study.
