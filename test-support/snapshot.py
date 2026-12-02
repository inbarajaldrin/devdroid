"""Read-only tree proof: paths, modes, nanosecond mtimes and SHA-256, never contents."""
import hashlib
import argparse
import json
import os
from pathlib import Path
import stat
import sys


def snapshot(root, cached=None):
    rows = {}
    cached = cached or {}

    def visit(path):
        info = path.lstat()
        row = {"mode": info.st_mode, "mtime_ns": info.st_mtime_ns, "ctime_ns": info.st_ctime_ns,
               "size": info.st_size, "inode": info.st_ino, "device": info.st_dev}
        key = str(path.relative_to(root))
        if stat.S_ISREG(info.st_mode):
            prior = cached.get(key, {})
            # A content write changes ctime even when bytes or mtime are restored.
            # Reuse a digest only for the same unchanged inode, never just its filename/mtime.
            if all(prior.get(field) == value for field, value in row.items()) and "sha256" in prior:
                row["sha256"] = prior["sha256"]
            else:
                with path.open("rb") as stream:
                    row["sha256"] = hashlib.file_digest(stream, "sha256").hexdigest()
                after = path.lstat()
                if (info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns) != (after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns):
                    raise RuntimeError(f"File changed while hashing: {path}")
        elif stat.S_ISLNK(info.st_mode):
            row["link"] = os.readlink(path)
        rows[key] = row
        if stat.S_ISDIR(info.st_mode):
            for child in sorted(path.iterdir()):
                visit(child)

    if root.exists():
        visit(root)
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("baseline", type=Path, nargs="?")
    parser.add_argument("--reuse", action="store_true", help="reuse hashes only for unchanged device/inode/ctime/mtime/mode/size")
    args = parser.parse_args()
    root, output = args.root, args.output
    before = json.loads(args.baseline.read_text()) if args.baseline else None
    rows = snapshot(root, before if args.reuse else None)
    output.write_text(json.dumps(rows, sort_keys=True, separators=(",", ":")) + "\n")
    print(f"{len(rows)} entries; manifest SHA-256 {hashlib.sha256(output.read_bytes()).hexdigest()}; {output}", flush=True)
    if before is not None:
        changed = [key for key in sorted(before.keys() | rows.keys()) if before.get(key) != rows.get(key)]
        for key in changed:
            print(json.dumps({"path": key, "before": before.get(key), "after": rows.get(key)}, sort_keys=True))
        if changed:
            sys.exit(f"FAIL: {len(changed)} real-home entries changed")
        print("PASS: real ~/.devdroid is byte-identical; all modes and mtimes match")
