# Study B software qualification

All counts refer to the committed candidate in the respective checks.json.
The focused tests overlap the full suite. The launch script reports
partition exits separately. We checked the XML against every collected
node ID. None were skipped.

| Revision | Focused direct | Full direct | Disposition |
| --- | ---: | ---: | --- |
| [38f47049](S1/checks.json) | 427/428 | 3,470/3,473 | Rejected |
| [20b24a3c](S2/checks.json) | 428/429 | 3,469/3,474 | Rejected |
| [6a9f650c](S3/checks.json) | 429/429 | 3,473/3,474 | 3,474 reconciled |
| [7b6483e7](A_B/checks.json) | 429/429 | 3,473/3,474 | 3,474 reconciled |

- All four direct runs lacked the original V4.7 retry's launch and
  settlement files. Every separate archival run checked six file hashes
  and passed the exact test using the two records from `af755db2`. The
  original trees were never altered. See [the script](../../archival.sh.txt).
- S1 also had two new mypy errors at the unchanged calibration caller, a
  P00 branch-only project check and one historical registry test which
  stopped at branch rejection. The optional keyword now has an explicit
  type and the read-only reviewer checks the pinned continuation. The
  full tree returned to 379 pre-existing errors in 67 files. No baseline
  change. Strict checking of the changed source passed.
- S2 still had the registry test and three metered rehearsal failures
  (worker killed during concurrent regression). All three passed in
  isolation with the original limits. Cause of the signals was not
  independently established. S3 uses the actual v1 branch in an isolated
  repository to exercise the original destination guard. It also tests
  that the finite branch cannot launch v1.
- All six isolated process controls passed on both S2 and S3. Both
  sampling controls passed on the admission. The two historical fine
  probes still returned exit 1 and a censored result as required.
  Each logs.zip contains commands, stdout, stderr, XML, individual exits,
  per-partition timings, the environment and collection inventory.
- [B rehearsal](S3-disposable/disposable-B.json) used a 5/4 lattice
  and 16 then 8 ticks. Both writers checked 24 proofs each. The sealed
  reader checked all 48. [R rehearsal](S3-disposable/disposable-R.json)
  used a single 5/4 task, 18 primary rows and six bundles with no timing
  proofs. Both settled and passed separate readback. Four intentional
  duplicate phase claims each returned exit 1 in the specified phase.
  No rehearsal earned any scientific credit.

## Reproduction

Use [the runbook](../../RUNBOOK.md) on the specified revision with the
dependencies listed in each ZIP. The QA and runtime interpreters are
separate. Both use Python 3.11.15, NumPy 2.4.6 and SciPy 1.17.1.
Each candidate used `caffeinate -i bash "$D/gates.sh.txt" "$W/<tag>"`
in a clean checkout. For the isolated checks, W is the test output
parent and the command was `bash "$D/verification/procedures/isolated.sh.txt" <tag>`
with `tests/planar_paths/test_p05a4_rehearsal.py` appended for S2 and
S3. Copy the two archived Python audit scripts to a temporary folder as
audit.py and receipts.py. Run `python audit.py "$W/<tag>"` on unpacked
logs to inspect every failure. The numerical driver uses a sibling
sleep assertion as in [the operator procedure](../procedures/launch-once.py.txt).
The files in study_b identify the sole launch. Never use launch to
inspect status. Private keys and host custody are excluded.

## Study R qualification

The R source [14cf9bb3](S_R/checks.json) and admission
[7bb623ea](A_R/checks.json) each had 429/429 focused and 3,473/3,474
direct full passes. The same inherited custody case passed with all six
pinned inputs for both candidates. No skips. Both isolated monitor
controls passed on each candidate. Project and timing checks passed
with both prior censors preserved. The only admission delta is
`admissions/p05r_primary_01.json`. See the R logs.zip files for each
partition command and receipt. The [fresh reduced rehearsal](S_R-disposable/disposable-R.json)
verified 18 primary records with zero timing work. The four forced
stops again returned exit 1, zero credit. The exact B manifest in the
durable R clone matches the authenticated B settlement.
