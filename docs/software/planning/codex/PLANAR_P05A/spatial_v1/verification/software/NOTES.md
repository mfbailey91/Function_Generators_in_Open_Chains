# Study A software qualification

Both candidates ran on the M4 Max with Python 3.11.15, NumPy 2.4.6,
SciPy 1.17.1, threadpoolctl 3.6.0 and single-thread numerical settings.
The final admission changes eight registration files. Source, tests,
scripts and historical results are identical across the two candidates.

| Candidate | Focused direct | Full direct | Reconciled full | Skipped |
| --- | ---: | ---: | ---: | ---: |
| Source S, d6356b83 | 515/516 | 3,414/3,415 | 3,415/3,415 | 0 |
| Admission A, 4a2b3d6e | 516/516 | 3,414/3,415 | 3,415/3,415 | 0 |

The focused tests overlap the full suite. Each [source](S1/logs.zip)
and [admission](A1/logs.zip) ZIP preserves the direct results, XML,
partition commands and exit receipts, unchanged isolated controls and
archival control. The [source receipt](qualified-S.json) and
[launch checks](../launch-checks.json) record the failures and hashes.
The regression driver collects partition exits individually. Its exit
alone cannot establish a pass.

- Both checkouts lack the historical V4.7 resume test's untracked launch
  and settlement inputs. The isolated test passed for each revision with
  the four versioned inputs and two archived files from `af755db2` after
  checking all six pinned hashes. Historical trees remained untouched.
- In S's concurrent focused suite, the unmeasured stopped-debit case
  raised a Darwin group-signal permission error near child exit. The
  same case passed in S's full suite, in isolation with the original two
  busy-child controls, and on A. Both controls passed in isolation on A.
  This does not establish that the race can never recur.
- Source quality, candidate, timing parity, clock, scientific and protocol
  checks passed. Both earlier P05 fine probes returned their expected
  censored disposition and exit 1. The exact gate commands and exits are
  in the logs. No original tolerance or timing assertion changed.

## Disposable rehearsal

The first 5/4/16 fixture [stopped](disposable-S1-status.json) with an
unreaped descendant. Wrapping the numerical process directly with
`caffeinate` added a child to its observed tree. The [second fixture](disposable-S2.log)
ran without that wrapper and verified 30/30 disposable rows through
independent replay, sealed readback and offline inspection. A 3.710 s
sampling gap was flagged and charged during generation. It remained
within the single and accumulated limits. Those fixtures have no
scientific credit. Sleep prevention for the spatial attempt runs in
separate sibling processes.
