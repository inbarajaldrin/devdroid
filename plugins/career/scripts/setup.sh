#!/bin/sh
set -eu
umask 077
: "${CAREER_HOME:?Set CAREER_HOME to the career data home}"
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
CAREER_INTERPRETER=${CAREER_PYTHON:-python3}
"$CAREER_INTERPRETER" - "$ROOT" "$CAREER_HOME" <<'PY'
from pathlib import Path
import sys
code = Path(sys.argv[1]).resolve()
root = Path(sys.argv[2]).expanduser().absolute()
if any(path.is_symlink() for path in (root, *root.parents)):
    raise SystemExit('The data home must not traverse links.')
root = root.resolve()
if root == code or root.is_relative_to(code) or code.is_relative_to(root):
    raise SystemExit('Keep career data outside the installed plugin.')
for name in ('resume', 'answers', 'roles', 'mods/web', 'mods/phone', 'data/postings', 'data/questions', 'data/applications', '.private', '.venv'):
    path = root / name
    if any(parent.is_symlink() for parent in (path, *path.parents)):
        raise SystemExit('Data directories must not traverse links.')
PY
"$CAREER_INTERPRETER" "$ROOT/tools/runtime.py" --require-writer "$CAREER_HOME" >/dev/null
mkdir -p "$CAREER_HOME/resume" "$CAREER_HOME/answers" "$CAREER_HOME/roles" \
  "$CAREER_HOME/mods/web" "$CAREER_HOME/mods/phone" "$CAREER_HOME/data/postings" \
  "$CAREER_HOME/data/questions" "$CAREER_HOME/data/applications" "$CAREER_HOME/.private"
"$CAREER_INTERPRETER" -m venv "$CAREER_HOME/.venv"
"$CAREER_HOME/.venv/bin/python" -m pip install -r "$ROOT/requirements.txt"
npm ci --prefix "$ROOT/tools" --ignore-scripts --no-audit --no-fund
printf '%s\n' 'Dependencies installed from the plugin. Data directories are ready; review and explicitly apply onboarding choices. No services were started.'
