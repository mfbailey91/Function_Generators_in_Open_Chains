# V6 software qualification

The first candidate `8c82aec0` passed generation in a disposable registry.
The replay worker's exit charge was unavailable after a denied group
signal. A native exit probe found 30 of 60 children with a kernel exit
timestamp before a nonblocking wait could collect usage. That race is
consistent with the failure. The precise cause remains unconfirmed.
Three historical synthetic RSS controls also failed when applied to
the direct wait path. The corrected meter waits for exit usage after
a confirmed kernel exit. The historical unmeasured adapter retains its
polling behavior. The unchanged external controls then passed 56/56.

## Final gates

The registered source is `5a352b743e416395c49eaa26281c898f6519ed63`. The separate seven-file
admission is `2c1bb4ff26ac592c56771810f07757dc034bff7e`. Both checkouts used complete object
stores. The native qualified interpreter ran the 5/4/16 software
rehearsal. Its three phases, sealed numerical verification and offline
readback verified **30/30 disposable rows**. Replay correctly flagged
three delays totaling 6.626225 s. The largest was 2.236254 s. These
rows confer zero scientific credit.

| Candidate | Focused direct | Full regression direct | Reconciled total | Skips |
| --- | ---: | ---: | ---: | ---: |
| Source S | 426/427 | 3,339/3,341 | 3,341/3,341 | 0 |
| Admission A | 427/427 | 3,340/3,341 | 3,341/3,341 | 0 |

The two original timing-sensitive controls are preserved at their
original thresholds. Under concurrent regression, the busy-child
sequence-count assertion failed once and the separate historical v3
freeze test stopped before the intended freeze. The first separate
freeze check also observed an expired historical heartbeat during
concurrent testing. Both passed in isolation on the same source after
the suites drained. The native reporting control blocked status I/O for
over 2.535593 s. Read its exact counters in the [launch checks](../launch-checks.json).
Each suite retained its direct outcome, including failed cases. No
required test was skipped.

The untracked V4.7 resume launch fixture remains absent from these
checkouts. For the inherited test, the four versioned inputs from each
candidate and two archived records from
`af755db250d129c2538fd2e4fc32c686d8d66522` were checked against all
six prior hashes in a separate directory. The original independent
clone lacked the side commit, so the two files were read from the
original Git object store. No historical result tree was edited.
The two prior P05 censors continue to return the expected exit 1.

Seven regression partitions on each revision printed nanobind lifetime
warnings at interpreter shutdown involving OMPL objects. The
[raw gate logs](gate-logs.zip) retain those diagnostics, original test
outcomes, exit codes and isolated reruns. Gates used the QA Python
environment for pytest and the separately qualified Python environment
for the disposable rehearsal and launch. The recorded [environment](../procedures/env.sh.txt)
limits each numerical library to one thread.

[Exact test and check commands](commands.json) ·
[Disposable settlement](disposable.json) ·
[Historical parity](timing_parity.log) ·
[Regression ledger](../launch-checks.json)

The procedures are archived as text for provenance. They refer to
local temporary directories and describe a spent qualification.
The scientific entry point is single-use. Never run it to query status.
