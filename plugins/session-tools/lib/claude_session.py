"""What a Claude Code session is on disk, shared by fork-session and move-session.

A session is its transcript (~/.claude/projects/<folder key>/<id>.jsonl) plus files beside it:
its own folder there (subagent transcripts, tool results), session-env, tasks and file-history
under ~/.claude, a background job folder (~/.claude/jobs/<id8>) when it runs in the background,
and the project's memory (~/.claude/projects/<folder key>/memory), which belongs to the folder,
not the session. Fork copies the transcript and its own files under a new id (and merges memory
into a new folder); move takes them, same id, to another machine
or folder. Functions that look inside ~/.claude take it as claude_dir, so callers and tests can
point them elsewhere.
"""

import copy
import json
import re
import shutil
from pathlib import Path

CLAUDE_DIR = Path.home() / ".claude"
WORKTREE_KEYS = ("worktreePath", "inheritedWorktreePath")


# ---------- transcript ----------

def project_key(cwd):
    """Claude's project storage directory name for an absolute cwd."""
    return re.sub(r"[^a-zA-Z0-9-]", "-", cwd)


def read_records(path):
    with Path(path).open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream]


def dump(records):
    return "".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n" for r in records)


def source_path(source, claude_dir=CLAUDE_DIR, project_dir=None):
    """The transcript for a full session id, or a path to its .jsonl."""
    if project_dir:
        path = Path(project_dir).expanduser() / (Path(source).stem + ".jsonl")
    elif source.endswith(".jsonl"):
        path = Path(source).expanduser().resolve()
    else:
        matches = list((Path(claude_dir) / "projects").glob("*/" + source + ".jsonl"))
        if len(matches) != 1:
            raise ValueError("source must match exactly one transcript; use its full path")
        path = matches[0]
    if not path.is_file():
        raise ValueError("source transcript not found: {}".format(path))
    return path


def remap(records, src, dst):
    """Each record's cwd moved from the src prefix to dst. Message text stays as written."""
    out = copy.deepcopy(records)
    for record in out:
        cwd = record.get("cwd")
        if cwd and (cwd == src or cwd.startswith(src + "/")):
            record["cwd"] = dst + cwd[len(src):]
    return out


def map_path(path, pairs):
    """path rewritten by the longest matching (from, to) folder prefix, or None when none matches."""
    for src, dst in sorted(pairs, key=lambda pair: -len(pair[0])):
        if path == src or path.startswith(src + "/"):
            return dst + path[len(src):]
    return None


def remap_paths(value, mapping):
    """Every string in a JSON value with a path prefix in mapping rewritten; longest prefix first."""
    if isinstance(value, str):
        return map_path(value, mapping) or value
    if isinstance(value, dict):
        return {k: remap_paths(v, mapping) for k, v in value.items()}
    if isinstance(value, list):
        return [remap_paths(v, mapping) for v in value]
    return value


# ---------- files beside the transcript ----------

def sidecars(path, session_id, claude_dir=CLAUDE_DIR):
    """(kind, folder) for the session's own files: its folder beside the transcript (subagent
    transcripts, tool results) and its session-env, tasks and file-history."""
    yield "projects_subdir", Path(path).parent / session_id
    for kind in ("session-env", "tasks", "file-history"):
        yield kind, Path(claude_dir) / kind / session_id


def job_folder(session_id, claude_dir=CLAUDE_DIR):
    """A background session's job folder (saved launch options, state)."""
    return Path(claude_dir) / "jobs" / session_id[:8]


def project_memory(path):
    """The memory of the project the transcript belongs to (MEMORY.md and its topic files)."""
    return Path(path).parent / "memory"


def merge_memory(src, dst, backup_dir):
    """src's memory files merged into dst on this machine: new files copied, changed ones replaced
    with the old copy kept under backup_dir, nothing in dst removed. Returns the files written."""
    src, dst = Path(src), Path(dst)
    written = []
    if not src.is_dir() or src.resolve() == (dst.resolve() if dst.exists() else dst):
        return written
    for file in sorted(p for p in src.rglob("*") if p.is_file()):
        rel = file.relative_to(src)
        target = dst / rel
        if target.is_file() and target.read_bytes() == file.read_bytes():
            continue
        if target.exists():
            kept = Path(backup_dir) / rel
            kept.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(str(target), str(kept))
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(str(file), str(target))
        written.append(str(rel))
    return written


# ---------- subagents ----------

def subagent_worktrees(subagents_dir):
    """[(meta path, agent id, worktree path)] for subagents that ran in a git worktree."""
    found = []
    for meta in sorted(Path(subagents_dir).glob("agent-*.meta.json")):
        try:
            data = json.loads(meta.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if data.get("worktreePath"):
            found.append((meta, meta.name[len("agent-"):-len(".meta.json")], data["worktreePath"]))
    return found


def remap_metas(subagents_dir, mapping):
    """Point the subagents' .meta.json worktree paths through mapping; returns how many changed."""
    changed = 0
    if not mapping:
        return changed
    for meta in Path(subagents_dir).glob("agent-*.meta.json"):
        data = json.loads(meta.read_text(encoding="utf-8"))
        fixed = dict(data, **{k: map_path(data[k], mapping) or data[k] for k in WORKTREE_KEYS if data.get(k)})
        if fixed != data:
            meta.write_text(json.dumps(fixed), encoding="utf-8")
            changed += 1
    return changed
