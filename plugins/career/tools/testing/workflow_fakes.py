"""Strict browser fakes and workspace helpers for workflow tests."""
import copy
import json
from pathlib import Path
import pytest
import yaml
import questions
from runtime import Refused, read_json, write_json
from test_workflow import Agents, Browser, Text, MATERIAL, ready, seed, system
from workflow import Workflow
from integrations import run as dependency_run

def paths(w):
    return questions.Paths(questions=w.root/'data/questions', postings=w.root/'data/postings',
                           profile=w.root/'profile.yml', applications=w.root/'data/applications')


def profile_answer(w, label, value):
    profile = yaml.safe_load((w.root/'profile.yml').read_text())
    profile.setdefault('standard_answers', {})[label] = value
    (w.root/'profile.yml').write_text(yaml.safe_dump(profile))


class StrictBrowser(Browser):
    def __init__(self):
        super().__init__()
        self.alive = False
        self.fail_open = False
        self.fail_fill = False

    def open(self, url, account, site, handle):
        if self.fail_open:
            raise Refused('OPEN_FAILED', 'The fake bridge could not open a tab.')
        self.alive = True
        return super().open(url, account, site, handle)

    def bind(self, handle):
        if not self.alive or getattr(self, 'handle', None) != handle:
            raise Refused('TAB_MISSING', 'The fake tab does not exist.')

    def read(self):
        if not self.alive:
            raise Refused('TAB_MISSING', 'The fake tab was lost.')
        return super().read()

    def fill(self, name, value, kind):
        if self.fail_fill:
            self.alive = False
            raise Refused('TAB_MISSING', 'A reboot interrupted this fill.')
        return super().fill(name, value, kind)

    def close(self):
        if not self.alive:
            raise Refused('TAB_MISSING', 'There is no fake tab to close.')
        super().close()
        self.alive = False


class ChoiceBrowser(Browser):
    def fill(self, name, value, kind):
        field = next(f for f in self.fields if f['name'] == name)
        if field.get('options') and value not in field['options']:
            raise Refused('CHOICE_REJECTED', 'This control does not accept an unmatched option.')
        return super().fill(name, value, kind)

