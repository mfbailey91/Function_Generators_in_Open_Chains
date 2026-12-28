# Reproduce the timing hold

Check out `9fc14b4dc1ab2abab15e204f3c94c09fb90a3a37` on the planar branch with the frozen results materialized. Use an external scratch directory and retain log exits. The final worker checks used Python 3.11.15, NumPy 2.4.6, OpenBLAS-linked SciPy 1.17.1, threadpoolctl 3.6.0 and pytest 9.1.1. The project-wide suite used the established project environment with real Ruff, mypy and OMPL bindings. The bundle checksums and supplied commands are in the original timing package. The limits below apply to isolated probes or checks only.

```sh
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
export VECLIB_MAXIMUM_THREADS=1 BLIS_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1
export PYTHONDONTWRITEBYTECODE=1 MPLBACKEND=Agg
export PYTHONPATH="$(pwd -P):$(pwd -P)/tests/planar_paths:$(pwd -P)/src"
"$PY" -B "$KIT/check_review.py" candidate
"$PY" -B "$KIT/review/prior/verify.py" candidate
"$PY" -B -m pytest -q -s -p no:cacheprovider tests/planar_paths/test_p05a_admitted_worker.py
"$PY" -B -m pytest -q -p no:cacheprovider tests/planar_paths/test_p05a4_memory.py tests/planar_paths/test_p05a_memory.py
"$PY" -B scripts/check_planar_p05a_clock.py
"$PY" -B scripts/check_planar_p05a_science.py
"$PY" -B scripts/check_planar_p05a_timing_parity.py
"$PY" -B scripts/check_planar_p05a_candidate.py
"$PY" -B scripts/check_planar_p05a_timing_evidence.py
"$PY" -I -B -c 'import pathlib,runpy,sys; r=pathlib.Path.cwd(); sys.path.insert(0,str(r/"src")); sys.argv=["scripts/check_planar_p05a_launch.py","p05a_probe_timing_v1"]; runpy.run_path(sys.argv[0],run_name="__main__")'
```

Read the readiness JSON. The checker deliberately exits zero when it reports `held`. The verified-required option on the offline evidence checker returns failure for a reserved result.

The [geometry observer](tools/observe_graph.py) uses `ExpectedGraphCache` and checks authenticated predecessor dimensions without calling search or writing an archive. Its [supervisor](tools/geometry_watch.py) bounds wall and CPU for the isolated exercise and stops early if sampled RSS exceeds its reduced threshold. The [duration and wire observer](tools/observe_bounded_kernels.py) uses synthetic nearby endpoints, isolated kernels and a temporary file. The [runtime observer](tools/observe_runtime.py) checks the exact interpreter and archive volume, and the [watchdog exercise](tools/observe_watchdog.py) records short child lifetimes and forced reap. A restricted environment may need access to native host counters to rerun these exercises.

Copy the probe tools into external scratch first. Set `P05A_TIMING_PYTHON` to the isolated interpreter and run `python3 /scratch/geometry_watch.py repeat "$PWD" 300`. The final observation used a 180-second CPU cap, a 300-second wall cap and a 512 MiB sampled RSS stop.

To generate an admission proposal after resolving the missing bounds, use `diagnostic_workload_digest` over the proposed config, ordered four-shard map and both work contracts. The function excludes the future `memory_preflight`, the `timing_work` wrapper and each derived execution key from their own hash. Bind the runtime identity to that workload and exact S. Freeze `generation.json` and `independent_replay.json` under `qualification_04/reviewed/p05a_probe_timing_v1/`. Each uses exactly `phase`, `design_sha256`, `residual_upper_bytes`, `poll_growth_bytes` and `cleanup_growth_bytes`. Keep their derivations in hash-linked supporting evidence, pin their hashes in the mission and regenerate with `derive_memory_proof`. Independently check with `verify_diagnostic_memory`. The clock is a separate committed record at `admissions/p05a_probe_timing_v1_clock.json`. The [worksheet](admission-proposal.json) identifies the exact future inputs and the distinction between a calculation fingerprint and approved execution.

Use file-backed external supervisor credentials and recover the original identity with `scripts/run_planar_p05a_diagnostic.py recover p05a_probe_timing_v1 --receipt-for identity` plus the two private-file options. The same operation can retrieve `generation`, `independent_replay` and `verify` without another numerical debit. The source contains positive disposable coverage for a link interrupted during sealing, a premature verification, a verification attempt on a descendant commit, two concurrent readers and lost CLI output. The tests assert that all five scientific IDs remain reserved in the fixture.
