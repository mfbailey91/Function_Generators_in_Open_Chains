# V4.8 Phase B resource findings

The fixed five-cell diagnostic completed from source `0f0349e7009be1e0a126bffb332d0082dd1fe22d`.
The native outputs and terminal ledger are in evidence commit
`e552a2b548921e02aa0b12570265257ce1f1146c`. Both published archives passed
fresh-evaluator replay and a separate read-only inventory and ledger audit.
The measured diagnostic used **899.621550 aggregate CPU seconds** and charged
**900 of its 1,800 CPU seconds** to the live ledger. Phase B recorded five completed cells on five attempts, with zero censored
cells.
[Read-only audit](verification/readback.json)

## Cold preparation and reuse

| Measured operation | Primary CPU seconds | Fresh replay CPU seconds |
| --- | ---: | ---: |
| Cold 129×129 planning lattice, 32 samples per edge, all three arms | 402.319754 | 403.513580 |
| Attachments for the single frozen physical task | 0.839898 | 0.841601 |
| Six searches, both algorithms on each of three arms | 6.906957 | 6.864536 |
| First requested policy, including attachments, searches and result preparation | 7.802331 | 7.761731 |
| Second requested policy, cached result lookup | 0.000001 | 0.000001 |

The previously censored A* cell ran first and completed. Both planning
policies recorded success on the frozen request. The earlier attempt remains
in the record as a **257.523927 CPU-second lower bound for that attempt**.
It covered the entire unfinished cell. The two cold-lattice observations
above use the same geometry,
level, and execution identity and come from independent evaluator instances.
They are repeat measurements on one case.
[Historical censor and frozen cell order](../V4_8_CERTIFICATION_FOLLOWUP/phase_b_manifest.json)

The lattice is attached to the active pair and level. The query cache
applies to the matching physical task within that prepared evaluator. A*
was the first requested policy and performed both searches on each arm.
Dijkstra then selected its existing result. The warm timing measures
selection. The experiment exercised one physical task. Cross-task reuse and
the distribution of cold preparation costs across pairs remain unmeasured.

## Fine flow

Each primary policy and its replay covered all 8,000 steps with
`dt=0.0025`, ending at `t=20`. Each scientific outcome was `timeout` at
the scheduled horizon. The archive retained all three outcomes.

| Frozen flow policy | Primary evaluation CPU seconds | Replay evaluation CPU seconds |
| --- | ---: | ---: |
| `q_euclidean` | 16.834973 | 16.782942 |
| `u_covariant_q_control` | 5.520479 | 5.500798 |
| `u_euclidean` | 5.564209 | 5.554960 |

## Native archive and replay

The table reports inclusive stage CPU clocks. Readback includes scientific
validation. The validation work is already included in the elapsed clocks
of its parent stages. The full replay CPU for both published phases is
substantially greater than ZIP validation because it recomputes the
scientific outcomes from fresh caches. Recomputing and comparing the
five cells used 440.368544 CPU seconds.

| Operation | Planning CPU seconds | Flow CPU seconds |
| --- | ---: | ---: |
| Primary phase, including computation and publication | 410.267554 | 32.312847 |
| Encode cell trajectories | 0.016574 | 1.214816 |
| Write cell archives | 0.021371 | 0.144506 |
| Consolidate task archive | 0.037512 | 0.193023 |
| Publish pair ZIP | 0.023493 | 0.127325 |
| Read back and scientifically validate the published pair | 0.015221 | 1.353240 |
| Verify native inventory for replay | 0.000905 | 0.001611 |
| Stream archived cells for replay, including scientific validation | 0.015687 | 1.361498 |
| Independently re-evaluate cells and compare scientific results | 411.292816 | 29.075728 |

The primary phases spent approximately 0.145 CPU seconds on startup,
archive handling, validation, and bookkeeping beyond planning evaluation
and the cold lattice, and 4.393 CPU seconds beyond flow policy evaluation.
These differences use the measured enclosing phase times and include
small unclassified costs. The native pair ZIPs contain two planning cells
in 54,830 bytes and three flow cells in 2,409,642 bytes. The replay lane
read both native archives with fresh evaluators and matched all five
scientific results.
[Native planning metadata](../../../../../results/v4_review/v4_7_fine_resource_qualification/planning/phase_manifest.json)
[Native flow metadata](../../../../../results/v4_review/v4_7_fine_resource_qualification/flow/phase_manifest.json)

## Settlement and scope

| Resource or disposition | Result |
| --- | ---: |
| Prior settled campaign CPU seconds | 58,260.685608 |
| Diagnostic CPU seconds charged | 900 |
| Cumulative settled campaign CPU seconds | 59,160.685608 |
| Remaining campaign CPU seconds | 27,239.314392 |
| Remaining CPU seconds after the 6,200-second replay and 1,000-second closeout reserves | 20,039.314392 |
| Final retained diagnostic bytes, including settlement | 2,572,174 |
| Peak temporary logical bytes | 7,124,076 |
| Peak combined logical bytes | 7,384,764 |
| Remaining campaign artifact bytes | 4,185,603,402 |
| Conservative aggregate RSS upper bound from the two reaped peaks | 680,280,064 bytes |

The supervisor enforced a 1,647-second worker CPU limit inside the
1,800-second aggregate envelope. The native archive limits were 256 MiB
retained, 256 MiB temporary, and 512 MiB combined. The RSS ceiling was
4 GiB. RSS was monitored and checked against the
authoritative per-process peak measurements. The storage peaks cover the
native pre-write projection and sampled coexistence. The in-run archive
quota checks took 0.538899 CPU seconds and are already counted in the
diagnostic.
[Machine-readable settlement](../../../../../results/v4_review/v4_7_fine_resource_qualification/settlement.json)

One pair and one physical task give clear measurements for cold
construction, same-task reuse, and the cost of publishing and replaying
this archive. The evidence is still insufficient for a population-scale
resource bound. The remaining allowance carries the historical censored
attempts and this diagnostic's charge. The population calibration,
comparative production, and held-out confirmation remain incomplete.
Human review is pending.
