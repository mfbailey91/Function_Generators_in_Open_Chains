import argparse
import hashlib
import json
import subprocess
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("root", type=Path)
parser.add_argument("revision")
args = parser.parse_args()
root = args.root
revision = subprocess.check_output(
    ["git", "rev-parse", args.revision], text=True
).strip()
algorithm = subprocess.check_output(
    ["git", "rev-parse", "--show-object-format"], text=True
).strip()
tree = subprocess.check_output(["git", "ls-tree", "-rlz", revision, "--", str(root)])
inventory = {}
for row in tree.split(b"\0"):
    if not row:
        continue
    spec, path = row.split(b"\t", 1)
    mode, kind, oid, size = spec.decode().split()
    if mode != "100644" or kind != "blob":
        raise ValueError(f"Unexpected Git entry: {row!r}")
    inventory[Path(path.decode())] = (oid, int(size))

files = set()
for path in root.rglob("*"):
    if path.is_symlink() or not (path.is_dir() or path.is_file()):
        raise ValueError(f"Unexpected package member: {path}")
    if path.is_file():
        files.add(path)
if files != inventory.keys():
    raise ValueError("Committed and on-disk package inventories differ")

members = {}
for path, (oid, expected_size) in sorted(inventory.items()):
    git_digest = hashlib.new(algorithm, f"blob {expected_size}\0".encode())
    sha256 = hashlib.sha256()
    observed_size = 0
    with path.open("rb") as stream:
        while data := stream.read(1024 * 1024):
            git_digest.update(data)
            sha256.update(data)
            observed_size += len(data)
    if observed_size != expected_size or git_digest.hexdigest() != oid:
        raise ValueError(f"Committed bytes differ: {path}")
    with (
        path.open("rb") as stream,
        subprocess.Popen(
            ["git", "cat-file", "blob", oid], stdout=subprocess.PIPE
        ) as blob,
    ):
        if blob.stdout is None:
            raise ValueError("Git blob stream was unavailable")
        while data := stream.read(1024 * 1024):
            if blob.stdout.read(len(data)) != data:
                raise ValueError(f"Git object readback differs: {path}")
        if blob.stdout.read(1) or blob.wait():
            raise ValueError(f"Git object readback length differs: {path}")
    members[str(path.relative_to(root))] = {
        "bytes": observed_size,
        "git_blob": oid,
        "sha256": sha256.hexdigest(),
    }
retained = sum(item["bytes"] for item in members.values())
settlement = json.loads((root / "settlement.json").read_bytes())
if retained != settlement["diagnostic_retained_bytes"]:
    raise ValueError("Committed bytes differ from settlement")
print(
    json.dumps(
        {
            "status": "exact_readback",
            "evidence_revision": revision,
            "root": str(root),
            "git_object_format": algorithm,
            "files": len(files),
            "retained_bytes": retained,
            "members": members,
        },
        indent=2,
        sort_keys=True,
    )
)
