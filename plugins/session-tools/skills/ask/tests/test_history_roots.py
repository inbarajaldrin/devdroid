"""The suite must never fall through to either real history root."""
if __package__:
    from . import environment
else:
    import environment
import os


def test_suite_isolates_both_history_roots(tmp_path):
    assert os.environ['HOME'] == str(tmp_path)
    assert os.environ['CODEX_HOME'] == str(tmp_path / '.codex')
