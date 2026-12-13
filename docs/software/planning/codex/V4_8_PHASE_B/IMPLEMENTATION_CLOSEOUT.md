# V4.8 implementation findings closeout

Verified source `435d85b3ac4fc515658fe392cbecd56d08563384` on
`codex/v4.8-phase-b-diagnostic`. The review compared the current
implementation against the three open findings in the supplied screenshot
and the retained Phase A adversarial controls.

| Finding | Verified implementation |
| --- | --- |
| F1 directional velocity | The full-rank near-singular ray check independently certifies the peak normalized actuator demand. The new repair also independently certifies raw directional support and in-range rank-one ray speed, including tiny projections and coordinated model changes. Fresh records compute the projections from scaled box generators with exact arithmetic and conservative rounding. Legacy transport differences can yield an unresolved verdict only. |
| F4 execution identity | Prospective profiles bind the four imported NumPy and SciPy compiled dispatchers as well as the linked BLAS providers, active thread limits, capacity, source, workload, worker count and cache regime. The live OpenBLAS probe distinguished one and two threads on the same binaries. A stale schema, a missing dispatcher hash, or a mismatched build blocks a prospective profile. The earlier runtime schema remains available to read the frozen Phase B archive within its original identity. |
| Isotropic speed | The independent V4.4 radius certificate checks disk containment and maximality via both inverse-row norms of the stored full-rank map. Inherited rank loss requires exactly zero ambient radius. Seven adversarial geometry families exercised the recorded-radius code path and a separate exact oracle checked 300 producer cases, including unequal actuator limits. |

F2, F3 and F5 retain their earlier dispositions. Byte-identical downstream
readback confirmed all eight retained means. The existing Phase B receipt
also reproduced byte-for-byte. The V4.4, V4.7, V4.8 and completion-package
gates passed. The closeout passed 163 focused tests and the complete
2,374-test repository regression with zero skips.
[Verification receipts](verification/implementation_closeout/)

## Frozen evidence and precision

Fresh in-memory verification passed on all 60 locked smoke snapshots.
Read-only verification of the 60 committed records returned 47 certified
and 13 unresolved. Four unresolved records first failed the isotropic
radius precision check. Eight first failed radial support precision, and
one exceeded the certifiable tolerance for its recorded inherited SVD
model. The isolated historical radius check certified 56 and left four
unresolved. Both previously identified archived requested-solve rows still
exceed the inverse precision bound. Their isolated radii certify. The
record-level verdicts and source hashes are in the readback receipt.
[Retained record dispositions](verification/implementation_closeout/retained_velocity_readback.json) ·
[Fresh in-memory smoke](verification/implementation_closeout/fresh_velocity_smoke.json)

The frozen artifacts, configuration and scientific acceptance thresholds
retain their existing provenance. The bounded checks support this V4.4
implementation disposition. Population calibration remains incomplete and
its resource decision stays `insufficient_profile`. Human review is pending.
[Population continuation decision](CONTINUATION_DECISION.md)

## Reproduce

Use the verified NumPy and SciPy setup in [REPRODUCE.md](REPRODUCE.md) and the
source revision above. These commands exercise the directional and
isotropic mutations, execution-identity checks, and frozen Phase B readback
from the checkout root.

```sh
python -m pytest -q -p no:cacheprovider \
  tests/v4/test_v4_4_artifact_f44_01.py tests/v4/test_v4_4_velocity.py \
  tests/v4/test_v4_4_smoke.py tests/v4/test_v4_7_population_resource_projection.py \
  tests/v4/test_v4_7_phase_b_launch.py
python docs/software/planning/codex/V4_8_CERTIFICATION_FOLLOWUP/verification/probes/independent_phase_a_probes.py
python docs/software/planning/codex/V4_8_CERTIFICATION_FOLLOWUP/audit_phase_a_sample.py "$PWD"
python docs/software/planning/codex/V4_8_PHASE_B/verify_diagnostic.py \
  results/v4_review/v4_7_fine_resource_qualification
python -m pytest
```
