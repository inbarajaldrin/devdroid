"""Exact material helpers through isolated Python and actual public OpenCLI."""
if __package__:
    from . import environment
else:
    import environment

import ast
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from runtime import CODE, Refused, write_json
from site_adapter_import import Source
from site_adapters import OPENCLI_VERSION, SiteAdapters
from site_material_bindings import OPERATIONS, render_material_bindings
from test_site_public_search import public_runtime


FIXTURES = Path(__file__).with_name('fixtures') / 'site-material-bindings'
CURRENT = dict(title='Research Engineer', company='Example & Sons', start='2024-03', end=None,
    current=True, dates='March 2024 - Present', source='cv/common/exp-current.tex',
    description='Fixture Project\n- Built exact tooling, 17% faster.\n- Retained human wording.\nFirst subproject:\n- Shipped a unit.\n- Still exact.')
EARLY = dict(title='Engineering Intern', company='Fixture Company', start='2021-01', end='2022-02',
    current=False, dates='January 2021 - February 2022', source='cv/common/exp-early.tex', description='- Designed a fixture.')
UNKNOWN = dict(title='Undated Role', company='Another Employer', start=None, end=None, current=True,
    dates='Oddmonth 2032 - now', source='cv/common/exp-unknown.tex', description='- Kept without invented dates.')
INPUTS = ['cv/common/exp-early.tex', 'cv/common/exp-current.tex', 'cv/common/exp-unknown.tex',
          'cv/common/skills-1p.tex', 'cv/common/exp-early.tex']
SKILLS = ['Python', 'C++', 'SQL', 'Planning (A, B)', 'R&D', 'Rust', 'ROS 2', 'Gazebo', 'Docker', 'Git', 'Linux']


@pytest.fixture
def source(tmp_path):
    root = tmp_path / 'originals'; root.mkdir()
    shutil.copyfile(FIXTURES / 'apply_workday.py', root / 'apply_workday.py')
    return Source(root)


@pytest.fixture
def snapshot():
    return json.loads((FIXTURES / 'snapshot.json').read_text())


@pytest.fixture
def staged(source, tmp_path):
    rendered = render_material_bindings(source, 'workday')
    assert rendered['command'] and not rendered['pending'], rendered
    clis = tmp_path / 'adapters with spaces'
    layer = clis / 'workday'; layer.mkdir(parents=True)
    for relative, text in rendered['files'].items():
        (layer / relative).write_text(text)
    write_json(layer / 'career.json', dict(version=1, opencli=OPENCLI_VERSION, site='workday',
        platform=dict(version=1), companies={'material-bindings':dict(version=1, commands={'detail':rendered['command']})}))
    cwd = tmp_path / 'host'; cwd.mkdir()
    preload = tmp_path / 'no-network.mjs'
    preload.write_text("globalThis.fetch=async()=>{throw Error('MATERIAL_DATA_MUST_NOT_FETCH');};\n")
    return clis, layer, rendered, cwd, preload


def public_call(staged, helper, snapshot, arguments=None, *, raw_context=None):
    clis, _, _, cwd, preload = staged
    return subprocess.run(['node', '--import', str(preload), str(CODE / 'tools/site-adapter-public.mjs'),
        str(CODE.parent / 'sign-in/scripts/sign-in.mjs'), str(clis), 'workday', 'material-data',
        '--helper', helper, '--context', json.dumps(snapshot) if raw_context is None else raw_context,
        '--input', json.dumps({} if arguments is None else arguments)],
        cwd=cwd, capture_output=True, text=True, timeout=15)


def data(staged, helper, snapshot, arguments=None):
    reply = public_call(staged, helper, snapshot, arguments)
    assert reply.returncode == 0, reply.stderr or reply.stdout
    return json.loads(reply.stdout)['data']


def context_refusal(staged, helper, snapshot, arguments=None):
    reply = public_call(staged, helper, snapshot, arguments)
    assert reply.returncode != 0 and not reply.stdout
    result = json.loads(reply.stderr)
    assert result['code'] == 'ADAPTER_CONTEXT_REQUIRED', result


def test_original_function_asts_and_receipts_are_exact_and_initializers_never_enter_the_port(source, staged):
    _, layer, rendered, _, _ = staged
    before = ast.dump(source.module('apply_workday')['tree'], include_attributes=True)
    generated = ast.parse((layer / 'material-data.py').read_text())
    functions = {node.name:node for node in generated.body if isinstance(node, ast.FunctionDef)}
    assert set(rendered['replacements']['apply_workday.py']) == set(OPERATIONS)
    for proof in rendered['proof']:
        original = next(node for node in source.module('apply_workday')['tree'].body
                        if isinstance(node, ast.FunctionDef) and node.name == proof['symbol'])
        assert ast.unparse(original) == ast.unparse(functions[original.name])
        assert proof['source_sha256'] == hashlib.sha256(ast.unparse(original).encode()).hexdigest()
        assert proof['status'] == 'verified' and proof['proof']
    assert before == ast.dump(source.module('apply_workday')['tree'], include_attributes=True)
    imports = [ast.unparse(node) for node in ast.walk(generated) if isinstance(node, (ast.Import, ast.ImportFrom))]
    assert imports == ['from __future__ import annotations', 'import json', 'import re', 'import sys']
    assert all('MATERIAL_ORIGINAL_MUST_NOT_EXECUTE' not in text for text in rendered['files'].values())
    assert rendered['source_modules'] == ['apply_workday.py']
    assert not rendered['command'].get('public_core') and not rendered['command']['browser']
    assert rendered['command']['transport'] == 'public' and rendered['context_schema']['required'] == ['profile', 'material']
    compile(rendered['files']['material-data.py'], 'material-data.py', 'exec')


@pytest.mark.parametrize('helper', OPERATIONS)
def test_material_helpers_through_public_opencli(staged, snapshot, public_runtime, helper):
    original = deepcopy(snapshot)
    arguments = {'path':'cv/common/../common/exp-current.tex'} if helper == 'parse_exp_tex' else {'job':CURRENT} if helper == 'prefer_profile_description' else {}
    result = data(staged, helper, snapshot, arguments)
    if helper == 'parse_exp_tex': assert result == CURRENT
    elif helper == 'cv_inputs': assert result == INPUTS
    elif helper == 'skills_from_tex': assert result == SKILLS
    elif helper == 'prefer_profile_description':
        assert result == dict(CURRENT, description='', description_source='profile: work_history (left empty)')
    else:
        expected_current = dict(CURRENT, description='', description_source='profile: work_history (left empty)')
        expected_early = dict(EARLY, description='Profile wording.\nKeep this line.', description_source='profile: work_history')
        assert result == [expected_current, expected_early, expected_early, UNKNOWN]
    assert snapshot == original and not (public_runtime / 'accounts.json').exists()


def test_material_variant_is_actual_public_detail(staged, snapshot, public_runtime):
    clis, _, _, cwd, preload = staged
    calls = []
    def runner(argv, **kwargs):
        calls.append(argv)
        result = subprocess.run([argv[0], '--import', str(preload), *argv[1:]], cwd=cwd, capture_output=True, text=True, timeout=15)
        assert result.returncode == 0, result.stderr
        return result.stdout
    api = SiteAdapters(clis, runner=runner)
    knowledge = api.describe('workday', company='material-bindings')
    assert not knowledge['registration_needs']
    assert knowledge['commands']['detail']['name'] == 'material-data'
    result = api.invoke('workday', 'detail', ['--helper', 'skills_from_tex', '--context', json.dumps(snapshot), '--input', '{}'], company='material-bindings')
    assert result['result']['data'] == SKILLS and len(calls) == 1
    assert 'site-adapter-public.mjs' in calls[0][1] and '--public-core' not in calls[0]
    assert not (public_runtime / 'accounts.json').exists()


def test_original_source_can_disappear_and_host_files_never_complete_the_memory_inventory(source, staged, snapshot, public_runtime):
    _, layer, _, cwd, _ = staged
    shutil.rmtree(source.root)
    (cwd / 'cv/common').mkdir(parents=True)
    (cwd / 'cv/flavors').mkdir(parents=True)
    (cwd / 'cv/common/exp-missing.tex').write_text('Host-only text must not become material evidence.')
    (cwd / 'cv/flavors/driver.tex').write_text('HOST DRIVER MUST NOT BE READ')
    (layer / 'json.py').write_text('raise AssertionError("ADAPTER_LOCAL_JSON_MUST_NOT_IMPORT")\n')
    assert data(staged, 'cv_inputs', snapshot) == INPUTS
    assert data(staged, 'parse_exp_tex', snapshot, {'path':'cv/common/exp-current.tex'}) == CURRENT
    missing = deepcopy(snapshot); del missing['material']['texts']['cv/flavors/driver.tex']
    context_refusal(staged, 'work_history', missing, {'paths':[]})
    assert not (public_runtime / 'accounts.json').exists()


def test_explicit_paths_do_not_remove_work_history_default_driver_lookup(staged, snapshot, public_runtime):
    snapshot['material'].pop('driver')
    context_refusal(staged, 'work_history', snapshot, {'paths':[]})
    context_refusal(staged, 'work_history', snapshot, {'paths':['cv/common/exp-current.tex'], 'profile':None})
    # Supplying a known empty driver keeps the original lookup and permits an
    # explicitly empty path selection, rather than trimming that lookup away.
    snapshot['material']['driver'] = 'cv/empty.tex'; snapshot['material']['texts']['cv/empty.tex'] = ''
    assert data(staged, 'work_history', snapshot, {'paths':[]}) == []


def test_skills_defaults_are_lazy_and_preserve_both_source_fallback_branches(staged, snapshot, public_runtime):
    assert 'skills' not in snapshot['material']
    assert data(staged, 'skills_from_tex', snapshot) == SKILLS
    snapshot['material']['texts']['cv/flavors/driver.tex'] = '\\input{../common/exp-current}\n'
    context_refusal(staged, 'skills_from_tex', snapshot)
    snapshot['material']['skills'] = 'cv/common/skills-core.tex'
    assert data(staged, 'skills_from_tex', snapshot) == ['Ansible', 'Shell', 'Python']
    snapshot['material'].pop('driver'); snapshot['material'].pop('skills')
    assert data(staged, 'skills_from_tex', snapshot, {'path':'cv/common/skills-core.tex'}) == ['Ansible', 'Shell', 'Python']


def test_explicit_driver_and_profile_kwargs_preserve_the_original_overrides(staged, snapshot, public_runtime):
    snapshot['material'].pop('driver')
    assert data(staged, 'cv_inputs', snapshot, {'driver':'cv/flavors/driver.tex'}) == INPUTS
    result = data(staged, 'prefer_profile_description', snapshot, {'job':CURRENT, 'profile':None})
    assert result == CURRENT
    result = data(staged, 'prefer_profile_description', snapshot, {'job':CURRENT,
        'profile':{'work_history':[{'cv_source':'another/place/exp-current.tex', 'description':'  Line one\nLine two  '}]}})
    assert result == dict(CURRENT, description='Line one\nLine two', description_source='profile: work_history')


def test_cv_inputs_keep_comment_rules_order_suffix_replacement_and_duplicates(staged, snapshot, public_runtime):
    snapshot['material']['texts']['cv/flavors/driver.tex'] = r'''% \input{../common/exp-current}
\input{../common/exp-early.old} % \input{../common/exp-current}
\% literal percent \input{../common/exp-current.tex}
\input{../common/exp-early}
'''
    assert data(staged, 'cv_inputs', snapshot) == ['cv/common/exp-early.tex', 'cv/common/exp-current.tex', 'cv/common/exp-early.tex']


@pytest.mark.parametrize('change', ['profile', 'material', 'texts', 'complete', 'driver-text', 'driver-key'])
def test_missing_snapshot_context_never_reads_disk_or_invents_defaults(staged, snapshot, public_runtime, change):
    if change in ('profile', 'material'): snapshot.pop(change)
    elif change in ('texts', 'complete'): snapshot['material'].pop(change)
    elif change == 'driver-text': snapshot['material']['texts'].pop('cv/flavors/driver.tex')
    else: snapshot['material'].pop('driver')
    context_refusal(staged, 'work_history', snapshot)


@pytest.mark.parametrize('path', ['/etc/passwd', '../secret.tex', 'cv/../../secret.tex', 'C:/secret.tex', '..\\secret.tex', '\\\\host\\share'])
def test_absolute_or_root_escaping_memory_paths_are_refused(staged, snapshot, public_runtime, path):
    context_refusal(staged, 'parse_exp_tex', snapshot, {'path':path})


@pytest.mark.parametrize('key', ['/absolute.tex', '../outside.tex', 'cv/../noncanonical.tex'])
def test_inventory_keys_must_be_canonical_and_complete(staged, snapshot, public_runtime, key):
    snapshot['material']['texts'][key] = 'No host material may be introduced here.'
    context_refusal(staged, 'cv_inputs', snapshot)


def test_driver_reference_cannot_escape_the_declared_logical_root(staged, snapshot, public_runtime):
    snapshot['material']['texts']['cv/flavors/driver.tex'] = '\\input{../../../outside}\n'
    context_refusal(staged, 'cv_inputs', snapshot)


def test_malformed_latex_refuses_without_fabricating_material_data(staged, snapshot, public_runtime):
    snapshot['material']['texts']['cv/common/invalid.tex'] = 'No experience entry here.'
    reply = public_call(staged, 'parse_exp_tex', snapshot, {'path':'cv/common/invalid.tex'})
    assert reply.returncode != 0 and json.loads(reply.stderr)['code'] == 'ADAPTER_MATERIAL_FAILED'
    context_refusal(staged, 'parse_exp_tex', snapshot, {'path':'cv/common/not-supplied.tex'})


@pytest.mark.parametrize('symbol', [*OPERATIONS, 'latex_text', 'parse_month_year', 'MONTHS'])
def test_changed_source_helpers_or_month_data_retire_no_symbols(source, symbol):
    path = source.root / 'apply_workday.py'
    tree = ast.parse(path.read_text())
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == symbol:
            node.body = [ast.Return(value=ast.Constant(value=None))]
        elif symbol == 'MONTHS' and isinstance(node, ast.Assign):
            node.value = ast.Dict(keys=[], values=[])
    path.write_text(ast.unparse(tree)+'\n')
    result = render_material_bindings(Source(source.root), 'workday')
    assert result['pending'] and not result['command']
    assert not result['files'] and not result['proof'] and not result['replacements']


def test_month_mutation_and_redefined_helpers_are_pending(source):
    path = source.root / 'apply_workday.py'; text = path.read_text()
    path.write_text(text+'\nMONTHS.update({"other":13})\n')
    assert render_material_bindings(Source(source.root), 'workday')['pending']
    path.write_text(text+'\ndef cv_inputs(driver=None): return []\n')
    assert render_material_bindings(Source(source.root), 'workday')['pending']


def test_unknown_site_and_changed_source_bytes_remain_explicit(source):
    unknown = render_material_bindings(source, 'other')
    assert unknown['command'] is None and not unknown['files'] and not unknown['pending']
    path = source.root / 'apply_workday.py'; digest = hashlib.sha256(path.read_bytes()).hexdigest()
    path.write_text(path.read_text()+'\n# changed bytes\n')
    with pytest.raises(Refused) as error:
        render_material_bindings(Source(source.root, {'apply_workday.py':digest}), 'workday')
    assert error.value.code == 'ADAPTER_SOURCE_CHANGED'
