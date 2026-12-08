"""Codex app-server transport and turn observation."""
import os
from session_reopen import SESSION_MARKERS


def subprocess_env():
    """Codex processes must not inherit the launching caller's identity or routes."""
    return {key: value for key, value in os.environ.items()
            if not key.startswith('CLAUDE_CODE_') and key not in SESSION_MARKERS}
