"""Compose the core DOM observations and guarded submission from shared helpers."""
import json
from pathlib import Path

from root_actions import root_source


def native_reader_source(path=None):
    source = Path(path or Path(__file__).with_name('form-page.js')).read_text().strip()
    if not source.endswith('()'):
        raise ValueError('The native reader must be an invoked function expression.')
    structured = Path(__file__).with_name('structured-page.js').read_text().strip()
    return source[:-2].replace('__DOM_ROOTS__', root_source()).replace('__STRUCTURED_FIELDS__', structured)


def submit_source(reader, approved, path=None):
    source = Path(path or Path(__file__).with_name('submit-page.js')).read_text()
    return (source.replace('__DOM_ROOTS__', root_source()).replace('__READER__', reader)
            .replace('__SAVED_FILE_GUARD__',Path(__file__).with_name('stored-file-guard.js').read_text().strip())
            .replace('__APPROVED__', json.dumps(approved, ensure_ascii=False)))
