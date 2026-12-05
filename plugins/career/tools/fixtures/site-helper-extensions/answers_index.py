raise RuntimeError('ORIGINAL_FIXTURE_MUST_NOT_EXECUTE')
from pathlib import Path


def short_answers(ctx):
    return Path(ctx['file']).read_text()
