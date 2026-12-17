## Portable custody and spending recovery

Active publication verifies the original device, inode, hash and size of each completed shard. A same-byte replacement cannot satisfy active resume. The exact original publisher and metered same-phase retry are recorded separately. The temporary shard link may match its committed pending inode during recoverable publication. After the terminal link, the separate locked cleanup verifies the staged manifest and its original inode against supervisor history, checks the exact link count, syncs the terminal directory, removes only the staged name and records completion. The cleanup never opens a writer.

The read-only verifier authenticates the exact manifest digest and completed finalization against independent supervisor history. It requires a single-link manifest and rejects every staged draft. The manifest binds the local ledger and event journal and is checked against the committed source and admitted input identities. The verifier inventories the regular files, checks their hashes and sizes, verifies the publisher and retry proofs, and rejects aliased files or directories. Original device and inode values remain part of the historical publication and retry proof. A fresh checkout supplies new inode values and still verifies the sealed content. A successful readback does not reopen the archive.

| Failure window | Verified result |
| --- | --- |
| Ledger rolled back alone | Local event journal and ledger disagree. Resume refuses before writes. |
| Ledger and local journal rolled back together | Independently enumerated spending conflicts with the package snapshot. Resume refuses before writes. |
| Package removed after a settled attempt | The registered run identity still has history. Fresh creation refuses before creating the package. |
| Concurrent first reservations in two checkout roots | Atomic expected-history comparison admits one reservation and prevents writes by the loser. |
| Supervisor unavailable | Verification treats history as unknown and refuses before writes. |
| Death after durable reservation, before local journal append | Unknown local attempt cannot be started or reissued. Resume leaves the package unchanged. |
| Death after durable settlement, before local journal append | Exact independent receipt is reconciled into the valid reserved attempt once. Resume advances the ordinal. |
| Death after a local append, before its ledger checkpoint | Local journal and ledger disagree. Resume holds and preserves both files for custody. |
| Death after sealing intent or staged-inode authorization, before manifest publication | Only the exact terminal intent and digest can finish publication. Once the link is authorized, resume must preserve the original staged inode. |
| Death after linking the manifest or removing the staged link, before finalization | Portable verification holds. Locked cleanup verifies the recorded inode before syncing and recording completion, without yielding a writer. |
| A staged hardlink is added after successful finalization | Verification rejects the extra alias and cleanup rejects the already-finalized history. |
| Rolled-back draft after sealing | Independent terminal history prevents reopening. |

The fixture supervisor uses a durable SQLite database outside the package and the Git checkout. Initialization is explicit. Reopening a missing database returns unavailable history. The fixture has no production binding.
