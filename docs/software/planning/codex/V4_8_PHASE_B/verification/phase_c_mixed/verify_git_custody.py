"""Verify byte custody of the mixed diagnostic against its raw evidence commit."""

import hashlib
import json
import subprocess
from pathlib import Path

root = Path("results/v4_review/v4_7_fine_mixed_qualification")
evidence = "904c7f3fdd82db739cd9491b3cd8fa8447eeea11"
launch = json.loads((root / "launch.json").read_bytes())
settlement = json.loads((root / "settlement.json").read_bytes())
records = subprocess.check_output(
    ["git", "ls-tree", "-r", "-z", evidence, "--", root.as_posix()]
)
members = {}
with subprocess.Popen(
    ["git", "cat-file", "--batch"], stdin=subprocess.PIPE, stdout=subprocess.PIPE
) as git:
    assert git.stdin is not None and git.stdout is not None
    for row in records.split(b"\0"):
        if not row:
            continue
        meta, path_bytes = row.split(b"\t", 1)
        mode, kind, oid = meta.split()
        assert mode == b"100644" and kind == b"blob"
        path = Path(path_bytes.decode())
        assert path.is_file() and not path.is_symlink()
        git.stdin.write(oid + b"\n")
        git.stdin.flush()
        header = git.stdout.readline().split()
        assert header[:2] == [oid, b"blob"]
        size = int(header[2])
        assert size == path.stat().st_size
        remaining = size
        digest = hashlib.sha256()
        with path.open("rb") as raw:
            while remaining:
                block = git.stdout.read(min(remaining, 1024**2))
                assert block and block == raw.read(len(block)), path
                remaining -= len(block)
                digest.update(block)
            assert not raw.read(1)
        assert git.stdout.read(1) == b"\n"
        members[path.relative_to(root).as_posix()] = {
            "git_blob": oid.decode(),
            "sha256": digest.hexdigest(),
            "bytes": size,
        }
    git.stdin.close()
    assert git.wait() == 0
actual = {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}
assert set(members) == actual
size = sum(v["bytes"] for v in members.values())
assert size == settlement["diagnostic_retained_bytes"]

print(
    json.dumps(
        {
            "scope": (
                "Exact on-disk and Git blob custody comparison of the mixed prefix."
            ),
            "source_revision": launch["source_revision"],
            "evidence_revision": evidence,
            "files": len(members),
            "retained_bytes": size,
            "members": members,
        },
        indent=2,
        sort_keys=True,
    )
)
