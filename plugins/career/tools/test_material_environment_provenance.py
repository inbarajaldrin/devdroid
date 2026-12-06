"""Visible dependency environments only; no original/candidate code executes."""
import environment
import ast
from contextlib import ExitStack
import hashlib
import importlib.machinery as machinery
import json
import os
from pathlib import Path
import shutil
import sys
from unittest.mock import patch

import pytest

from site_adapter_import import Source
from site_answer_bindings import _module_binding, render_answer_bindings
from site_helper_port import canonical_environment_bound, _import_paths, _imports
from site_material_policy import render_material_policy
from site_port_protocol import prepare_port
from site_schema_reads import _fingerprint, render_site_reads
from test_site_companies import public_runtime

# Python 3.14 loads its trusted unparser lazily. Initialize it before loader
# prohibitions so the guard below measures source/candidate behavior only.
ast.unparse(ast.Constant(None))

FIXTURE=Path(__file__).parent/'fixtures/site-material-policy'


def no_execution():
    stack=ExitStack()
    stack.enter_context(patch('subprocess.Popen',side_effect=AssertionError('No process')))
    stack.enter_context(patch('builtins.exec',side_effect=AssertionError('No eval/execution')))
    for loader in (machinery.SourceFileLoader,machinery.SourcelessFileLoader,machinery.ExtensionFileLoader):
        for name in ('get_code','create_module','exec_module'):
            stack.enter_context(patch.object(loader,name,side_effect=AssertionError('No candidate loader')))
    return stack


@pytest.fixture
def source(tmp_path):
    root=tmp_path/'source';shutil.copytree(FIXTURE/'stage',root)
    return root


@pytest.mark.parametrize('payload',[
    'import re as alias\nalias.sub=lambda *a,**k: "changed"',
    'from re import sub as alias\nalias.__code__=(lambda *a: "changed").__code__',
    'import builtins as alias\nalias.str=lambda *a:"changed"',
    'import re as alias\ndel alias.sub',
    'from pathlib import Path as alias\nalias.is_file=lambda p: False',
    'import pathlib as alias\nalias.Path.resolve=lambda p:p',
    'import pathlib as alias\nalias.PurePath.name=property(lambda p:"changed")',
    'import shutil as alias\nalias.copy2=lambda *a:None',
    'from shutil import copy2 as alias\nalias.__defaults__=(False,)',
    'import datetime as alias\nalias.datetime=lambda *a:None',
    'from datetime import datetime as alias\nholder=[alias]\nholder[0].now=None',
    'from pathlib import Path as alias\ndef capture(value=alias):pass',
    'from pathlib import Path as alias\ndef capture(value:alias):pass',
    'def capture(value:Path):pass',
    'from pathlib import Path as alias\nholder={"class":alias}',
    'def alter():\n import pathlib as alias\n alias.Path.is_file=lambda p:False\nalter()',
    'def alter():\n import shutil as alias\n alias.copy2=None\ncallback=[alter]\ncallback[0]()',
    'def alter():\n import datetime as alias\n alias.datetime=None\ncallback=alter\ncallback()',
    'class Capture:\n import pathlib as alias\nCapture.alias.Path.resolve=None',
    'from pathlib import Path as alias\ngetattr(alias,"__dict__")',
    'holder=SUBMIT_KINDS\nholder["resume"]="changed"',
    'def arbitrary():pass\narbitrary.__globals__["re"].sub=None',
    'from opaque_module import arbitrary\narbitrary.__code__=None',
    'from opaque_module import arbitrary\narbitrary.attribute=None',
    'class arbitrary:\n pass\narbitrary.__code__=None',
])
def test_alias_mutations_and_opaque_initializers_withhold_optional_capabilities(source,payload):
    path=source/'apply.py';path.write_text(path.read_text()+'\n'+payload+'\n')
    with no_execution():rendered=render_material_policy(Source(source))
    assert not rendered.get('material_stage_plan')
    # A stage-only change may keep independently proved selection. Shared re /
    # Path changes must withhold both, with no fabricated replacement evidence.
    if 'shutil' not in payload and 'datetime' not in payload:
        assert not rendered.get('material_resolver')
    assert rendered['replacements']=={}


CANDIDATES=[(name,path) for name in ('re','pathlib','shutil','datetime')
            for suffix in machinery.all_suffixes() for path in (name+suffix,name+'/__init__'+suffix)]
@pytest.mark.parametrize('name,relative',CANDIDATES)
def test_every_importable_candidate_is_checked_without_loading(source,name,relative):
    path=source/relative;path.parent.mkdir(parents=True,exist_ok=True)
    path.write_bytes(b'INERT_NEVER_LOAD')
    with no_execution():
        selected=machinery.PathFinder.find_spec(name,[str(source)])
        assert selected is not None and Path(selected.origin)==path
        rendered=render_material_policy(Source(source))
    assert not rendered.get('material_resolver') and not rendered.get('material_stage_plan')
    assert not rendered['proof']


@pytest.mark.parametrize('relative',['re.py','pathlib.pyc','shutil/__init__.py','datetime/__init__.pyc'])
@pytest.mark.parametrize('dangling',[False,True])
def test_candidate_links_are_metadata_not_traversed_or_loaded(source,tmp_path,relative,dangling):
    path=source/relative;path.parent.mkdir(parents=True,exist_ok=True)
    target=tmp_path/'unloaded';
    if not dangling:target.write_bytes(b'NEVER_LOAD')
    path.symlink_to(target)
    with no_execution():rendered=render_material_policy(Source(source))
    assert not rendered.get('material_resolver') and not rendered.get('material_stage_plan')


@pytest.mark.parametrize('root',[FIXTURE,FIXTURE/'stage'])
def test_validated_naming_literals_survive_full_environment_fallback(root,tmp_path,monkeypatch):
    import site_material_policy
    source=tmp_path/'source';shutil.copytree(root,source)
    tree=ast.parse((source/'apply.py').read_text())
    person='Changed Person / Explicit Data'
    kinds={'resume':'Changed CV','portfolio':'Changed Work','cover_letter':'Changed Letter','custom':'Custom'}
    for node in tree.body:
        if isinstance(node,ast.Assign) and any(isinstance(t,ast.Name) and t.id in ('SUBMIT_PERSON','SUBMIT_KINDS') for t in node.targets):
            key=node.targets[0].id;node.value=ast.parse(repr(person if key=='SUBMIT_PERSON' else kinds),mode='eval').body
    (source/'apply.py').write_text(ast.unparse(tree))
    monkeypatch.setattr(site_material_policy,'canonical_environment_bound',lambda *a,**kw:False)
    with no_execution():rendered=render_material_policy(Source(source))
    assert rendered['material_resolver']['operations']==['resume','portfolio']
    readset=json.loads(rendered['files']['material-readset.json'])
    assert readset['naming']=={'person':person,'kinds':kinds}
    assert 'SUBMIT_PERSON = '+repr(person) in rendered['files']['material-policy.py']
    if root.name=='stage':assert rendered.get('material_stage_plan')


@pytest.mark.parametrize('payload',[
    'ROOTS={"new":"root"}', 'def unknown():return 1',
    'def f(value=object()):pass', '@object\ndef unknown():pass',
    'HERE=Path("different")', 'import re as another_alias',
])
def test_full_environment_fallback_does_not_normalize_other_source(source,payload,monkeypatch):
    import site_material_policy
    path=source/'apply.py';path.write_text(path.read_text()+'\n'+payload+'\n')
    monkeypatch.setattr(site_material_policy,'canonical_environment_bound',lambda *a,**kw:False)
    with no_execution():rendered=render_material_policy(Source(source))
    assert not rendered.get('material_resolver') and not rendered.get('material_stage_plan')


def test_ast_view_is_only_admission_and_never_changes_raw_shadow_or_evidence(source):
    model=Source(source);tree=model.module('apply')['tree'];view=ast.Module(body=[],type_ignores=[])
    admitted={'apply':{_fingerprint(view)}}
    with no_execution():
        assert _module_binding(model,admitted) is None
        result=_module_binding(model,admitted,ast_views={'apply':view})
    assert result[0]['syntax_sha256']==_fingerprint(tree)
    assert result[0]['source_module_sha256']==hashlib.sha256((source/'apply.py').read_bytes()).hexdigest()
    (source/'re.pyc').symlink_to('missing')
    with no_execution():assert _module_binding(model,admitted,ast_views={'apply':view}) is None


def test_cached_source_tree_cannot_admit_changed_raw_initializer(source):
    model=Source(source);model.module('apply')
    path=source/'apply.py';path.write_text(path.read_text()+'\nimport re as alias\nalias.sub=None\n')
    with no_execution():rendered=render_material_policy(model)
    assert not rendered.get('material_resolver') and not rendered.get('material_stage_plan')


def test_literal_container_alias_cannot_change_naming_data_after_recognition(source):
    path=source/'apply.py';tree=ast.parse(path.read_text())
    binding=next(node for node in tree.body if isinstance(node,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='SUBMIT_KINDS' for t in node.targets))
    binding.targets.append(ast.Name(id='shared_names',ctx=ast.Store()))
    path.write_text(ast.unparse(tree)+'\nshared_names["resume"]="Changed"\n')
    with no_execution():rendered=render_material_policy(Source(source))
    assert not rendered.get('material_resolver') and not rendered.get('material_stage_plan')


@pytest.mark.parametrize('change',['deleted','external-link'])
def test_raw_module_drift_cannot_redirect_the_cached_source_read(source,tmp_path,monkeypatch,change):
    model=Source(source);model.module('apply')
    path=source/'apply.py';path.unlink()
    outside=tmp_path/'not-admitted.py';outside.write_text('raise AssertionError("NEVER_READ_OR_RUN")')
    if change=='external-link':path.symlink_to(outside)
    original=Path.read_bytes
    def read(file):
        assert file!=outside,'The path guard must reject this before reading target bytes'
        return original(file)
    monkeypatch.setattr(Path,'read_bytes',read)
    with no_execution():rendered=render_material_policy(model)
    assert not rendered.get('material_resolver') and not rendered.get('material_stage_plan')


def test_metadata_import_canonicalization_never_widens_pure_import_permission():
    for statement in ('from pathlib import Path as P','import shutil as S','from re import _compile as C'):
        node=ast.parse(statement).body[0]
        assert not _imports(node) and not _import_paths(node)
        assert _import_paths(node,canonical=True)


@pytest.mark.parametrize('view',[{'apply':{}},{'apply':'token'}, {'apply':lambda:None}])
def test_admission_views_are_ast_data_not_callbacks_or_tokens(source,view):
    with no_execution(),pytest.raises(TypeError):_module_binding(Source(source),{},ast_views=view)


def test_pristine_cached_outputs_and_prepared_ports_match_exact_baseline(public_runtime):
    selected=os.environ.get('CAREER_MATERIAL_REVIEW_CACHE')
    if not selected:pytest.skip('Select the existing code-only cache; never audit or execute originals')
    root=Path(selected);baseline=json.loads((FIXTURE/'environment-baseline.json').read_text())
    snapshot=root/'snapshot.json'
    assert hashlib.sha256(snapshot.read_bytes()).hexdigest()==baseline['snapshot_sha256']
    expected={row['path']:row['sha256'] for row in json.loads(snapshot.read_text())['source']['files']}
    source=Source(root/'tools',expected=expected)
    version=f'{sys.version_info.major}.{sys.version_info.minor}'
    assert version in baseline['runtimes']
    def digest(value):return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    for site,hashes in baseline['runtimes'][version].items():
        rendered=render_material_policy(source) if site=='application-routing' else render_site_reads(source,site)
        prepared=prepare_port(source,site,'material-policy' if site=='application-routing' else 'source-read',rendered)
        assert {'rendered':digest(rendered),'prepared':digest(prepared)}==hashes,site
    for site,hashes in baseline['answer_runtimes'][version].items():
        answer_source=Source(root/'tools',expected=expected)
        rendered=render_answer_bindings(answer_source,site)
        prepared=prepare_port(answer_source,site,'answer-bindings',rendered)
        assert {'rendered':digest(rendered),'prepared':digest(prepared)}==hashes,site
    assert expected=={name:hashlib.sha256((root/'tools'/name).read_bytes()).hexdigest() for name in expected}
