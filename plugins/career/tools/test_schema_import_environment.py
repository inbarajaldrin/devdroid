"""Import-candidate metadata only; original/candidate/emitted code never runs."""
import environment
import ast
from contextlib import ExitStack
import importlib.machinery as machinery
import importlib.util
import marshal
from pathlib import Path
import struct
from unittest.mock import patch

import pytest

from site_adapter_import import Source
import site_answer_bindings
from site_helper_port import stdlib_shadowed
from site_schema_reads import render_site_reads
from site_port_protocol import prepare_port
from test_site_schema_reads import board_source, policy_source, core_source, source
from test_source_choice_data import fixture_source


@pytest.fixture
def choice_source(tmp_path):
    return Source(fixture_source(tmp_path/'choice-source'))


def candidate(path):
    path.parent.mkdir(parents=True,exist_ok=True)
    if path.suffix=='.pyc':
        code=compile('raise AssertionError("SHADOW_MUST_NOT_EXECUTE")\n','inert-shadow.py','exec')
        path.write_bytes(importlib.util.MAGIC_NUMBER+struct.pack('<III',0,0,0)+marshal.dumps(code))
    elif path.suffix=='.py':
        path.write_text('raise AssertionError("SHADOW_MUST_NOT_EXECUTE")\n')
    else:
        path.write_bytes(b'Inert extension placeholder. Loader selection only; never load.')


def no_execution():
    stack=ExitStack()
    for loader in (machinery.SourceFileLoader,machinery.SourcelessFileLoader,machinery.ExtensionFileLoader):
        stack.enter_context(patch.object(loader,'exec_module',side_effect=AssertionError('No candidate execution')))
        if hasattr(loader,'get_code'):
            stack.enter_context(patch.object(loader,'get_code',side_effect=AssertionError('No candidate code loading')))
    stack.enter_context(patch.object(machinery.ExtensionFileLoader,'create_module',side_effect=AssertionError('No extension loading')))
    stack.enter_context(patch('subprocess.Popen',side_effect=AssertionError('No source/emitted subprocess')))
    return stack


RELATIVE=[name+suffix for suffix in machinery.all_suffixes() for name in ('re','re/__init__')]

@pytest.mark.parametrize('relative',RELATIVE)
def test_schema_and_choice_share_all_importable_candidate_refusals(board_source,choice_source,relative):
    for original in (board_source,choice_source):
        path=original.root/relative;candidate(path)
        with no_execution():
            selected=machinery.PathFinder.find_spec('re',[str(original.root)])
            assert selected is not None and Path(selected.origin)==path
            assert isinstance(selected.loader,(machinery.SourceFileLoader,machinery.SourcelessFileLoader,machinery.ExtensionFileLoader))
            assert stdlib_shadowed(original.root,ast.parse('import re as alias'))
    with no_execution():
        rendered=render_site_reads(board_source,'greenhouse')
        prepared=prepare_port(board_source,'greenhouse','source-read',rendered)
        assert not rendered['command'] and not rendered['files'] and rendered['pending']
        assert 'schema_resolver' not in rendered and not prepared['replacements'] and not prepared['proof']
        assert site_answer_bindings._choice_binding(choice_source) is None


@pytest.mark.parametrize('relative',['re.py','re.pyc','re/__init__.py','re/__init__.pyc'])
def test_import_candidate_links_are_withheld_without_following_loader_code(board_source,choice_source,tmp_path,relative):
    target=tmp_path/('inert-target'+Path(relative).suffix);candidate(target)
    for original in (board_source,choice_source):
        path=original.root/relative;path.parent.mkdir(parents=True,exist_ok=True);path.symlink_to(target)
        with no_execution():
            selected=machinery.PathFinder.find_spec('re',[str(original.root)])
            assert selected is not None and Path(selected.origin)==path
            assert stdlib_shadowed(original.root,ast.parse('from re import sub as alias'))
    with no_execution():
        assert render_site_reads(board_source,'greenhouse')['command'] is None
        assert site_answer_bindings._choice_binding(choice_source) is None


def test_dangling_candidate_link_keeps_existing_conservative_choice_rule(board_source,choice_source):
    for original in (board_source,choice_source):
        (original.root/'re.pyc').symlink_to('missing-target.pyc')
        with no_execution():assert stdlib_shadowed(original.root,ast.parse('import re'))
    with no_execution():
        assert not render_site_reads(board_source,'greenhouse')['files']
        assert site_answer_bindings._choice_binding(choice_source) is None


@pytest.mark.parametrize('relative',['re.pyi','unrelated.pyc'])
def test_nonimportable_or_unrelated_files_preserve_both_pristine_contracts(board_source,choice_source,relative):
    with no_execution():
        baseline=render_site_reads(board_source,'greenhouse')
        choice=site_answer_bindings._choice_binding(choice_source)
    assert choice is not None
    for original in (board_source,choice_source):candidate(original.root/relative)
    with no_execution():
        assert render_site_reads(board_source,'greenhouse')==baseline
        assert site_answer_bindings._choice_binding(choice_source)==choice


def test_both_callers_use_the_same_checker(board_source,choice_source,monkeypatch):
    import site_helper_port
    import site_schema_reads
    calls=[];original=site_helper_port.stdlib_shadowed
    def observed(root,tree,**kwargs):
        calls.append(Path(root));return original(root,tree,**kwargs)
    monkeypatch.setattr(site_helper_port,'stdlib_shadowed',observed)
    monkeypatch.setattr(site_schema_reads,'stdlib_shadowed',observed)
    with no_execution():
        assert render_site_reads(board_source,'greenhouse')['command']
        assert site_answer_bindings._choice_binding(choice_source)
    assert board_source.root in calls and choice_source.root in calls
