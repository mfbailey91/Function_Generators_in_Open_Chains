# Study A · admission and launch record

The owner authorized a single 129/32/256 diagnostic for
`span_j1_175_j2_175/application/application_000`. The numerical coordinator
started at **2026-12-28 08:20:50 UTC**. This record establishes the spent
start. It gives **0/30 verified rows at launch**. Verification requires
generation, independent replay, sealed readback and a successful offline
check. The historical [proposal](REVIEW.md) and [hold](hold.json) describe
the decision before approval.

- Qualified source `d6356b83828a5f879ab9c2fb01d2bcc61ccace59`
- Direct admission `4a2b3d6e7078d92efa796a9c8e5f871a46b0e518` on PR #35
- [Scope and limits](../admissions/p05a_probe_spatial_v1_authorization.json) · [Graph](../admissions/p05a_probe_spatial_v1_geometry.json) · [Clock](../admissions/p05a_probe_spatial_v1_clock.json)
- [Software results](verification/software/NOTES.md) · [Final checks](verification/launch-checks.json) · [Preflight](verification/preflight-A.json) · [Launch](verification/launch.json)

## What the monitor enforces

The cost clock opened at 07:53:01 UTC with graph preparation. Each of
generation, independent replay and sealed verification gets 26 CPU-hours
and 32 elapsed hours. Handoffs including preparation and the required
offline check share another 2 CPU-hours and 4 elapsed hours. No transfers
or numerical retries. The maximum is 80 CPU-hours and 100 elapsed hours,
including delays. The measured graph has 88,211 nodes, 636,592 directed
edges and 66,064 historical B edges. Preparation and admission used
471.064 CPU-seconds before the launcher.

One numerical thread runs on the qualified M4 Max. The observed tree
limit is 4 GiB with an early stop at 3.5 GiB. Sampled RSS can miss brief
peaks. The independent monitor targets a 200 ms interval and records the
larger of monotonic and civil gaps. It charges each gap over 2 seconds in
full. A single gap over 5 seconds or more than 10 flagged seconds per
phase stops the attempt. The rest of the campaign remains reserved.

## Monitor only

Keep the original private checkout, host custody and result paths intact.
Do not launch again, resume generation, change the execution checkout or
move a partial archive. The watcher checks completed writers and starts
the bounded offline check when the coordinator settles. These commands
only read status on the original host.

```sh
Q="$HOME/Library/Application Support/Function Generators in Open Chains/P05A/Study A"
cd "$Q/work"
"$Q/runtime/bin/python" -IB scripts/run_planar_p05a_bounded_timing.py --status --run-id p05a_probe_spatial_v1
cat "$Q/review/latest-observation.json"
```

Check the writer checkpoint exits, terminal state, offline supervisor
exit, required CLI exit, offline accounting and distinct row count before
reporting results. Preserve a terminal failure with its charges and
partial evidence. Never publish the key or private authority store.
GitHub recorded the merge of PR #35 into the continuation review branch
at `480f873c9e3f6102eeb2953074e8f8072ecd7201` during testing. Execution
remained pinned to its original PR head. Human scientific review is pending.
