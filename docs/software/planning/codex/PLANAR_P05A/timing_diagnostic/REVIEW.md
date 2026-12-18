# P05A timing diagnostic at 65/32/512

**Held before launch · 0/30 unique timing rows.** The exact isolated runtime reported 36 verified predecessor locks and a reserved timing registry entry. The registered destination is absent. Scientific evidence and an admission commit do not exist. Across the wider study the counts are 0/60 diagnostic rows, 0/2,880 calibration attempts and 0/39,168 deterministic attempts. Human review is pending. [Readiness receipt](verification/launch-exact-host.json) · [Draft PR #35](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/pull/35)

| Arm | Domain | Travel, load, loss | With waits, no waits | Verified proofs |
| --- | --- | ---: | ---: | ---: |
| Four-bar | Historical B | 0/3 | 0/2 | 0/2 |
| Four-bar | Full paired | 0/3 | 0/2 | 0/2 |
| Span-matched gearbox | Historical B | 0/3 | 0/2 | 0/2 |
| Span-matched gearbox | Full paired | 0/3 | 0/2 | 0/2 |
| Identity on shared Q | Historical B | 0/3 | 0/2 | 0/2 |
| Identity on shared Q | Full paired | 0/3 | 0/2 | 0/2 |

All 30 objectives and both timing policies remain unobserved. There are no scientific objective values, proof traces, charged attempts or a sealed readback for this configuration. The reduced qualification evidence below covers the same workflow at 5/4/16.

## Source and software checks

The unchanged incoming suite reproduced 12 failures and five passes on `6469d3ec28d4fad195db6654d53bebc77f0dabb8`. The five repairs landed in `4388e56b`. Final executable source S is `c49b79e635e8b60c7e950cd48e2905b356a31dc9`. Strict typing and independent review at the intermediate commit identified two profiler type errors, an overfunded reservation relative to its per-attempt ceiling, and a path that could spend the sole reader on a later commit. Revision `7e506fc0` corrects those issues and measures paid reader CPU and wall time from entry. That intermediate typing change returned a copy of the authenticated profiler receipt and failed both positive identity controls. S restores the original validated object. Offline receipt inspection can still authenticate from a later review commit. [Verification receipts](verification/gates.json)

| Review issue | Implemented contract |
| --- | --- |
| Paid replay interrupted before sealing | Authenticates both completed phase receipts and the four original shard publishers. Resumes the missing seal using the saved identity without launching a new worker or replacing a shard. |
| Premature or duplicate readback | Reserves the one-use reader only after authenticating a completed finalization under lock. Requires the exact admission revision before debit. Recovers authenticated receipts through the CLI when stdout is lost. |
| Impossible allowances | The common admission rejects underfunded phase requests, attempt counts below the two mandatory phases, storage and RSS mismatches and a missing or inconsistent reader cap. A shared retry requires a third reservation and phase capacity for a retry of either phase. |
| Impossible producer work | Each pass needs its own move and eligible wait relaxations to support reachable labels. Actual producer layout and cold evaluations limit the cache claim. |
| Contradictory profiles | Checks reader manifest, science and revision, original publishers, distinct observed process IDs, and finite, nonnegative accounting before accepting a disposable receipt. |

The read-only timing checker distinguishes reserved, admitted, incomplete, sealed and verified states. A verified state requires four authenticated shards, matching numerical digests, the original 30 unique keys, 12 distinct proofs per phase, and the original reader's completed receipt. The report counts replayed rows once.

## Deployment observations

| Observation | Result | Qualification boundary |
| --- | --- | --- |
| Isolated host and archive | Apple M4 Max, 14 active CPUs, 38,654,705,664 bytes of RAM, indexed APFS I/O and allocation statistics | The tested interpreter identified and hashed both NumPy and SciPy BLAS/LAPACK providers with one thread per observed pool. |
| Exact geometry | 22,203 nodes, 159,456 directed edges, 16,656 historical B directed edges | The graph digest `30ff646d0c932f4652d18704bcc7a1e9b3f5b473ccc46de60096c7ca724f7d4c` comes from the actual arrays. The predecessor manifest authenticates only the dimensions. |
| Fine geometry resource | 162.832459 aggregate CPU seconds, 194.113 wall seconds, 214,335,488 bytes observed process-group peak on S | A 90-second CPU attempt and a 210-second wall attempt were both censored and are retained. Each successful reconstruction returned the same graph digest. |
| Short-lived descendant | 1.184 ms lifetime, 6,701,056 bytes of kernel RSS, missed by the polling observer | Polling samples leave additional allocation growth between observations unbounded. |
| Forced teardown | 54,558,720 observed bytes versus the reduced 50,331,648-byte trip point | The observer killed and reaped the test group. This demonstrates a response, with observed overshoot. |
| Darwin hard address cap | 48 MiB request refused before allocation | A host counter and error-free identity check leave whole-tree RSS unqualified. |
| Earlier 65/32/128 predecessor | Censored after 183.325791 aggregate CPU seconds, reported 1,949,876,224-byte aggregate RSS bound | Its partial fixed/timed-loss stage spent at least 47.845626 CPU seconds. It remains a censored historical observation. |
| Bounded local kernels and wire | Mounted-arm coefficient and duration calls and a roughly 2.26 MB canonical wire round trip | No graph search, no fine timing outcomes, no justified complete-run throughput or wire bound. |

[Geometry and observation receipts](verification/) · [Conditional work counts](work_counts.md) · [Timing-only admission worksheet](admission-proposal.json)

The first deployment interpreter produced different SciPy dispatch under regular and isolated startup. A locally available OpenBLAS wheel resolved the isolated identity check. The launch procedure requires the tested interpreter with `-I -B` for the supervisor and both kinds of worker. A non-isolated parent's reported identity alone can differ from its worker's. The review receipts omit the host name and volume UUID.

The fixed process-tree ceiling is 2,147,483,648 bytes. Polling and teardown reserve 268,435,456 bytes, leaving an early ceiling of 1,879,048,192 bytes. At the proposed layout the largest known simultaneous components total 534,046,300 bytes, leaving 1,345,001,892 bytes for all eight residual terms together. The sample peaks and available headroom establish no upper bound on those residuals. [Memory worksheet and missing terms](admission-proposal.json) · [Watchdog and runtime notes](deployment-observations.md)

## Admission gate and continuation

The first live gate is the reserved registry entry. Its upstream blocker is a defensible whole-process bound covering the supervisor, all transient descendants, both phase inventories and both reader inputs. The measured missed child proves that this host's process poll cannot establish the maximum on its own. Provide a deployment with an accepted process-tree memory limit for the specified accounting quantity, or independently bound the entire resident allocation/lifetime overlap and maximum additional bytes during polling and shutdown separately. The combined residual bound must fit the available bytes in both phases. Each reviewed record must bind the selected block/cache layout, frozen inputs, graph, clean executable source and attested archive volume.

A numerical run also requires defensible enclosing CPU and wall limits from startup through reaping, including the supervisor and seal outside the currently sampled phase attempt. Existing phase attempt metering and the geometry/kernel observations do not provide that enclosing enforcement. Before admission demonstrate that both encoded phase inputs and events fit the 33,554,432-byte reader frame, that control/header/input/output staging fits the proposed combined cap, and that retained authority history including any retry fits its separate 33,554,432-byte store cap. The worksheet leaves CPU, wall and storage allowances null because overall completion costs remain unqualified. The reduced fixture's caps apply to 5/4/16 only.

After qualification, the owner must adopt the 512-tick clock for this timing run and register finite generation, independent replay, optional shared retry and separate one-use reader spending. Prepare the clock record and the reviewed generation/replay bounds before binding the proof and four exact shards in the new admission commit A. Require a clean A and a fresh readiness result with `decision=ready`, then run generation, replay and the paid reader on A. Publish the sealed result subsequently as scientific evidence E. [Reproduction and admission order](REPRODUCE.md)
