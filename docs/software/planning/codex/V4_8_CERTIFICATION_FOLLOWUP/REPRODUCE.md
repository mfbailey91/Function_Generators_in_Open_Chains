# Reproduce the Phase A checks

The baseline is `b3d4496cb9d8cac6bbb7fa922ed5d4188ea9d8cf`. The final
validated source is recorded in [progress.json](progress.json). The handoff
checkout also contains the archived-scale and independent review helpers. Its
tested algorithm source is identical to the pinned source.
Use the repository's declared dependencies, including `threadpoolctl`.
The observed Python, library and host identities are in the verification
record.

Run from the repository root of each checkout.

```sh
export PYTHONPATH="$PWD/src"
export PYTHONDONTWRITEBYTECODE=1
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
export BLIS_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1
phase_a_tmp=$(mktemp -d)
export MPLCONFIGDIR="$phase_a_tmp/mpl"
export RUFF_CACHE_DIR="$phase_a_tmp/ruff"
export MYPY_CACHE_DIR="$phase_a_tmp/mypy"
phase_a_docs=docs/software/planning/codex/V4_8_CERTIFICATION_FOLLOWUP
```

For baseline replay, use the three unmodified probes from the Phase A
handoff directory with the baseline checkout as their repository argument.
For final replay in the Phase A source checkout, run the same probes.

```sh
python "$phase_a_docs/verification/probes/v44_numeric_verifier_probes.py" "$PWD"
python "$phase_a_docs/verification/probes/ray_isotropic_acceptance.py" "$PWD"
python "$phase_a_docs/verification/probes/probe_resource_environment_identity.py" \
  "$PWD" --output "$phase_a_tmp/identity.json"
```

The last probe's exit code 0 indicates that it reproduced the historical
thread identity defect. On the corrected source, exit code 1 with
`recorded_environment_equal=false` and observed BLAS thread counts of one
and two indicates that the fingerprints distinguish the actual configurations.

```sh
python "$phase_a_docs/freeze_targeted_sample.py" "$PWD" > "$phase_a_tmp/targeted.json"
cmp "$phase_a_tmp/targeted.json" "$phase_a_docs/targeted_sample.json"
python "$phase_a_docs/audit_phase_a_sample.py" "$PWD"
python "$phase_a_docs/downstream_recheck.py" "$PWD"
python docs/software/planning/codex/V4_8_REVIEW_FIXES/reproduce_atlas_requested_solve.py "$PWD"
python "$phase_a_docs/prepare_resource_experiment.py" "$PWD" > "$phase_a_tmp/manifest.json"
```

The manifest builder reads frozen cell identities, the retained ledger, and
the actual execution configuration. It performs no timing or scientific
work. Its identity reflects the source and host running the readback. The
attached manifest pins the verified Phase A source and the recorded host.
It is prepared for owner review.

Reproduce the code gates with the ordered commands and test files in the
verification record. The full test suite can also run serially using
`python -m pytest -p no:cacheprovider`. Original result trees and both
V4.8 reports can be checked with the frozen-configuration diff and the
committed derived report verifier.

The separate frozen-scale tracking replay verifies the historical startup
selection and checks the same trajectories against those independent
reference speeds.

```sh
python "$phase_a_docs/replay_frozen_tracking_scale.py" "$PWD"
python "$phase_a_docs/verification/probes/independent_phase_a_probes.py"
```
