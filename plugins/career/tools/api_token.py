"""One server token path entrance; notification reads never mint pairing authority."""
import hashlib
import json
import os
from pathlib import Path
import secrets
import stat

from runtime import Refused, assert_writable, material_root, write_json

REFERENCE = 'phone-token-path.json'


def _hold():
    raise Refused('PHONE_PUSH_TOKEN', 'The selected server token or its private path reference is unavailable or unsafe. Reconcile it with the running server; no alternate pairing was used.')


def _absolute(value):
    try:
        selected = Path(value).expanduser().absolute()
        if '..' in selected.parts or '\0' in str(selected) or len(str(selected)) > 8192:
            _hold()
        return selected
    except (TypeError, ValueError, OSError):
        _hold()


def _no_links(selected):
    try:
        if any(part.is_symlink() for part in (selected, *selected.parents)):
            _hold()
    except OSError:
        _hold()


def _bytes(selected, limit):
    _no_links(selected)
    fd = None
    try:
        fd = os.open(selected, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077 or info.st_size > limit:
            _hold()
        value = os.read(fd, limit + 1)
        if len(value) > limit:
            _hold()
        return value
    except OSError:
        _hold()
    finally:
        if fd is not None:
            os.close(fd)


def path(root, *, server=False):
    """Server startup retains its canonical default; delivery can reuse its bound custom path."""
    explicit = os.environ.get('CAREER_TOKEN_PATH')
    if explicit is not None:
        if not explicit:
            _hold()
        return _absolute(explicit)
    root = _absolute(material_root(root))
    reference = root / '.private' / REFERENCE
    if not server:
        _no_links(reference)
        if reference.exists():
            try:
                value = json.loads(_bytes(reference, 16384))
                if (not isinstance(value, dict) or set(value) != {'version', 'path'} or
                        type(value['version']) is not int or value['version'] != 1 or
                        not isinstance(value['path'], str) or not Path(value['path']).is_absolute()):
                    _hold()
                return _absolute(value['path'])
            except (ValueError, TypeError, OSError):
                _hold()
    return root / '.private/api_token'


def read(root, *, selected=None):
    """Read current bytes from the selected file, without creation, fallback or public exposure."""
    try:
        token = _bytes(_absolute(selected) if selected is not None else path(root), 4096).decode('utf-8').strip()
        if not token or any(character.isspace() for character in token):
            _hold()
        return token
    except UnicodeDecodeError:
        _hold()


def bind(root, actual_server_path, *, expected_token):
    """Only the authenticated server passes its own TOKEN_PATH and matched Handler.token."""
    selected = _absolute(actual_server_path)
    if ('CAREER_TOKEN_PATH' in os.environ and path(root) != selected or
            not isinstance(expected_token, str) or not expected_token or
            not secrets.compare_digest(read(root, selected=selected).encode(), expected_token.encode())):
        _hold()
    private = _absolute(material_root(root)) / '.private'
    reference = private / REFERENCE
    assert_writable(reference)
    _no_links(reference)
    try:
        if private.exists():
            info = private.stat()
            if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
                _hold()
        else:
            private.mkdir(mode=0o700)
        if reference.exists():
            _bytes(reference, 16384)
        write_json(reference, dict(version=1, path=str(selected)))
        for directory in (private, private.parent):
            fd = os.open(directory, os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
    except OSError:
        _hold()


def principal(root):
    return hashlib.sha256(read(root).encode()).hexdigest()
