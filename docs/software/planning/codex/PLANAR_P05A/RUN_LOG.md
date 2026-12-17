# P05A run log

## Baseline and software-only activation

The attached package passed all four `SHA256SUMS` checks. The reviewed
commit is an ancestor of the working head, with the exact v1 result
tree. The isolated bundled baseline checker exited 0. Its observed
JSON matched `P05A_BASELINE.json` byte for byte. The checker reproduced
117 optimistic moves for `neutral_001` at grid 129, the two RSS
censors and the 38 upward-rounded sampled reciprocals.

P05A freezes a versioned candidate amendment, separate mission and
reserved output roots. The plan's wording, numerical proposal and
scripts are implementation inputs. The owner's request authorizes
software and tests. No diagnostic or campaign run starts from this
checkpoint.

The focused registry and shared production-guard gates passed 65
tests. Ruff formatting and strict mypy passed for the candidate
protocol and guard modules. All candidate evidence roots remain
reserved.

## Candidate implementation and readback

- `a0e3de93` froze the candidate protocol and separate output
  registry. `94faf123` implemented the exact streamed timing
  engine and directed reachability. `630545e0` introduced safe load
  limits and the isolated corrected viewer. `eec21267` routed the
  actual frozen task families and removed the three-field promotion
  shortcut. `5027e808` added recovery and sealed readback.
- A subsequent adversarial review identified that accounting
  receipts alone cannot authenticate phase ownership or scientific
  bytes, and that generation and replay need separate CPU
  partitions. `9832569e` requires independently authenticated
  phase and publication evidence, exact shard hashes, execution and
  workload identity, and distinct registered generation, replay and
  retry CPU limits. The production phase and metering adapters
  remain unbound and the writer keeps both campaigns closed.
- The original P00, P01, P02, P03, P04 and P05 review checks exited
  zero. P05 reconstructed all four review shards. The two original
  probe readbacks exited 1 with the expected typed RSS censors,
  original manifest digests, 33 verified locks, zero verified
  scientific rows, and exactly one absent witness each. The
  software-only candidate check exited zero with 36 predecessor
  locks and all five run IDs reserved. Its proposed diagnostics
  left no results directory.
- The independent directed-clock check, P04 streamed parity,
  and force/control readback all exited zero. The P04 parity replay
  reproduced the scientific fields of 432 fixed-feed and 144 timed
  attempts, including the three and six unresolved optima. Only work
  counts and the additional reachability records differ. The
  check used 145.972 CPU seconds and 591,691,776 bytes of peak RSS.
  The historical fresh replay used 146.423 CPU seconds.
- The isolated corrected plot passed Chrome checks at desktop and
  phone widths. The archive readback verified 408 accepted
  integration residuals, 60 initial-attempt residuals, all 72 safe
  limit round trips, and the signed direct controls.
- The interpreter was Python 3.11.15 at the original checkout's
  `venv/v48-py311/bin/python`, with NumPy 2.4.6, SciPy 1.17.1 using
  wheel SHA-256
  `e18f12c6b0bc5a592ed23d3f7b891f68fd7f8241d69b7883769eb5d5dfb52696`,
  and threadpoolctl 3.6.0. Each numerical worker used one thread.
  Shared lint commands use temporary caches in the linked checkout.
  An initial strict type check found an unannotated accumulator;
  `8c65642f` corrected it.
