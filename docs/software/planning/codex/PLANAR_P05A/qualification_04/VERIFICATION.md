# P05A.4 verification record

## Revisions and environment

The source under review is [f5f99a72](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/commit/f5f99a729541bf2e5c8e29fa522dd87e0c9ab20f). The [test-only follow-up](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/commit/dc34fd58e9163e27bdf958c7499c7e9057d0fe6e) gives every metered scenario its own parent process. Both revisions have the identical package tree `ae534f67332cd0d403c7418ecb9bfef18ce7504c`. Tests use isolated repositories and external accounting files. The original planar checkout was read-only to the executing session. A writable clone of the same branch was used and the exact Git objects were verified against the remote commits.

Use Python 3.11.15, NumPy 2.4.6, SciPy 1.17.1, pytest 9.1.1 and threadpoolctl 3.6.0 with the project's numerical and OMPL dependencies. Node 24.24.0 ran the offline inspector tests. The [environment report](verification/environment.log) includes one-thread OpenBLAS pools for NumPy and SciPy, the build configuration and the initial logical source path. For reproduction set the physical path explicitly. The tests do not adopt a scientific clock or use the proposed settings.

```sh
export PYTHONDONTWRITEBYTECODE=1 MPLBACKEND=Agg
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
export VECLIB_MAXIMUM_THREADS=1 BLIS_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1
export PYTHONPATH="$(pwd -P)/src${PYTHONPATH:+:$PYTHONPATH}"
node --version
git status --short --branch
git rev-parse HEAD
```

## Baseline and independent cases

Use a separate clean checkout of the base revision `cbe52ac457f2eacaf17de95f95beb867e2326a6e`. Extract the [reproducer](reproducer) outside Git, set `PACKET` to that absolute directory and verify the supplied hashes. The checker requires the base revision and expected failures. Do not move the active branch back to reproduce it.

```sh
PREV=docs/software/planning/codex/PLANAR_P05A/corrective_03/reproducer
(cd "$PACKET" && shasum -a 256 -c SHA256SUMS)
(cd "$PREV" && shasum -a 256 -c SHA256SUMS)
export PYTHONPATH="$(pwd -P)/tests/planar_paths:$PYTHONPATH"
python -B -m pytest -q -p no:cacheprovider --tb=short "$PREV/test_p05a2_review.py" "$PREV/test_p05a3_fixture_control.py"
python -B "$PACKET/check_p05a4_baseline.py"
python -B "$PACKET/p05a4_scale.py" | diff -u "$PACKET/P05A_4_SCALE.json" -
```

The original checker returned zero after matching the expected pytest exit of one. See [eight failures](verification/pre.log) and [the earlier suite](verification/prior.log). At the candidate revision, set the source and test paths to that checkout, repeat the earlier suite and run the six external modules directly.

```sh
python -B -m pytest -q -p no:cacheprovider --tb=short "$PACKET"/test_p05a3_*.py
python -B -m pytest -q -s -p no:cacheprovider --tb=short tests/planar_paths/test_p05a4_timing*.py
```

The raw results are [21 current cases](verification/external4.log) and [21 preceding cases](verification/external_candidate.log). The prior 16 P05A.1 cases were checked via their maintained equivalents. The [recovery matrix](REHEARSAL.md) gives the clean-run, retry, exhaustion and unknown-spending commands.

## Full suite and readbacks

[Commands and exit codes](verification/commands.json) retain exact source revisions, temporary paths, wall times and log digests. The [partition list](verification/partition.json) covers every collected file once. Each XML testcase was matched by module, class and parameterized name to the corresponding collected ID. Duplicate, missing or extra IDs fail reconciliation. The [per-group results](verification/partitions.json) include digests of sorted IDs joined with newlines and a final newline. The 502 focused IDs came from separate collection of the two paths below. Each ran as part of the full suite. The two counts overlap.

```sh
python -B -m pytest -q -p no:cacheprovider --collect-only tests/planar_paths tests/v4/test_v4_production_guard.py
python -B -m pytest -q -p no:cacheprovider --collect-only
```

To execute an individual partition in a clean checkout, set `PARTITION` to a number from 1 through 13 and `GROUPS_JSON` to the absolute path of the partition list in the evidence packet. Use a separate fresh temporary root per worker. The first run used parallel file groups. A serial pass over the groups uses the same files.

```sh
python -B - "$GROUPS_JSON" "$PARTITION" <<'PY'
import json, subprocess, sys, tempfile
from pathlib import Path
groups = json.loads(Path(sys.argv[1]).read_text())
index = int(sys.argv[2]) - 1
assert 0 <= index < len(groups)
with tempfile.TemporaryDirectory() as root:
    subprocess.run([sys.executable, "-B", "-m", "pytest", "-q",
                    "-p", "no:cacheprovider", "--tb=short",
                    "--basetemp=" + root + "/pytest", *groups[index]], check=True)
PY
```

### Initial exceptions and follow-ups

- **Meter isolation.** Group 09 reproduced two censored attempts on a shared interpreter with a 2,099,970,048-byte lifetime high-water mark. The unchanged watchdog threshold is 1,879,048,192 bytes. The parent already exceeded that value. [Original diagnostic](verification/pooled_repro.log) and [fresh direct meter run](verification/meter_direct.log) preserve both outcomes. The first fresh run passed all 11 tests but the system timing utility returned 1 when kernel clock access was denied. Running pytest directly then exited 0. The follow-up gives each scenario an independent interpreter and verifies that precisely the requested case passed. Child failure, skips and empty selections fail the parent. No RSS value or cap was overridden.
- **Offline inspectors.** Five cases were initially skipped because Node was absent from PATH. All [five exact IDs](verification/node_clean.xml) passed with the installed Node binary.
- **V4.7 archive.** [One live failure](verification/all-12.log) remains. The required predecessor launch file is absent. The identical test passed separately on the [six verified inputs](verification/inherited_custody_inputs.sha256). To reproduce, create a temporary directory outside the repository. Export the first four listed files from `f5f99a729541bf2e5c8e29fa522dd87e0c9ab20f` and the two result JSON files from `af755db250d129c2538fd2e4fc32c686d8d66522` using `git show REV:PATH`. Preserve the relative paths. Check every digest before running the single [recorded test](verification/inherited_custody.xml) there with the candidate source on PYTHONPATH. Leave the live archive untouched.
- **Typing.** A logical `/tmp` PYTHONPATH alongside a physical `/private/tmp` checkout produced 222 diagnostics in 32 imported files. An exported baseline reproduced the same diagnostics. A paired check with the physical source path passed under strict mypy, including [a cold run](verification/mypy_strict.log) on all 17 source files without import suppression. The original failed invocation remains in the receipts.
- **Warnings.** A historical Matplotlib layout warning and [OMPL nanobind shutdown warnings](verification/warnings.json) were recorded. The latter concern native object lifetimes and remain outside the diagnostic's one-worker memory evidence.

The [readbacks](verification/readbacks.json) include every read-only audit named in the plan. Historical censor exits of one are expected only for the two old probe commands. The [conditional worksheet](verification/review_bounds.py) reproduces arithmetic and checks the deployment inputs without creating production directories. Run it from a clean source checkout using the script's absolute path from the packet. No worksheet or test result can authorize a scientific launch.

## Dedicated supervisor follow-up

The follow-up was limited to five test files. The new collection matched all 2,890 IDs in order, including the parameterized cases. Production code, configuration and evidence inputs remained identical. The two affected groups were rerun in their original order with Node on PATH. Group 09 passed all 254 cases, including the two previously censored cases. Group 10 passed all 246. The [dedicated rehearsal](verification/dedicated_supervisors/rehearsal.log) also passed all four scenarios and reproduced the original science digest. The [follow-up receipts](verification/dedicated_supervisors/verification.json) include the command lines, elapsed times, XML digests and rerun counts. The other eleven groups retain the original source results. No second execution of those unchanged groups is claimed.
