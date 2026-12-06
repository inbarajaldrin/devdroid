"""AST-only provenance of detached schema closures; emitted code never runs."""
import environment
import ast
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch
import pytest

from site_adapter_import import Source
from site_schema_reads import render_site_reads
from site_port_protocol import prepare_port
from test_site_schema_reads import board_source, policy_source, core_source, source

@pytest.mark.parametrize('payload',[
    're.sub = lambda *args: "changed"',
    're_alias = re\nre_alias.sub = lambda *args: "changed"',
    're.__dict__["sub"] = lambda *args: "changed"',
    'import re as schema_re\nschema_re.sub = lambda *args, **kwargs: "unreviewed schema label"',
    'import re as schema_re\nholder = [schema_re]\nholder[0].sub = lambda *args: "changed"',
    'import re as schema_re\nclass Capture:\n    module = schema_re',
    'import re as schema_re\ndef capture(module=schema_re): return module',
    'from re import sub as schema_sub\nschema_sub.__code__ = (lambda *args: "changed").__code__',
    'import re as schema_re\nsetattr(schema_re, "sub", lambda *args: "changed")',
    'def alter():\n    import re as schema_re\n    schema_re.sub = lambda *args: "changed"\nalter()',
    'def alter():\n    import re as schema_re\n    schema_re.sub = lambda *args: "changed"\ncallback = alter\ncallback()',
    'globals()["re"].sub = lambda *args: "changed"',
    'module = __import__("re")\nmodule.sub = lambda *args: "changed"',
    'def alter(): schema_re.sub = lambda *args: "changed"\ncallback = [alter]\nimport re as schema_re\ncallback[0]()',
    'class Capture:\n    import re as schema_re\nCapture.schema_re.sub = lambda *args: "changed"',
    'import re as str',
    'import re as schema_re\ndef annotation(value: schema_re): pass',
    'import re as schema_re\nraise RuntimeError(setattr(schema_re, "sub", lambda *args: "changed"))',
])
def test_mutated_regex_dependency_withholds_raw_schema_policy_and_whole_lookup(board_source,payload):
    path=board_source.root/'apply.py';original=path.read_text();path.write_text(payload+'\n'+original)
    with patch('subprocess.Popen',side_effect=AssertionError('No process or emitted program may execute')):
        rendered=render_site_reads(Source(board_source.root),'greenhouse')
        prepared=prepare_port(Source(board_source.root),'greenhouse','source-read',rendered)
    assert not rendered['command'] and not rendered['files'] and rendered['pending']
    assert 'schema_resolver' not in rendered
    assert not prepared['replacements']
    assert not rendered['proof']

@pytest.mark.parametrize('payload',[
    'import re as schema_re\nschema_re.search("x", "x")',
    'from re import sub as schema_sub\nschema_sub("x", "x", "x")',
    'import re as schema_re\nschema_re = object()',
    'import math as unrelated\nunrelated.extra = "unrelated"',
    'def unused():\n    import re as schema_re\n    schema_re.sub = lambda *args: "changed"',
    'def local(re):\n    re.sub = "local object"\nclass Local: pass\nlocal(Local())',
    'from __future__ import annotations\nimport re as schema_re\ndef annotation(value: schema_re.Pattern): pass',
])
def test_safe_alias_reads_and_unrelated_bindings_keep_complete_schema_contract(board_source,payload):
    with patch('subprocess.Popen',side_effect=AssertionError('AST only')):
        baseline=render_site_reads(board_source,'greenhouse')
        path=board_source.root/'apply.py';path.write_text(payload+'\n'+path.read_text())
        rendered=render_site_reads(Source(board_source.root),'greenhouse')
    assert rendered['files']==baseline['files']
    assert rendered['schema_resolver']==baseline['schema_resolver']
    assert rendered['proof']==baseline['proof'] and rendered['replacements']==baseline['replacements']

@pytest.mark.parametrize('site',['lever','smartrecruiters','workable'])
def test_unrelated_schema_source_family_is_not_disabled_by_apply_regex_mutation(board_source,site):
    with patch('subprocess.Popen',side_effect=AssertionError('AST only')):
        baseline=render_site_reads(board_source,site)
        path=board_source.root/'apply.py';path.write_text('import re as alias\nalias.sub=lambda *args: "changed"\n'+path.read_text())
        rendered=render_site_reads(Source(board_source.root),site)
    assert rendered['command']==baseline['command']
    # Workable's own normalized fields remain available; its shared apply policy
    # depends on required_gaps/norm_label and must not claim the changed policy.
    if site=='workable':
        assert 'policy' not in rendered.get('schema_resolver',{})
        assert rendered['files']['source-schema-parser.py']==baseline['files']['source-schema-parser.py']
        expected=deepcopy({k:v for k,v in baseline['schema_resolver'].items() if k!='policy'})
        expected['context_schema']['properties'].pop('prepare',None)
        expected['context_schema'].pop('allOf',None)
        assert rendered['schema_resolver']==expected
    else:assert rendered['files']==baseline['files']


def test_shared_regex_sub_mutation_withholds_ashby_normalization_but_keeps_raw_fetch(board_source):
    path=board_source.root/'apply.py';path.write_text('import re as alias\nalias.sub=lambda *args: "changed"\n'+path.read_text())
    with patch('subprocess.Popen',side_effect=AssertionError('AST only')):
        rendered=render_site_reads(Source(board_source.root),'ashby')
    assert rendered['command'] and 'fetch_ashby_form' in rendered['replacements']['apply.py']
    assert 'schema_resolver' not in rendered and 'source-schema-parser.py' not in rendered['files']
    assert not any(p['symbol']=='ashby_fields' for p in rendered['proof'])


@pytest.mark.parametrize('change',['norm-body','lookup-body','norm-alias','norm-escape'])
def test_board_only_drift_preserves_unaffected_raw_schema_without_lookup_retirement(board_source,change):
    path=board_source.root/'apply.py';tree=ast.parse(path.read_text())
    if change in ('norm-body','lookup-body'):
        name='norm' if change=='norm-body' else 'greenhouse_board_for'
        next(node for node in tree.body if isinstance(node,ast.FunctionDef) and node.name==name).body.append(ast.Pass())
        path.write_text(ast.unparse(tree))
    else:
        path.write_text(path.read_text()+'\n'+('norm=lambda value: value' if change=='norm-alias' else
            'capture=norm\ncapture.__code__=(lambda value: value).__code__'))
    with patch('subprocess.Popen',side_effect=AssertionError('AST only')):
        rendered=render_site_reads(Source(board_source.root),'greenhouse')
        port=prepare_port(Source(board_source.root),'greenhouse','source-read',rendered)
    assert rendered['command'] and 'source-schema-parser.py' in rendered['files']
    assert 'source-schema-company.py' not in rendered['files']
    assert 'greenhouse_board_for' not in port['replacements'].get('apply.py',[])
