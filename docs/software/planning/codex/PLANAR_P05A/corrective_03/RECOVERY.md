# P05A.3 custody and crash recovery

## Admitted identity

A read-only check derives the canonical full contract from the trusted source revision, admission, committed input identities, ordered shard roster and typed recovery allowances before opening local writer state. All mutable ledgers must match those typed bytes. For example, integer 3 and double 3.0 have distinct encodings. A stable slot identifies the mission and registered relative root. The supervisor atomically claims that slot for the full contract at the first reservation. Competing checkout locks and subsequent source revisions share the slot.

The full contract preserves the prior supervisor namespace for discovering historical spending. Current publication events use a versioned custody marker and the sealed receipt schema advances to v3. Prior authenticated v2 seals remain eligible for read-only verification under their original format. Ambiguous legacy history remains unavailable. The SQLite provider exercises the contract in isolation and has no production binding.

## Authenticated order

The writer syncs the staged scientific bytes before the supervisor records their run, attempt, phase, shard ID, path, hash, size and original inode. It commits the matching local event and checkpoint before linking the final name. Retained-shard revalidation goes into the same authoritative event sequence and names the original author and inode. Each meter receipt authenticates the ordered custody-event count and digest for its attempt, including zero-event attempts. Portable readback verifies sealed bytes and the same external author and charge sequence from a fresh nonlocal Git clone.

| Window or mutation | Disposition |
| --- | --- |
| Equivalent float replaces an integer recovery limit, with rehashed local header | The typed admitted contract rejects the altered snapshot. The competing package and history remain unchanged. |
| Competing checkout or another source claims the same slot | The verified history or atomic first-reservation check rejects the competing writer. |
| Exact stage is missing after the supervisor publication append | Recovery holds before writing and retains the evidence snapshot. |
| Death after external publication append and before the local journal append | The exact staged inode, size and digest prove the single tail. Recovery records that event and completes the link once. |
| Death after the local publication journal append and before the checkpoint | Recovery reconciles the exact same event once and preserves the original author. |
| Death after shard link and before final local checkpoint | Recovery confirms the durable publication and both temporary and final aliases, then preserves the final name and original author. |
| Local ledger and journal roll back to the checkpoint after reservation but before a paid publication | The external sequence still contains the publication and settlement. Recovery holds and the rolled-back snapshot stays unchanged. |
| Valid retry | A completed same-phase proof retains the first publisher, charges both attempts and adds only the missing second shard. |
| Meter receipt supplies a different custody digest | The writer refuses settlement with its local ledger and files unchanged. |
| Death after a verified settlement or its local journal append and before checkpoint | The exact supervisor and meter records reconcile the settlement once. |
| Death before a reservation has any matching local record | Recovery holds the charge boundary and prevents reuse. |
| Unavailable supervisor, foreign publisher, wrong inode or missing same-phase proof | Verification holds before changing the package. |
| Death around terminal link | The guarded terminal cleanup requires the exact staged manifest and authorized inode, and the sealed package never reopens for writing. |
| Read-only clone | A finalized clone supplies new filesystem inodes while preserving authenticated original publication identity, content and spending. |

The dedicated custody file reproduced two defects on the pinned revision, with three passing controls. The corrected isolated custody suite ran 59 tests with zero skips. Ruff, formatting and strict mypy passed on the two custody source files.
