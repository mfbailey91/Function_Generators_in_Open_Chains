# Reproduce the P05A.5 review

Use the [source candidate](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/commit/29f10ec8102c0ea2a813caebe0fba934b506b3dc) in a separate clean checkout of `codex/planar-load-paths`. The candidate and evidence commits are separate. Use Python 3.11.15, NumPy 2.4.6, SciPy 1.17.1, threadpoolctl 3.6.0, pytest 9.1.1, Node 24.24.0 and the project's OMPL dependencies. Use the physical path to the checkout for imports. Run metered rehearsals in a dedicated session with a single numerical thread.

Set `ZIP` to the absolute path of [the original review package](reproducer/P05A_5_CODEX_PACKAGE.zip) from the evidence commit. The archive digest is recorded in [PACKET_SHA256](reproducer/PACKET_SHA256).

```sh
export PYTHONDONTWRITEBYTECODE=1 MPLBACKEND=Agg
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
export VECLIB_MAXIMUM_THREADS=1 BLIS_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1
export PYTHONPATH="$(pwd -P)/tests/planar_paths:$(pwd -P)/src${PYTHONPATH:+:$PYTHONPATH}"
work=$(mktemp -d)
unzip -q "$ZIP" -d "$work"
PACK="$work/P05A_5_CODEX"
P=docs/software/planning/codex/PLANAR_P05A
(cd "$PACK" && shasum -a 256 -c SHA256SUMS)
(cd "$P/qualification_04" && shasum -a 256 -c verification/SHA256SUMS)
python -B "$PACK/check_p05a5.py" status
python -B "$PACK/check_p05a5.py" candidate
```

For the baseline, run `python -B "$PACK/check_p05a5.py" baseline` on a separate clean checkout at `6e459d35f7b8487be3e42544e1ce6c64c061abea`. The expected baseline is 15 named failing cases and eight passing cases. The candidate is 23 passing cases.

```sh
python -B -m pytest -q -p no:cacheprovider "$P"/qualification_04/reproducer/test_p05a3_*.py
python -B -m pytest -q -p no:cacheprovider "$P"/corrective_03/reproducer/test_p05a2_review.py "$P"/corrective_03/reproducer/test_p05a3_fixture_control.py
python -B -m pytest -q -s -p no:cacheprovider tests/planar_paths/test_p05a4_rehearsal.py
python -B -m pytest -q -p no:cacheprovider tests/planar_paths tests/v4/test_v4_production_guard.py
python -B -m pytest -q -p no:cacheprovider
```

The live suite recorded a timing-memory assertion from an older fixture that expected hop counts after a one-byte refusal. The test-only follow-up `a28051d4df4fd607239250306e1eaa79c3d2a003` leaves the source, scripts, configs and results identical and preserves the collected IDs. Use that revision to repeat the corrected fixture.

```sh
python -B -m pytest -q -p no:cacheprovider tests/planar_paths/test_p05a3_timing_proof.py tests/planar_paths/test_p05a5_meter_boundaries.py
```

The [P05A.4 verification guide](../qualification_04/VERIFICATION.md) gives the P01–P05 readbacks and separate commands for the six-file inherited V4.7 replay. The P05 historical timing and spatial checks are expected to exit 1, with a typed censor, 33 verified locks, a missing witness and zero verified rows. The five new launch inspections return `held` as structured output and exit 0 after successful inspection.

```sh
for stage in probe_timing probe_spatial calibration deterministic review; do
    python -B scripts/check_planar_p05a_launch.py "p05a_${stage}_v1"
done
python -B "$P/qualification_04/verification/review_bounds.py"
python -B scripts/check_planar_p05_review.py
```

Run host identity checks with access to the Mac's system counters. Use the reserved, absent target or an empty directory on the same volume for storage identity. Any symlinked subdirectory in an existing inspected tree makes storage identity unavailable. The read-only checks resolve exact registered paths and retain all five holds. See the [review](REVIEW.md) for outcomes, remaining implementation and the next qualifying experiment.
