if __package__:
    from . import environment
else:
    import environment
import json
import os
from pathlib import Path
import subprocess


CLI = Path(__file__).resolve().parents[1] / 'scripts/cq.py'


def test_search_defaults_to_every_provider_and_can_narrow(tmp_path):
    sessions = {
        '.claude/projects/project/claude-session.jsonl': [
            {'type': 'user', 'message': {'content': 'providerneedle'}}],
        '.codex/sessions/2026/12/02/rollout-codex-session.jsonl': [
            {'type': 'session_meta', 'payload': {'cwd': '/repo'}},
            {'type': 'event_msg', 'payload': {'type': 'user_message', 'message': 'providerneedle'}}],
        '.cursor/projects/project/agent-transcripts/cursor-session/transcript.jsonl': [
            {'role': 'user', 'message': {'content': 'providerneedle'}}],
    }
    for name, rows in sessions.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(''.join(json.dumps(row) + '\n' for row in rows))
    env = dict(os.environ, HOME=str(tmp_path), CQ_CACHE_DIR=str(tmp_path / 'index'))
    subprocess.run(['python3', str(CLI), 'index'], env=env, check=True, capture_output=True)
    def search(*extra):
        result = subprocess.run(['python3', str(CLI), 'search', 'providerneedle', '--json',
                                 '--include-self', *extra], env=env, check=True, capture_output=True, text=True)
        return {row['session_id'] for row in json.loads(result.stdout)}
    assert search() == {'claude-session', 'rollout-codex-session', 'cursor-session'}
    assert search('--provider', 'codex') == {'rollout-codex-session'}
