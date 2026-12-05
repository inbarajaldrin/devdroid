"""Byte-only code snapshots exclude records and never import original tools."""
import environment
import hashlib
from pathlib import Path

import pytest

from runtime import Refused
import site_adapter_import
from site_adapter_import import snapshot_import_source
from test_site_companies import public_runtime


@pytest.fixture
def source(tmp_path):
    root=tmp_path/'original-tools';root.mkdir()
    (root/'apply_fixture.py').write_text("raise AssertionError('ORIGINAL_PYTHON_MUST_NOT_EXECUTE')\nimport helper\n")
    (root/'helper.py').write_text("raise AssertionError('ORIGINAL_DEPENDENCY_MUST_NOT_EXECUTE')\nVALUE='source data'\n")
    (root/'session.py').write_text('import helper\n')
    (root/'unused.py').write_text('UNUSED=True\n')
    (root/'records').mkdir();(root/'records/private.json').write_text('{"not":"tool code"}')
    js=root/'opencli_adapters/fixture';js.mkdir(parents=True)
    (js/'search.js').write_text("import './runtime.mjs'; throw Error('ORIGINAL_JS_MUST_NOT_EXECUTE');\n")
    (js/'runtime.mjs').write_text("import './shared.js';export const value=1;\n")
    (js/'shared.js').write_text('export const shared=true;\n')
    return root


@pytest.mark.parametrize('existing',[False,True])
def test_snapshot_copies_exact_planned_closure_without_import_or_records(source,tmp_path,public_runtime,existing):
    before={p.relative_to(source):p.read_bytes() for p in source.rglob('*') if p.is_file()}
    destination=tmp_path/'snapshot'
    if existing:destination.mkdir()
    receipt=snapshot_import_source(source,destination)
    expected={'apply_fixture.py','helper.py','session.py','opencli_adapters/fixture/search.js',
              'opencli_adapters/fixture/runtime.mjs','opencli_adapters/fixture/shared.js'}
    assert set(receipt['files'])==expected
    assert {str(p.relative_to(destination)) for p in destination.rglob('*') if p.is_file()}==expected
    for name,sha in receipt['files'].items():
        assert (destination/name).read_bytes()==before[Path(name)]
        assert sha==hashlib.sha256(before[Path(name)]).hexdigest()
        assert (destination/name).stat().st_mode & 0o077==0
    assert receipt['total_bytes']==sum(len(before[Path(name)]) for name in expected)
    assert before=={p.relative_to(source):p.read_bytes() for p in source.rglob('*') if p.is_file()}
    assert site_adapter_import.plan_import(destination)==receipt['source']


@pytest.mark.parametrize('change',['bytes','entry','dependency'])
def test_source_drift_does_not_publish_a_partial_snapshot(source,tmp_path,public_runtime,monkeypatch,change):
    original=site_adapter_import.plan_import;calls=0
    def changed(root):
        nonlocal calls
        calls+=1
        if calls==2:
            if change=='bytes':(source/'helper.py').write_text('VALUE="changed"\n')
            elif change=='entry':(source/'apply_added.py').write_text('VALUE=1\n')
            else:
                # This import was external/missing in the first plan, then became local.
                (source/'new_local.py').write_text('VALUE=1\n')
        return original(root)
    if change=='dependency':
        with (source/'helper.py').open('a') as stream:stream.write('import new_local\n')
    monkeypatch.setattr(site_adapter_import,'plan_import',changed)
    destination=tmp_path/'snapshot'
    with pytest.raises(Refused) as error:snapshot_import_source(source,destination)
    assert error.value.code=='ADAPTER_SOURCE_CHANGED' and not destination.exists()


def test_snapshot_never_overwrites_existing_or_source_directories(source,tmp_path):
    for destination in (source,source/'snapshot',source.parent):
        with pytest.raises(Refused) as error:snapshot_import_source(source,destination)
        assert error.value.code=='ADAPTER_DESTINATION'
    destination=tmp_path/'kept';destination.mkdir();(destination/'user.txt').write_text('keep')
    with pytest.raises(Refused) as error:snapshot_import_source(source,destination)
    assert error.value.code=='ADAPTER_EXISTS' and (destination/'user.txt').read_text()=='keep'
