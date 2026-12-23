# P05A timing resource model

The candidate preserves exact integer-deadline status, loss and witness
from the dense P04 algorithm, with a different calculation order for
work accounting. A directed breadth-first pass computes separate
optimistic bounds from the actual start and toward the actual goal.
Each move request satisfies both bounds before the model evaluates it.
The search uses one duration block and one binary64 label table at a
time. It reconstructs the certified path before releasing the first
label table and starting an optimistic pass when a certified prefix
encountered an unresolved transition. Exact ties use predecessor tick,
source vertex and edge identity. All unresolved moves or waits capable
of starting an optimistic route remain available in that pass.

The distance argument for pruning uses `h_s(u) ≤ t` on any feasible
prefix and `h_g(v) ≤ H − t − k` on any feasible suffix. A positive-duration
wait cannot lower either minimum. The proof uses topology only and
makes no monotonicity assumption about signed drag compensation or
effort versus duration.

The model charges one `8N(H + 1)`-byte label table, `258N + 190E + 512(H + 1)` bytes of count-based topology, sorting, BFS queue, traceback
and index allowance, `320 × min(E, b)` bytes of block scratch, and the
declared bounded cache. It then accounts for the separately held nominal
edge and wait coefficients, at 185 bytes per represented edge or node,
and a 2 KiB per-element model evaluator scratch allowance for the
1,024-element blocks. A cache is optional and bounded to 16 MiB in the
development native adapter. These are solver and model array estimates
using the censored probes' recorded dimensions. Actual fine-graph
dimensions and resource costs have yet to be measured.

| Candidate | Nodes, directed edges, horizon | Dense float and mask | Streaming solver | Solver + nominal coefficients + model block |
| --- | --- | ---: | ---: | ---: |
| Fine spatial | 88,211 · 636,592 · 256 | 1,398.762 MiB | 326.452 MiB | 456.328 MiB |
| Fine timing | 22,203 · 159,456 · 512 | 700.734 MiB | 137.819 MiB | 171.869 MiB |

The existing process-tree watchdog reserves 256 MiB of its 2 GiB
ceiling, leaving a 1,792 MiB early-stop threshold. Full package
admission still needs verifiable bounds for the retained lattice,
validated overlay, interval and fixed-route searches, Python and
library overhead, supervisor, preparation temporaries, publication,
replay and scratch. Arc and duration-cell caps count different work:
the latter also charges requests that evaluate to infeasible and never
produce a relaxation. Neither cap is an estimate of time to completion.

The two old censor records are the only actual fine-run resource
observations. The proposed candidate clocks and resource envelopes
remain unadmitted. Candidate software validation uses the old coarse
P04 blocks and small exact scheduling controls. The timing parity
readback records coarse CPU, worker RSS, work and verified scientific
fields separately.
