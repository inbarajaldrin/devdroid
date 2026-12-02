"""Distribution contracts: synthetic dependencies and workspace data."""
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

def test_distributable_contains_no_unpublished_lineage_or_stale_branding():
    root=Path(__file__).parent.parent
    needle=('ha'+'rness').encode()
    hits=[]
    for path in root.rglob('*'):
        if not path.is_file() or any(part in ('node_modules','__pycache__','.pytest_cache') for part in path.parts): continue
        if needle in str(path.relative_to(root)).encode().lower()+path.read_bytes().lower(): hits.append(str(path.relative_to(root)))
    assert not hits, hits


def test_plugin_has_its_own_license_and_manifest_license():
    root=Path(__file__).parent.parent
    assert (root/'LICENSE').is_file()
    assert 'Apache License' in (root/'LICENSE').read_text()
    manifest=read_json(root/'.claude-plugin/plugin.json')
    assert manifest['license'] == 'Apache-2.0' and manifest.get('author')

