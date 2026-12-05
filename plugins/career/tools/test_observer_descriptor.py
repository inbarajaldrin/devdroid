"""One observer contract is checked at conversion, installed loading and facade use."""
import environment
from copy import deepcopy
import hashlib
import json
from pathlib import Path

import pytest

from runtime import Refused, write_json
from site_adapters import SiteAdapters, resolver_descriptor, validate_observer_descriptor,validate_stored_file_binding
from site_adapter_import import Source
from site_stored_files import render_stored_files


def sha(data):return hashlib.sha256(data).hexdigest()
def pin(value):
    value['sha256']=sha(json.dumps({k:v for k,v in value.items() if k!='sha256'},sort_keys=True,separators=(',',':')).encode())
    return value

@pytest.fixture
def descriptor():
    source=Source(Path(__file__).resolve().parents[1]/'fixtures/stored-files')
    return render_stored_files(source,'linkedin')['observer_descriptor']


def test_generated_observer_uses_one_canonical_contract_and_returns_a_copy(descriptor):
    before=deepcopy(descriptor)
    checked=validate_observer_descriptor(descriptor,descriptor['sha256'],site='linkedin')
    checked['config']['SETTINGS_INPUT']='#different'
    assert descriptor==before


def binding(descriptor):
    return dict(version=1,enabled=True,material_role='resume',name='Resume',observer_sha256=descriptor['observer']['sha256'])


def test_saved_file_binding_is_data_and_uses_source_not_descriptor_hash(descriptor):
    original=binding(descriptor)
    checked=validate_stored_file_binding(original,descriptor)
    checked['name']='Changed'
    assert original['name']=='Resume'
    with pytest.raises(Refused):validate_stored_file_binding(dict(original,observer_sha256=descriptor['sha256']),descriptor)
    assert validate_stored_file_binding(dict(original,enabled=False),None)['enabled'] is False


@pytest.mark.parametrize('change',['version','enabled','role','name','hash','extra','missing-observer'])
def test_malformed_or_stale_saved_file_binding_refuses(descriptor,change):
    value=binding(descriptor)
    if change=='version':value['version']=True
    elif change=='enabled':value['enabled']=1
    elif change=='role':value['material_role']='guess from filename'
    elif change=='name':value['name']=' '
    elif change=='hash':value['observer_sha256']='0'*64
    elif change=='extra':value['authority']=True
    else:descriptor=None
    with pytest.raises(Refused) as error:validate_stored_file_binding(value,descriptor)
    assert error.value.code=='ADAPTER_STORED_FILE_BINDING'


def test_installed_binding_is_checked_after_effective_layer_observer(tmp_path,descriptor):
    directory=tmp_path/'linkedin';directory.mkdir()
    raw=json.dumps(descriptor).encode();(directory/'observer.json').write_bytes(raw)
    spec=dict(path='observer.json',sha256=sha(raw))
    manifest=dict(version=1,site='linkedin',platform=dict(version=1,commands={},stored_file_binding=binding(descriptor)),
                  companies={'fixture':dict(version=1,commands={},observer_descriptor=spec)})
    write_json(directory/'career.json',manifest)
    api=SiteAdapters(tmp_path)
    assert api.describe('linkedin',company='fixture')['stored_file_binding']==binding(descriptor)
    with pytest.raises(Refused):api.describe('linkedin')


@pytest.mark.parametrize('change',['version','site','origin','domain','config','source','source-sha','self-sha','extra','surrogate'])
def test_invalid_or_changed_observer_metadata_refuses_even_when_resealed(descriptor,change):
    if change=='version':descriptor['version']=True
    elif change=='site':descriptor['site']='other-site'
    elif change=='origin':descriptor['origin']='http://www.linkedin.com'
    elif change=='domain':descriptor['domain']='www.linkedin.com:443'
    elif change=='config':descriptor['config']['SETTINGS_URL']='https://outside.invalid/settings'
    elif change=='source':descriptor['observer']['source']+=' '
    elif change=='source-sha':descriptor['observer']['sha256']='0'*64
    elif change=='self-sha':descriptor['sha256']='0'*64
    elif change=='extra':descriptor['authorization']=True
    elif change=='surrogate':descriptor['observer']['source']='\ud800'
    if change!='self-sha':pin(descriptor)
    with pytest.raises(Refused):validate_observer_descriptor(descriptor,descriptor['sha256'],site='linkedin')


def test_installed_layers_verify_raw_file_and_observer_body_independently(tmp_path,descriptor):
    directory=tmp_path/'linkedin';directory.mkdir()
    raw=json.dumps(descriptor,sort_keys=True,separators=(',',':')).encode()+b'\n'
    path=directory/'stored-file-observer.json';path.write_bytes(raw)
    manifest=dict(version=1,site='linkedin',platform=dict(version=1,commands={},
        observer_descriptor=dict(path=path.name,sha256=sha(raw))))
    write_json(directory/'career.json',manifest)
    knowledge=SiteAdapters(tmp_path).describe('linkedin')
    assert knowledge['observer_descriptor']==descriptor and knowledge['observer_file']['sha256']==sha(raw)
    path.write_bytes(raw+b' ')
    with pytest.raises(Refused) as error:SiteAdapters(tmp_path).describe('linkedin')
    assert error.value.code=='ADAPTER_OBSERVER_CHANGED'
    # Repinning a raw artifact cannot conceal a stale canonical descriptor body.
    broken=deepcopy(descriptor);broken['observer']['source']+=' '
    path.write_text(json.dumps(broken));manifest['platform']['observer_descriptor']['sha256']=sha(path.read_bytes())
    write_json(directory/'career.json',manifest)
    with pytest.raises(Refused):SiteAdapters(tmp_path).describe('linkedin')


@pytest.mark.parametrize('defaults',[[],{'channel':True},{'profile':{'name':'Not the workspace profile'}},{'current_request_id':'fake'}])
def test_resolver_defaults_cannot_replace_core_data_or_authority(tmp_path,defaults):
    (tmp_path/'helper.py').write_text('pass')
    descriptor=dict(version=1,company='answer-bindings',arguments=[],context_defaults=defaults,
        files={'helper.py':sha((tmp_path/'helper.py').read_bytes())})
    with pytest.raises(Refused) as error:resolver_descriptor(tmp_path,descriptor)
    assert error.value.code=='ADAPTER_RESOLVER_FORMAT'
