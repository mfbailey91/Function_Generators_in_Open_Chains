# Reproduce the admitted software qualification

Use a clean checkout of the candidate source recorded in the review receipt. Use Python 3.11.15 with the real NumPy 2.4.6, SciPy 1.17.1, threadpoolctl 3.6.0, and pytest 9.1.1 distributions installed for that interpreter, plus the project's remaining dependencies. Workers start Python in isolated mode from the disposable checkout. The dependency versions must be available to that interpreter without user `PYTHONPATH` overlays.

```sh
export PYTHONDONTWRITEBYTECODE=1 MPLBACKEND=Agg
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
export VECLIB_MAXIMUM_THREADS=1 BLIS_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1
export PYTHONPATH="$(pwd -P)/src:$(pwd -P)/tests/planar_paths${PYTHONPATH:+:$PYTHONPATH}"
python -B -m pytest -q -s -p no:cacheprovider tests/planar_paths/test_p05a_admitted_worker.py
python -B scripts/profile_planar_p05a_execution.py
python -B docs/software/planning/codex/PLANAR_P05A/qualification_04/verification/review_bounds.py
```

The profiler needs access to macOS process-table observations. It runs only the two named disposable test nodes. Both clone committed inputs and materialize the original locks on a separate filesystem path. The tracked mission and its five reserved destinations stay untouched. Allow several minutes for fresh Git fixtures and measurements.

The normal entry point is `scripts/run_planar_p05a_diagnostic.py`. It accepts `generation`, `independent_replay` or `verify` with an exact admitted run ID, an external provisioned authority and a separate private key file. Retry, replay and verification take `--identity-receipt` pointing to the previous generation or interrupted-attempt output. Run each command from its admitted disposable checkout. The reader has its own one-use budget. The independent software tests additionally show how to interrupt the worker after the first durable publication and exercise the common guarded retry.
