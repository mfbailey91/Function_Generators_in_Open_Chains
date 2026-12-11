# Reproduce the V4.8 review corrections

Run from the repository root with the project's declared Python dependencies
and the environment recorded in `verification_summary.json`.

```sh
export PYTHONPATH="$PWD/src"
export PYTHONDONTWRITEBYTECODE=1
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1
v48_review_dir=$(mktemp -d)
export MPLCONFIGDIR="$v48_review_dir/mpl"
export RUFF_CACHE_DIR="$v48_review_dir/ruff"
export MYPY_CACHE_DIR="$v48_review_dir/mypy"
review_docs=docs/software/planning/codex/V4_8_REVIEW_FIXES
```

The December 11 review bundle with SHA-256
`da1635fa27935da475b74d64fd18a570fed269b1019982f5b4426c4e6315fc11`
contains the original numerical, resolution-dependency, and packet readback
probes. Its reproduction guide pins the reviewed commit
`54df6d8e3a0eb5e60a1e42689fa0b98e9c26f2fc`. Run those probes there to
reproduce the original defects. Run the numerical probe on the corrected
source to reproduce the three intended rejections.

```sh
python -m pytest -p no:cacheprovider -q \
  tests/v4/test_v4_4_artifact_f44_01.py \
  tests/v4/test_v4_4_tracking_artifact_verifier.py \
  tests/v4/test_v4_4_tracking_retained_execution.py \
  tests/v4/test_v4_7_population_resource_projection.py \
  tests/v4/test_v4_8_review_corrections.py
python "$review_docs/freeze_retained_sample.py" "$PWD" > "$v48_review_dir/sample.json"
cmp "$v48_review_dir/sample.json" "$review_docs/retained_sample.json"
python "$review_docs/audit_retained_sample.py" "$PWD" > "$v48_review_dir/impact.json"
```

The audit reads the original gzip blobs and frozen V4.4 configuration. It
checks each recorded SHA-256 and applies the corrected arithmetic and live
geometry checks to the selected records. The emitted source revision identifies
the checkout used for replay. Use the provenance in the retained audit for an
exact comparison. The sample excludes the rank-deficient tracking strata
unrepresented in the declared selection frame.

```sh
python scripts/generate_v4_8_review_corrections.py --verify
python scripts/check_v4_8_completion_package.py
```

For a generation replay, check out the report manifest's source revision on
`codex/v4.8-review-fixes` in a separate clean clone with all predecessor data.
At that revision the registered correction root is absent. Run
`python scripts/generate_v4_8_review_corrections.py --generate` followed by
`--verify`. Compare the generated file inventory and hashes to the retained
manifest. The renderer verifies predecessor content and writes one exact
registered sibling through the shared production preflight.

The diagnostic journals record each attempted cell and the actual CPU charge,
including the failed watchdog startup. The workload and its order were frozen
before execution. The resource readback uses the profiling host RAM capacity
recorded in `resource_profile.json`.

```sh
python "$review_docs/read_population_profile.py" \
  --ram-capacity-bytes <recorded-host-RAM-in-bytes> \
  "$review_docs/verification/diagnostic_profile_startup.jsonl" \
  "$review_docs/verification/diagnostic_profile.jsonl"
```

Replay of the diagnostic itself is a new campaign-budget expenditure. The
existing journals are sufficient to reproduce the recorded accounting without
another diagnostic run.

The full regression exposed a producer precision limit on a newly generated
V4.4 atlas. The targeted diagnostic below identifies the same row in the two
frozen atlas packages and computes the corrected rates in memory. It preserves
the archived unresolved results.

```sh
python "$review_docs/reproduce_atlas_requested_solve.py" "$PWD"
```
