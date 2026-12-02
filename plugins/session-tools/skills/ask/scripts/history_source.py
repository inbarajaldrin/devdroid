"""Resolve and read a bounded, stable snapshot of native conversation files."""
import json
import os
import re
import sqlite3
import time
from contextlib import closing
from pathlib import Path


class Unknown(ValueError):
    pass


def version(path):
    s = path.stat()
    return [s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns]


class Reader:
    def __init__(self, root, max_bytes, max_seconds):
        self.root, self.max_bytes = root, max_bytes
        self.deadline = time.monotonic() + max_seconds
        self.bytes = self.rows = 0
        self.files, self.directories = {}, {}
        self.catalog = None
        self.partial = False
        self.tail_prefix = b''
        self.tail_meta = {}

    def check(self):
        if time.monotonic() > self.deadline:
            raise Unknown('history inspection exceeded its budget')

    def paths(self):
        if self.catalog is None:
            self.catalog = []
            for folder in ('sessions', 'archived_sessions'):
                for directory, dirs, files in os.walk(self.root / folder):
                    self.check()
                    if len(self.directories) >= 256:
                        raise Unknown('too many history directories')
                    self.directories[directory] = version(Path(directory))
                    self.catalog.extend(Path(directory) / name for name in files if name.endswith('.jsonl'))
                    if len(self.catalog) > 4096:
                        raise Unknown('too many history files')
        return self.catalog

    def selected(self, sid, harness):
        self.sid, self.harness, self.authoritative = sid, harness, False
        if harness == 'claude':
            projects = self.root / 'projects'
            self.directories[str(projects)] = version(projects)
            found = []
            for i, folder in enumerate(projects.iterdir()):
                self.check()
                if i >= 256:
                    raise Unknown('too many Claude projects')
                if folder.is_dir():
                    self.directories[str(folder)] = version(folder)
                    file = folder / (sid + '.jsonl')
                    if file.is_file():
                        found.append(file)
        else:
            self.directories[str(self.root)] = version(self.root)
            pointers = set()
            for database in self.root.glob('state_*.sqlite'):
                self.check()
                self.files[str(database)] = version(database)
                wal = Path(str(database) + '-wal')
                if wal.exists():
                    self.files[str(wal)] = version(wal)
                with closing(sqlite3.connect(database.resolve().as_uri() + '?mode=ro', uri=True, timeout=0.05)) as db:
                    db.set_progress_handler(lambda: int(time.monotonic() > self.deadline), 1000)
                    columns = {r[1] for r in db.execute('pragma table_info(threads)')}
                    if {'id', 'rollout_path'} <= columns:
                        pointers.update(r[0] for r in db.execute('select rollout_path from threads where id=?', (sid,)))
            if pointers:
                if len(pointers) != 1 or not all(isinstance(p, str) and p for p in pointers):
                    raise Unknown('ambiguous authoritative rollout pointer')
                file = Path(next(iter(pointers)))
                file = file if file.is_absolute() else self.root / file
                if not file.is_file():
                    raise Unknown('selected rollout is unavailable')
                self.authoritative = True
                return file
            found = [p for p in self.paths() if re.search(r'-' + re.escape(sid) + r'(?:_[0-9a-f-]+)?\.jsonl$', p.name)]
            if any(not p.name.endswith('-' + sid + '.jsonl') for p in found):
                raise Unknown('revision selection requires an authoritative pointer')
        if len(found) != 1:
            raise Unknown('missing or ambiguous history')
        return found[0]

    def read(self, file, cutoff=None, visiting=()):
        self.check()
        if str(file) in visiting or len(visiting) >= 16:
            raise Unknown('cyclic or excessive inherited history')
        before = version(file)
        if cutoff is None and self.bytes + before[2] > self.max_bytes:
            raise Unknown('history exceeds byte budget')
        self.files[str(file)] = before
        rows = []
        with file.open('rb') as stream:
            while True:
                self.check()
                line = stream.readline(self.max_bytes - self.bytes + 1)
                if not line:
                    break
                self.bytes += len(line)
                self.rows += 1
                if self.bytes > self.max_bytes or self.rows > 50000 or not line.endswith(b'\n'):
                    raise Unknown('incomplete or oversized history')
                row = json.loads(line)
                if not isinstance(row, dict):
                    raise Unknown('invalid history record')
                # The header can inherit a prefix even when its own ordinal is past the cutoff.
                if cutoff is not None and rows and row.get('ordinal', -1) >= cutoff:
                    break
                rows.append(row)
                if cutoff is not None and row.get('ordinal', -1) >= cutoff - 1:
                    break
        if not rows:
            raise Unknown('empty history')
        meta = rows[0].get('payload', {}) if rows[0].get('type') == 'session_meta' else {}
        if not visiting:
            self.identify(meta)
        if any('ordinal' in r for r in rows) and (any(type(r.get('ordinal')) is not int for r in rows) or
                any(a['ordinal'] >= b['ordinal'] for a, b in zip(rows, rows[1:]))):
            raise Unknown('ambiguous rollout ordinals')
        base = meta.get('history_base')
        if base is not None and (not isinstance(base, dict) or not base):
            raise Unknown('unknown inherited-history format')
        if base:
            reference = base.get('rollout_id') or base.get('thread_id')
            end = base.get('end_ordinal_exclusive')
            if not isinstance(reference, str) or not re.fullmatch(r'[0-9a-f-]{36}', reference, re.I) or type(end) is not int or end < 0:
                raise Unknown('unknown inherited-history format')
            paths = [p for p in self.paths() if p.name.endswith(reference + '.jsonl')]
            if len(paths) != 1:
                raise Unknown('missing or ambiguous inherited rollout')
            inherited = self.read(paths[0], min(end, cutoff) if cutoff is not None else end, (*visiting, str(file))) if end else []
            rows = inherited + rows
        elif meta.get('forked_from_ordinal_exclusive') is not None:
            raise Unknown('unresolved inherited-history cutoff')
        if cutoff is not None:
            if any(type(r.get('ordinal')) is not int for r in rows):
                raise Unknown('inherited history lacks ordinals')
            rows = [r for r in rows if r['ordinal'] < cutoff]
            if cutoff and not any(r['ordinal'] == cutoff - 1 for r in rows):
                raise Unknown('inherited history has not reached its cutoff')
        self.check()
        if version(file) != before:
            raise Unknown('history changed during inspection')
        return rows

    def stable(self):
        self.check()
        return all(version(Path(p)) == v for p, v in {**self.files, **self.directories}.items())

    def identify(self, meta):
        self.selected_identity = meta.get('id')
        if (self.authoritative or self.selected_identity is not None) and self.selected_identity != self.sid:
            raise Unknown('selected rollout has an unknown thread identity')

    def recent(self, file):
        if version(file)[2] <= self.max_bytes - self.bytes:
            return self.read(file)
        rows, start, _ = self.tail(file, allow_partial=True)
        if any('ordinal' in r for r in rows) and (any(type(r.get('ordinal')) is not int for r in rows) or
                any(a['ordinal'] >= b['ordinal'] for a, b in zip(rows, rows[1:]))):
            raise Unknown('ambiguous rollout ordinals')
        return rows

    def is_boundary(self, row):
        if not isinstance(row, dict):
            return False
        if self.harness == 'codex':
            return row.get('type') == 'compacted'
        return not row.get('isSidechain') and (row.get('type') == 'compact_boundary' or
            (row.get('type') == 'system' and row.get('subtype') == 'compact_boundary'))

    def decode_tail(self, data):
        rows = []
        for line in data.splitlines():
            self.check()
            if line.strip():
                self.rows += 1
                if self.rows > 50000:
                    raise Unknown('too many history tail records')
                row = json.loads(line)
                if not isinstance(row, dict):
                    raise Unknown('unreadable history tail')
                rows.append(row)
        return rows

    def expand_tail(self, rows):
        if not hasattr(self, 'expanded_tail'):
            self.expanded_tail = self.decode_tail(self.tail_prefix) + rows
        return self.expanded_tail

    def tail(self, file, allow_partial=False):
        """A bounded tail can prove a recent boundary, never the absence of an older one."""
        self.check()
        before = version(file)
        self.files[str(file)] = before
        meta = {}
        with file.open('rb') as stream:
            if self.harness == 'codex':
                header = stream.readline(64 * 1024 + 1)
                self.bytes += len(header)
                if not header.endswith(b'\n') or len(header) > 64 * 1024:
                    raise Unknown('unreadable rollout identity header')
                row = json.loads(header)
                meta = row.get('payload', {}) if row.get('type') == 'session_meta' else {}
                self.identify(meta)
            self.tail_meta = meta
            limit = self.max_bytes - self.bytes
            if limit <= 0:
                raise Unknown('history exceeds byte budget')
            start = max(0, before[2] - limit)
            stream.seek(start)
            data = stream.read(limit)
            self.bytes += len(data)
        self.check()
        if not data.endswith(b'\n') or version(file) != before:
            raise Unknown('incomplete or changing history tail')
        if start:
            cut = data.find(b'\n') + 1
            start += cut
            data = data[cut:]
        self.partial = bool(start)
        # Locate candidate rows backwards in bytes; message strings are never decoded
        # as markers. Parse the candidate itself before discarding the earlier prefix.
        token = b'"compact_boundary"' if self.harness == 'claude' else b'"compacted"'
        end, candidates = len(data), 0
        while (pos := data.rfind(token, 0, end)) >= 0:
            self.check()
            candidates += 1
            if candidates > 50000:
                raise Unknown('too many possible history boundaries')
            begin, endline = data.rfind(b'\n', 0, pos) + 1, data.find(b'\n', pos)
            row = json.loads(data[begin:endline])
            if self.is_boundary(row):
                self.tail_prefix = data[:begin]
                start += begin
                data = data[begin:]
                break
            end = begin
        else:
            if start and not allow_partial:
                raise Unknown('tail cannot exclude an earlier compaction')
        rows = self.decode_tail(data)
        if not rows:
            raise Unknown('unreadable history tail')
        return rows, start, meta
