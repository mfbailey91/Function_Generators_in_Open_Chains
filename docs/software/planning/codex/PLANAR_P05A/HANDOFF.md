# P05A review and continuation

The software candidate implements a separate 128, 256 and 512 tick
design at the frozen physical deadline. No P05A scientific run was
adopted or funded. The v1 study remains `incomplete_execution`.
Owner review is pending in [draft PR #35](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/pull/35).

| Ticket | Disposition |
| --- | --- |
| A0 | The successor has an explicit version, committed protocol, input and path identities, and five reserved roots. All 36 predecessor locks pass. The v1 replay verifies its original 33. |
| A1 | Directed BFS reproduced the 12 old hop counts. At 65 grid, two identity tasks have exact 64-tick schedules for both policies. Doubling ticks preserves physical duration and loss. The proposed clock removes the known structural mismatch. Exact higher-resolution feasibility and convergence remain unmeasured. |
| A2 | All 72 P03 sampled load limits round-trip through the threshold solver. The safe request corrects 38 upwards-rounded reciprocals. A continuous interior control certifies a failure beyond unit demand despite passing endpoints. All 313,344 finite arc fractions were checked against an accumulation-error bound. |
| A3 | The scheduler selects both families and exact task subsets before setup. The full test fixture verifies 2,880 rows and 40 comparison groups. Sealed calibration readback requires distinct completed generation and replay attempts and recomputes the receipt. The production resource and execution bindings remain closed. |
| A4 | Streamed timing preserves scientific fields in all 12 P04 blocks and the typed unresolved outcomes. The exact reference and oracle checks pass. The proposed fine solver memory estimate is conditional on the archived dimensions. Whole-process resource qualification remains open. |
| A5 | The writer and independent sealed readback passed real crash injection of shard and finalization paths in isolation. Censored packages remain terminal, and unknown spending blocks append. Production still needs a source-owned supervisor and durable meter-journal adapter. |
| A6 | Independent readback separates gearbox tie choices from disjoint elbow optima, verifies 408 accepted integration residuals, and retains 60 prior-attempt residuals. Matched-affine controls detect a one-axis perturbation. The isolated viewer uses true vertices, exact endpoints and separate timed traces. |
| A7 | Software and custody checks reported separately from diagnostic and campaign gates. No new fine rows were verified. |

The 216 v1 smoke attempts, 72 pairs and 69 common finite optima stay
in their original archive. The 432 fixed-feed and 144 timed P04 records
also retain three and six unresolved optima, respectively. In the
historical B direct checks, 30 of 31 certified controls cost less
than the graph routes. Median reduction across the 31 was 8.50%.
Five direct controls retain unresolved certificates. These comparisons
describe the represented model and graph.

## Resource decision

Actual coarse streamed replay took **145.972 CPU seconds** and peaked
at **591,691,776 bytes** of RSS. The conditional fine solver estimates
are **326.452 MiB** at 129/32/256 and **137.819 MiB** at 65/32/512.
Including nominal loss coefficients and a model evaluation block gives
**456.328 MiB** and **171.869 MiB**. Those estimates cover a subset of
the live process. See the assumptions and remaining memory components
in [the resource model](RESOURCES.md).

The predeclared one-worker, one-thread diagnostics require positive
clock adoption, separate CPU and storage allowances for generation,
independent replay and retry, and a checked process-tree bound under
the 2 GiB ceiling with the early watchdog margin. An admitted adapter
must bind its supervisor journal to the recovery ledger. The proposed
configuration leaves those allowances empty. The original probes'
budgets and censors remain with v1.

| Scientific scope | Verified | Remaining gate |
| --- | ---: | --- |
| New spatial and timing probes | 0 of 30 rows each | Positive admission, measured run, and independent replay |
| Calibration resources | 0 of 150 keys | Verified generation, replay, and bounded retry coverage |
| Calibration science | 0 of 2,880 attempts | Separate admitted budget, full execution, and all refinement groups |
| Deterministic resources | 0 of 102 keys | Qualification at the passed primary setting and a separate budget |
| Deterministic science | 0 of 39,168 attempts | Complete numerical acceptance and production admission |

The next permitted work is a source-owned metering adapter and a
checked whole-process memory estimate for the proposed diagnostics.
The owner can then decide on explicit design adoption and bounded
allowances. The deterministic and V4.7 C4 gates stay closed.

## Reproduce

Run from the attached planar worktree using the Python 3.11.15
environment with NumPy 2.4.6, SciPy 1.17.1 using the pinned OpenBLAS
wheel, and threadpoolctl 3.6.0. The local interpreter is
`venv/v48-py311/bin/python` in the original checkout. The linked worktree
uses the same interpreter and the separately installed pinned SciPy
wheel. Set the numerical libraries to one thread.

```sh
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1
export MKL_NUM_THREADS=1 BLIS_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1
export MPLBACKEND=Agg PYTHONPATH="$PWD/src${PYTHONPATH:+:$PYTHONPATH}"
python scripts/check_planar_p05a_candidate.py
python scripts/check_planar_p05a_clock.py
python scripts/check_planar_p05a_science.py
python scripts/check_planar_p05a_timing_parity.py
python -m pytest -q -p no:cacheprovider tests/planar_paths tests/v4/test_v4_production_guard.py
python scripts/check_planar_paths_protocol.py
python scripts/check_planar_p01.py
python scripts/check_planar_p02.py
python scripts/check_planar_p03.py
python scripts/check_planar_p04.py
python scripts/check_planar_p05_review.py
python scripts/check_planar_p05_probe.py p05_probe_spatial_fine_v1
python scripts/check_planar_p05_probe.py p05_probe_timing_fine_v1
```

The two original probe commands must each exit 1 with their typed
censor JSON and zero verified rows. The reproduction receipt records
the exact manifest hashes, error-free stdout and exit statuses. The
scientific readout can be rendered with `check_planar_p05a_science.py --html`
in a disposable path outside the checkout. The corrected derived
publication remains reserved.

[Historical readback](verification/historical_readback.json) ·
[Clock checks](verification/clock_readback.json) ·
[Streamed P04 parity](verification/p04_streaming_parity.json) ·
[Independent controls](verification/science_readback.json) ·
[Candidate readback](verification/candidate_readback.json)

[Final software checks](verification/software_gate.json)
