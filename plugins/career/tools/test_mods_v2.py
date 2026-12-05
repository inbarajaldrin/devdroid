"""Local module manifests remain data until the isolated client runtime loads them."""
import environment
import hashlib
import json

import pytest

import mods
from runtime import write_json
from test_workflow import system, api


SOURCE = "CareerMod.register({api_version:2,hooks:{wording:()=>({'listings.search':'Find my roles'})}});"


def install(root, name='10-personal', *, client='web', source=SOURCE, **changes):
    directory=root/'mods'/client
    directory.mkdir(parents=True,exist_ok=True)
    module=directory/(name+'.js');module.write_text(source)
    manifest=dict(api_version=2,id='mod-'+name,label='Personal view',module=module.name,**changes)
    write_json(directory/(name+'.json'),manifest)
    return module,directory/(name+'.json')


def test_manifest_loads_exact_source_digest_without_executing_or_writing_it(tmp_path):
    module,manifest=install(tmp_path,source='throw Error("must execute only in worker");')
    before={path:path.read_bytes() for path in (module,manifest)}
    result=mods.load(tmp_path)
    assert not result['disabled'] and len(result['enabled'])==1
    loaded=result['enabled'][0]
    assert loaded['runtime']==dict(source=module.read_text(),sha256=hashlib.sha256(module.read_bytes()).hexdigest(),file='web/10-personal.json')
    assert all(path.read_bytes()==data for path,data in before.items())
    assert 'runtime' not in json.loads(manifest.read_text())


def test_file_order_and_web_then_phone_precedence_are_stable(tmp_path):
    install(tmp_path,'20-second');install(tmp_path,'10-first');install(tmp_path,'00-phone',client='phone')
    assert [mod['id'] for mod in mods.load(tmp_path)['enabled']]==['mod-10-first','mod-20-second']
    assert [mod['id'] for mod in mods.load(tmp_path,'phone')['enabled']]==['mod-10-first','mod-20-second','mod-00-phone']


@pytest.mark.parametrize('change',[dict(api_version=3),dict(module='../outside.js'),dict(module='/tmp/outside.js'),
    dict(module='folder/../outside.js'),dict(module='module.py'),dict(runtime={'source':'invented'}),
    dict(tabs=[{'id':'same','label':'One'},{'id':'same','label':'Two'}]),dict(enabled=1)])
def test_invalid_or_incompatible_modules_are_flagged_without_rewrites(tmp_path,change):
    module,manifest=install(tmp_path)
    document=json.loads(manifest.read_text());document.update(change);write_json(manifest,document)
    before=manifest.read_bytes()
    result=mods.load(tmp_path)
    assert not result['enabled'] and len(result['disabled'])==1
    assert manifest.read_bytes()==before and module.read_text()==SOURCE


@pytest.mark.parametrize('failure',['missing','symlink','parent-symlink','large','empty','encoding'])
def test_bad_module_files_disable_only_their_manifest(tmp_path,failure):
    module,manifest=install(tmp_path)
    if failure=='missing':module.unlink()
    elif failure=='symlink':
        outside=tmp_path/'outside.js';outside.write_text('private fixture sentinel')
        module.unlink();module.symlink_to(outside)
    elif failure=='parent-symlink':
        outside=tmp_path/'outside';outside.mkdir();(outside/'module.js').write_text('private fixture sentinel')
        (module.parent/'linked').symlink_to(outside,target_is_directory=True)
        document=json.loads(manifest.read_text());document['module']='linked/module.js';write_json(manifest,document)
    elif failure=='large':module.write_bytes(b'x'*256001)
    elif failure=='empty':module.write_text('')
    else:module.write_bytes(b'\xff')
    install(tmp_path,'20-good')
    result=mods.load(tmp_path)
    assert [mod['id'] for mod in result['enabled']]==['mod-20-good'] and len(result['disabled'])==1
    assert 'private fixture sentinel' not in json.dumps(result)


def test_changed_code_updates_authenticated_manifest_and_refresh_stamp(system,api):
    module,_=install(system.root)
    assert api('GET','/mods',token='wrong')[0]==401
    first=api('GET','/screens')[1]['mods']['enabled'][0]['runtime']['sha256']
    stamp=api('GET','/stamp')[1]['stamp']
    module.write_text(SOURCE+'\n// user edit\n')
    assert api('GET','/screens')[1]['mods']['enabled'][0]['runtime']['sha256']!=first
    assert api('GET','/stamp')[1]['stamp']!=stamp
    assert not system.browser.writes and not system.agents.messages


def test_distinct_manifest_ids_cannot_collide_on_the_same_tab_address(tmp_path):
    module,first=install(tmp_path,'10-first',tabs=[{'id':'c','label':'First'}])
    document=json.loads(first.read_text());document['id']='a--b';write_json(first,document)
    _,second=install(tmp_path,'20-second',tabs=[{'id':'b--c','label':'Second'}])
    document=json.loads(second.read_text());document['id']='a';write_json(second,document)
    result=mods.load(tmp_path)
    assert [mod['id'] for mod in result['enabled']]==['a--b']
    assert result['disabled']==[{'file':'web/20-second.json','reason':'Duplicate mod tab route'}]
