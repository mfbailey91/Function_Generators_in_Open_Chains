# Phase C mixed-pair continuation result

The guarded continuation retained **1,155 of 1,920** diagnostic cells on the
preselected pair, including the 795 inherited cells and 360 newly resolved
cells. The archive watchdog censored the run during task consolidation with
the recorded reason `unavailable archive watchdog sampling`. The CLI exited
0 with a censored settlement. The pair archive remains unsealed and full
independent replay is outstanding.

| Observation | Verified result |
| --- | ---: |
| Durable planning cells | 462 |
| Durable flow cells | 693 |
| Complete physical tasks | 77, across both banks |
| Result records / attempt records read back | 1,155 / 1,156 |
| Payload members checked against their stored SHA-256 | 10,548 |
| Recovered prior interrupted attempt | Retained as a separate event |
| Newly measured cold lattice preparation | 466.7607 CPU seconds |
| Warm planning accesses in this invocation | 120 |
| Completed task consolidations observed in this invocation | 23 |
| Censored consolidation CPU lower bound | 3.031908 CPU seconds |
| Measured aggregate CPU seconds | 2,168.461847 |
| Charged CPU seconds | 2,169 of 16,000 |
| Retained bytes in the new archive | 335,446,975 |
| Remaining diagnostic cells / independently replayed cells | 765 / 0 |

The first outstanding cell is on `application_013`, with ID
`83d93743b2c531c9c69088f070b2c5b89759505172389c1066c6ec6d8aa26898`.
The SHA-256 of the exact ordered newline-terminated suffix is
`8e766796cff655b1264778c2cf47469f741c1acaa7db5ba7c30e5251bb21850a`. The last completed task's two ZIPs are
present. The watchdog journal records a lost sample, without an exception
type. Inherited scientific code, thresholds and the first archive are
unchanged. Generating source is `a378c3d16e22ea733233c48987e68e77fee4e70b`. All
160 on-disk diagnostic files matched their Git blobs in evidence commit
`af755db250d129c2538fd2e4fc32c686d8d66522`.
[Independent readback](verification/phase_c_mixed_resume/readback.json) ·
[Task and payload custody](verification/phase_c_mixed_resume/task_custody.json) ·
[Git custody](verification/phase_c_mixed_resume/git_custody.json)

Standalone launch preflight and independent verification charged a further
30 CPU seconds to the closeout reserve. The remaining campaign ledger has
21,445.314392 CPU seconds, including reserves of 6,200 for independent
campaign replay and 925 for closeout. **14,320.314392 CPU seconds** remain
outside the reserves. Retained artifact allowance is **3,616,839,995 bytes**.
The original 15,360 scientific fine cells remain outstanding at
`insufficient_profile`. The seal and full replay still require a verified
continuation of this diagnostic.
[Settled ledger](verification/phase_c_mixed_resume/ledger.json) ·
[Restart handoff](PHASE_C_HANDOFF.md)
