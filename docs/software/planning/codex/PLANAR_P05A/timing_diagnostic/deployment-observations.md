# P05A local software deployment probes

These exercises used no fine solver, production worker ticket, or scientific archive. The timing destination remained absent throughout. The interpreter attestation is a read-only deployment identity check. The watchdog is a bounded software exercise with a deliberately reduced threshold.

## Interpreter identity

The existing accelerated SciPy environment used `/private/tmp/p05a5-admitted-venv/bin/python -I -B`. The restricted host could not read CPU capacity. Approved host access verified the Apple M4 Max with 14 available CPUs and 38,654,705,664 bytes of physical memory, and the writable registered archive volume with 4,096-byte allocation blocks and 1,048,576-byte I/O blocks. The canonical check still held SciPy BLAS and LAPACK because their Accelerate paths resolved to system dispatch libraries that lacked inspected hashes and thread identities. The same executable without `-I`, using the maintained launcher environment, saw SciPy OpenBLAS and reported no canonical identity issues. The receipt at that invocation still held because the probe requires isolation. This discrepancy can make the invoking process pass runtime identity before an isolated worker fails it. [Restricted receipt](verification/runtime-restricted.json) · [Isolated host receipt](verification/runtime-host.json) · [Launcher comparison](verification/runtime-parent-openblas-host.json)

A separate virtual environment inherited the same Python 3.11.15 base and NumPy 2.4.6. It installed the available official SciPy 1.17.1 CPython 3.11 macosx_12 arm64 wheel from local scratch without a dependency update. The wheel SHA-256 is `e18f12c6b0bc5a592ed23d3f7b891f68fd7f8241d69b7883769eb5d5dfb52696`. With one-thread worker variables, `/private/tmp/p05a-timing-qualified-venv/bin/python -I -B` verified the archive, CPU, NumPy and SciPy dispatch with no identity issues. SciPy BLAS and LAPACK both resolved to the one-thread OpenBLAS 0.3.30 provider with SHA-256 `20ec0b2b6e446f7160893036ed079ae9a536af7e017b95ec323b09a8acea6873`. NumPy OpenBLAS 0.3.34 and the OpenMP pool also reported one thread. Thirty bounded streamed-search and independent proof parity tests passed on this interpreter. The integrated lifecycle and final runtime receipts are tracked in the review's gate summary. [Successful host receipt](verification/runtime-openblas-host.json) · [Parity log](verification/streaming-proof.log) · [Reproducer](tools/observe_runtime.py)

The checked scope is host/runtime identity. Admission and resource limits require separate proof. Source changes were in flight during these independent software probes.

## Watchdog observations

The bounded lifetime test touched 24 MiB in its root, 4 MiB in a short-lived descendant, and 8 MiB in a descendant held for 250 ms. The process table saw the longer descendant. The 4 MiB child ran and reaped within 1.184 ms, with 6,701,056 bytes of kernel RSS, and was completely missed by the table. The sampled tree peak was 45,875,200 bytes across five samples.

The forced-stop test touched at most 40 MiB in its child. The observer's test threshold was 50,331,648 bytes, below the deployment threshold of 1,879,048,192 bytes. It reacted to a sampled peak of 54,558,720 bytes, reported a sampled RSS stop, reaped the root with SIGKILL, and saw no surviving known child. The largest sample interval was 97.273 ms. Three additional repository tests passed on the proposed interpreter: the 8/280 MiB real-worker RSS reap controls and the real wall-stop/custody control. [Watchdog receipt](verification/watchdog.json) · [Reproducer](tools/observe_watchdog.py)

The 48 MiB request to install Darwin `RLIMIT_AS` failed before the 64 MiB test allocation, including with the approved host read. This is one rejected enforcement mechanism. File-size and per-process CPU limits remain independent of process-tree RSS. [Host address-limit observation](verification/darwin-address-limit-host.json)

## Still needed for deployment

| Missing term | Evidence needed for a defensible bound |
| --- | --- |
| Python and allocator | Full supervisor, worker and reader heap terms, arena retention and allocator transients across repeated timing tasks and retries. |
| Interpreter and numeric libraries | Resident mapped runtime footprint and its lifetime overlap. Hashes and a one-thread observation identify libraries without bounding their residency. |
| Supervisor and all descendants | A verified process lifetime and allocation ceiling from startup to reap including temporary Git commands. A real short-lived fork was missed above. |
| Graph heap and lattice rejections | A bound for graph-build Python objects and rejections alongside frozen NumPy graph arrays. Counts of accepted nodes or edges alone omit these live objects. |
| Native/model scratch | Deployment-specific upper allocation bounds for NumPy, SciPy, geometry and loss-model paths at the selected block widths. |
| Both phase inventories | Parent and reader overlap for generation/replay data, retained recovery objects and full proof/digest inventories. |
| Serialization and archive scratch | Count encoded/decoded object and bytes copies, archive publication staging, frame validation and readback assembly separately from file-size limits. |
| Retry and cleanup | Persisted portions, outstanding worker buffers, cleanup and shutdown allocation limits across the one retry and seal. |
| Poll and cleanup growth | The non-scientific sampler evidence demonstrates detection and teardown only. A defensible reserve needs maximum additional bytes during both intervals, or true hard containment with an accepted accounting quantity. |

The historical component reservation of 534,046,300 bytes for timing leaves 1,345,001,892 bytes under the early ceiling for the eight residuals. The fixed 268,435,456-byte reserve separately covers maximum growth through polling and cleanup. The measured 54,558,720-byte dummy tree and the old reduced fixture high-water marks do not bound these terms or transfer to 65/32/512. The present host watchdog observes supervisor plus one direct child, with secondary readback accounting. Whole-tree enforcement and between-sample growth remain the concrete deployment blockers. The smallest defensible continuation is an accepted containment mechanism whose accounting proves the specified RSS quantity, or a phase-by-phase sizing and lifetime redesign that removes the unbounded ancestors/native/serialization overlaps and bounds growth independently. No reviewed field should be populated from the residual headroom itself.
