# Codex implementation and execution notes

Use the original handoff directory for checks. Treat all included files as proposal inputs. Do not alter their contents to obtain a match. The included checkers run with Python 3.11 and the standard library. They do not authorize or run a solver.

## Minimum work to reach the two starts

1. Read `AGENTS.md`, the active plan and current evidence, then verify the package and predecessor records as in `PLANAR_2R_CLOSEOUT.md`. After checking branch ancestry, require a clean execution checkout. Never clean another worktree to accomplish this.
2. Implement the B adapter, scoped admission and readback, while preparing R on a separate development checkout as useful. Give B priority. Once B qualifies and has binding authority, launch B. Avoid competing resource-intensive work. During monitoring, leave execution checkout and ledger untouched. Stage R source and test it outside the running checkout. Do not use a new launch as a status check.
3. After B settles, verify, commit and report its result or exact stop. Independently qualify and execute R from committed source. Ship the derived atlas only from identified verified inputs, with missing or unresolved slots visibly accounted for. No general infrastructure phase or new research campaigns.

## Code map at the pinned revision

All modules below are under `src/inequality_mechanisms/experiments/planar_paths/` unless otherwise stated.

| Surface | Specific change or invariant |
| --- | --- |
| `calibration_probe.py` | Factor a checked roster boundary before `_cold_lattice`. Use the existing timed-only and primary-only numerical branches. Replace coverage statements for these new scopes with accurate family-specific metadata. |
| `p05a_work.py`, `p05a_timing_proof.py` | Construct per-horizon and per-phase work allowances. Bound all producer and verifier passes. Keep timing-pair checks scoped by full task, graph, setting, arm and domain. The same task at 128 and 256 needs separate work maps. |
| `p05a_bounded_timing.py`, `p05a_worker.py`, `p05a_diagnostic.py` | Their original run allowlist, both-family expectations and 30-key reconciliation are historical invariants. Share internals through new scoped entry points. Never impersonate a legacy diagnostic. |
| `calibration_batches.py`, `p05a_operands.py`, `p05a_graph.py` | Build explicit R batches, avoid unnecessary timed objects, validate each execution witness and input digest on fresh graph caches. Clear batch caches to avoid cumulative memory growth. |
| `acceptance.py`, `p05a_calibration.py` | Reuse comparison semantics with the registered keys and axes. The full reconciler expects 2,160 primary + 720 timed. Do not change that count. Compare B across archived and fresh inputs through an explicit immutable crosswalk. |
| `load_study.py`, `loss_study.py`, `travel_metrics.py`, `src/inequality_mechanisms/search/widest.py` | Capture the actual load frontier, route controls, and per-edge terms. Use full paired validity on excursions. Include the connectors. Keep unmapped states and failed controls. |
| `review_p05a.py`, `review_view_p05a.py` | Reuse plotting conventions. The original smoke reader is tied to old fixtures. Derive a new atlas from the new readback only, with separately marked archived panels. |
| `src/inequality_mechanisms/audits/` | Add the new mission and guarded sibling roots. Register B and R independently. Bind source, host, environment, clock, limits, keys, archive sizes and the signed terminal receipts. Keep private key material outside every repository, report and exported log. |

## Verification contract

- Record exact commands, dependencies, working tree, source and admission SHAs, input and graph hashes, phase counters, process measurements, archive inventories, output paths, exits and exceptions. Pin current accepted thresholds and require the task-bank values exactly. Keep source and evidence commits separate.
- Check the historical grid, directions including near-axis directions, affine and identity controls, branch/rank checks, edge attachments and domain nesting. Check independent threshold reachability, endpoint and interior bottlenecks, signed power balance, no-wait feasibility inclusion and terminal clock. Preserve inconclusive statuses where bounds do not decide.
- Write tests against the actual solver dispatch and the readback CSV. Instrument a fixture that would otherwise select all four timed tasks. Reject extra arms, primary or 512 work in B, any timed path in R, duplicate horizons, changed endpoints and an invalid cross-phase digest. Demonstrate that B and R use their respective allowlists, while the legacy evaluator still rejects unauthorized settings.
- Exercise 68/72 versus 69/72, 2/3 versus 3/3, zero absolute threshold, matched infeasibility, ideal-unbounded, unresolved incumbents, changed status or value kind, missing rows and no finite comparisons. Reject a changed archived comparison and clocks accidentally joined by task only.
- Exercise corrupt bundles, source drift, occupied or aliased paths, failure at each numerical phase, monitor teardown, spent starts, malformed exports and full readback. Independent replay must recompute, not read the first writer’s answer. Compare canonical scientific content, with performance counters kept separate. Reject incomplete witnesses even if scalar values match.
- Run the relevant `tests/planar_paths` families including acceptance, calibration, graphs, operands, proof, spatial driver, admission, resource and evidence tests. Use the actual regression driver from the qualified project environment and preserve direct failures and skips. The Study A qualification notes record process-exit races and an extra child from sleep prevention. Use the established qualified sibling arrangement and never suppress failures. Repeat the required full gates on the committed candidate. No numerical campaign retries.

## Evidence files to produce

| File or directory | Required content |
| --- | --- |
| `study_b/` | Fresh timed witnesses, two clock comparisons, the matched spatial comparison, proof-key inventory, per-group decisions, rank and route change tables |
| `study_r/` | Primary winners and bounds, paired contrasts by setting, 144 control bundles, frontier and map records, per-group decisions and exclusions |
| `review/index.html` | Standalone atlas with motion, geometry and force comparisons, filters, export and visible limitations |
| `review/summary.md` and `review/claims.csv` | Scientific findings with supporting keys, denominators and scope, including adverse and near-null examples |
| `review/decision.json` | Separate integrity, stability, physical interpretation and reduced closure fields. Explicitly record full-study credit as zero. |
| `review/reproduce.md` and `review/SHA256SUMS` | Exact read-only reproduction commands and hashes, with input and source references |

The CSV checks below are additional inventory checks on the real verifier exports. They cannot validate the calculations or prove the exports came from the sealed archive. Require the project reader, bound receipts, exact scientific digest agreement, offline exit 0 and independent recalculation of the reported arithmetic. Do not create the exports by copying a supplied roster.

- Export B and R separately using the identifying fields in `fresh_keys.csv`. Use `fresh` for origin and a genuinely blank clock for R. Include the normalized outcome, value kind, original status, feasibility, reason, witness and source digests. Keep observed failed outcomes typed. Use separate missing-key inventories for partial archives.
- Export R controls using the identifying fields in `control_keys.csv`. Require the content and digest of each bundle in the project verifier. Use `comparisons.csv` for **observation joins**, never as dispatch instructions. Its two groups of columns beginning with `coarse_origin` and `fine_origin` carry the setting and origin for each operand.
- `timed_references.csv` contains scalar extracts. Recover full route steps and proof metadata from the pinned archives for trajectory comparisons. Never silently patch them into a new run.

~~~sh
# Working directory is the original handoff directory.
python3 -IB check_scope.py --repo "$REPO" --stage B --fresh "$B_READBACK_CSV"
python3 -IB check_scope.py --repo "$REPO" --stage R --fresh "$R_READBACK_CSV" --controls "$R_CONTROL_CSV"
~~~

For a partial execution, preserve the actual counts and causes before any incomplete verdict. A clock-resolution failure with intact evidence does not block fixed-feed R. A failure of common geometry or the shared control kernel blocks dependent evidence until resolved. Never close a gap by treating unattempted slots as infeasible.
