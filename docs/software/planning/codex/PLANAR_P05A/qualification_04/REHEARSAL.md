# Reduced diagnostic and recovery matrix

[Source f5f99a72](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/commit/f5f99a729541bf2e5c8e29fa522dd87e0c9ab20f) · [Machine-readable receipts](verification/rehearsal.json) · [Raw output](verification/rehearsal.log)

## What ran

The isolated registry substitutes an unfunded 5/4/16 test identity. The selected application is `span_j1_175_j2_175 / application / application_000`, with 123 indexed nodes and 792 directed edges. Each solver process uses fresh graph and timing caches and one numerical thread. The verifier reconstructs the graph, checks all 18 primary keys and all 12 timing keys and recomputes the direct and matched controls. An independent arrival-order proof checks the timing result. Work receipts bind phases and the contract. A fresh verifier must reproduce the stable proof counters for each key.

The same 30 keys occur in generation and independent replay. Both runs and all four phase shards matched byte for byte between clean execution and recovery. The phase-neutral digest is `e4714cc597f974f5c420ed40654c46686d2cdc768cc1aab5cfa6623fb01bfe03`. The two manifests legitimately differ because the attempt histories differ.

| Fault or control | Observation | Disposition |
| --- | --- | --- |
| Clean | First attempt publishes both generation shards, second both replay shards | Clone verified, 30 pairs |
| SIGKILL after first durable publication | First attempt dies after publishing the primary shard. Its 10.711921 CPU seconds stay charged | Original publisher retained |
| Same-phase retry | Second attempt regenerates and revalidates the retained bytes, publishes only the timed shard | Replay proceeds as attempt three |
| Clone with different inodes | New checkout reads external terminal history, rechecks manifest, hashes, original publishers and charges | Read-only verification succeeds |
| Proof cell limit at zero | First timed proof stops on the four-bar historical B wait policy. Twelve rows still require verification | No shard published, failed attempt charged, zero qualified rows |
| Missing settlement | A reopened meter cannot establish spending | Settlement and restart refused |
| Changed staged bytes, size, inode or alias | Original caller bytes and the opened file must agree before external publication | Untrusted content cannot become a paid shard |
| Same bytes with a new inode before finalization | Original identity remains mandatory even after the manifest link | Cleanup stops without advancing custody |
| Altered auxiliary field, roster or work | Controls are recomputed, per-key proof counters are checked again, and a scoped producer event is required | Rejected before the phase qualifies |

## Accounting

| Trial | Attempt CPU s | Additional observed CPU s | Enclosing CPU s | Elapsed s |
| --- | ---: | ---: | ---: | ---: |
| Clean | 17.851703 | 16.131927 | 33.983630 | 50.396650 |
| With interruption | 32.722202 | 17.455690 | 50.177892 | 70.848891 |

Each attempt starts after reservation. The meter adds the parent's process CPU delta to the larger of direct child wait accounting and reaped-child CPU delta. Microseconds round upward. The enclosing check separately reads parent and child CPU through clone validation, then adds only any positive excess over the sum of receipts. The enclosing observation begins inside the test process. Its extra CPU is material. It is not durably reserved across launcher startup, reconciliation, readback and shutdown.

The supervisor stores a keyed, locked ordered history and head outside the checkout. A package reset cannot restore that history. Losing either authority file, failing authentication or losing a charge stops work. The worker has no signing secret. Producer events describe work observed from the numerical worker. The supervisor independently measures process CPU, RSS and storage. It serializes child launch and settlement, retains capture high-water amounts through settlement and rejects raw output descriptors. File polling can still miss short-lived staging peaks. A local authority and its head can be rolled back together by an actor controlling both. Deployment needs a separately protected head, enforced descendant limits and a quota or independent upper bound for scratch storage.

## Work and retry cost

For each completed solver invocation, including the interrupted invocation before publication, the producer requested 198,891 duration cells, evaluated 183,939 and attempted 188,301 relaxations. The proof requested 1,594,687 cells, evaluated 85,119 and performed 258,787 relaxations. Each of the two clone phase checks independently repeated the proof. The same counts held after retry.

| Observed work including two clone checks | Clean | Interrupted and retried |
| --- | ---: | ---: |
| Numerical worker invocations | 2 | 3 |
| Independent proofs across the 12 keys, including readback | 4 sets | 5 sets |
| Evaluated cells across solver and proof | 708,354 | 977,412 |
| Relaxations across solver and proof | 1,411,750 | 1,858,838 |

These totals sum the reported producer and proof counters. They exclude unrelated model calls, graph building and archive checks. The retry pays again for computation, even when it only writes the missing shard. Each phase contract reserves arithmetic capacity for up to three attempts with 12 solver and 12 proof slots per attempt. The isolated writer separately enforces at most three attempts for the entire run. A new proof instance starts fresh counters. Future production needs an external cumulative work ledger across invocations, including sealed verification after the final attempt. The current arithmetic checks and enclosing observations cannot authorize open-ended rereads.

## Reproduction

Use the pinned Python environment from [the review](REVIEW.md). From a clean checkout of the source revision run the following in a new process for each command. The local meter uses the supervisor's lifetime high-water RSS. Unrelated work in a reused parent can censor a small worker.

```sh
python -B -m pytest -q -s -p no:cacheprovider --tb=short tests/planar_paths/test_p05a4_rehearsal.py
python -B -m pytest -q -p no:cacheprovider --tb=short tests/planar_paths/test_p05a4_meter.py
python -B -m pytest -q -p no:cacheprovider --tb=short tests/planar_paths/test_p05a4_custody.py tests/planar_paths/test_p05a_recovery.py
```

The isolated fixture uses an ephemeral key and an unrelated archive repository. Replaying the tests generates new authenticated histories. The published receipts record observations, not a reusable authority or portable production credentials.
