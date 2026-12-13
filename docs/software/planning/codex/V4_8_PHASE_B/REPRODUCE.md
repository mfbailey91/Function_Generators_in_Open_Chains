# Phase B diagnostic

Phase B measures the fixed five-cell diagnostic. The first cell is the
previously censored A* request on the 129×129 lattice with 32 edge samples.
The matching Dijkstra request and the three dt=0.0025 flow requests follow
in their frozen order. The flow horizon stays at 20. The package is separate
from calibration and production evidence.
[Phase A manifest](../V4_8_CERTIFICATION_FOLLOWUP/phase_b_manifest.json)

## Runtime and launch

The measured runtime uses the project's NumPy 2.4.6 and an isolated genuine
SciPy 1.17.1 CPython 3.11 macOS 12 arm64 wheel. The wheel SHA-256 is
`e18f12c6b0bc5a592ed23d3f7b891f68fd7f8241d69b7883769eb5d5dfb52696`.
The preparation record identifies the wheel and the resolved OpenBLAS
libraries with one active thread each. The launch captures the actual
configuration again on the committed source.
[Backend evidence](verification/backend_preparation.json)

From a clean, separately authorized checkout on the branch registered in
[mission.json](mission.json), configure the project Python to import the
verified SciPy wheel from an isolated directory. Use the previously retained
raw calibration checkout as the `--retained-calibration` argument. Its
contents must match the locked custody inventory. The resource guard also
reconciles the independent adjacent readback and the earlier diagnostic
journals.

```sh
export PYTHONPATH="$PWD/src:$phase_b_verified_scipy_site:$phase_b_threadpoolctl_site"
export PYTHONDONTWRITEBYTECODE=1
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
export BLIS_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1
python scripts/generate_v4_7_phase_b_diagnostic.py --check \
  --retained-calibration "$phase_b_retained_calibration"
```

When the launch is authorized and the registered root is fresh, the
`--run` mode performs the bounded measurement. It accounts for preflight
and subprocess CPU and installs the worker CPU limit before evaluating the
first cell. The native writer's pre-write quota also bounds publication
and temporary coexistence of files. RSS uses a watchdog margin and the
authoritative reaped high-water measurements. A reported ceiling breach
makes the measurement ineligible for qualification.

The `supervisor.jsonl` and `settlement.json` records preserve the work and
accounting even when the worker stops inside a stage. Retain the incomplete
package from a stopped run. Future resource bounds require independent
justification on the same execution identity and workload representation.
An upper budget bound needs more evidence than a single task or a censored
cold start.

## Verify the retained evidence

The already published diagnostic is at
`results/v4_review/v4_7_fine_resource_qualification` in evidence commit
`e552a2b548921e02aa0b12570265257ce1f1146c`. Its generating source was
`0f0349e7009be1e0a126bffb332d0082dd1fe22d`. The read-only auditor
checks the settled journal, frozen order and cell identities, active and
terminal statuses, resource debits, and both native inventories.
The scientific recomputation already ran in the budgeted worker.
From the checkout, with the project Python environment above:

```sh
python docs/software/planning/codex/V4_8_PHASE_B/verify_diagnostic.py \
  results/v4_review/v4_7_fine_resource_qualification
```

Compare the output with the retained [readback receipt](verification/readback.json).
The [committed archive custody record](verification/committed_archive_readback.json)
also records the exact lengths and SHA-256 hashes for every output file.

## Repeat the project checks

```sh
python scripts/check_v4_7_quality.py
python scripts/check_v4_8_quality.py
python scripts/check_v4_8_completion_package.py
python -m pytest
```

The final regression ran the complete collected suite across the six
[recorded file groups](verification/gates/regression_file_partition.json).
Each group used independent pytest and quality-tool cache directories.
The commands, full regression receipt, and the earlier failed attempt
are in [verification](verification/). The
[resource findings](RESOURCE_FINDINGS.md) record the measured scope and
the remaining campaign allowance.
