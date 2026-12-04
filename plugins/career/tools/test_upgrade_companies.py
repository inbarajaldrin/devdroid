"""One-time company upgrades use invented data and workspace templates only."""
if __package__:
    from . import environment
else:
    import environment
import pytest
import yaml
from runtime import Refused
from upgrade_companies import convert, upgrade


def test_company_upgrade_preserves_invented_legacy_data_and_is_one_time(tmp_path):
    path=tmp_path/'companies.yml'
    old={'companies':[{'name':'Invented Atlas','ats':'invented-json','board':'atlas',
        'sign_in_site':'atlas-login','feed':{'url':'https://atlas.example.org/feed','items':'rows','title':'heading','link':'link'}}]}
    path.write_text(yaml.safe_dump(old))
    assert upgrade(path)
    new=yaml.safe_load(path.read_text())['companies'][0]
    assert new['login']=='atlas-login' and new['feed_recipe']==old['companies'][0]['feed']
    assert 'ats' not in new and 'board' not in new and new['page_script'] is None
    assert yaml.safe_load(path.with_suffix('.yml.before-core').read_text())==old
    assert not upgrade(path)


def test_upgrade_uses_supplied_workspace_templates_and_never_guesses_a_login():
    old={'companies':[{'name':'Invented Beacon','ats':'invented-query','board':'beacon'}]}
    template={'invented-query':{'url':'https://feeds.example.org/{board}','items':'rows','fields':{'title':'title','url':'url'}}}
    new=convert(old,template)['companies'][0]
    assert new['login'] is None and new['feed_recipe']['url']=='https://feeds.example.org/beacon'
    unresolved=convert(old)['companies'][0]['feed_recipe']
    assert unresolved['needs_mapping'] and unresolved['legacy']=={'ats':'invented-query','board':'beacon'}
    assert old['companies'][0]['board']=='beacon'


def test_incomplete_template_refuses_without_writing_or_backup(tmp_path):
    path=tmp_path/'companies.yml';path.write_text('companies: [{name: Invented, ats: invented, board: board}]')
    before=path.read_bytes()
    with pytest.raises(Refused):upgrade(path,{'invented':{'url':'https://example.org/{missing}'}})
    assert path.read_bytes()==before and not path.with_suffix('.yml.before-core').exists()


def test_templates_can_finish_an_unresolved_upgrade_without_losing_the_original_backup(tmp_path):
    path=tmp_path/'companies.yml';path.write_text('companies: [{name: Invented, ats: invented, board: board}]')
    original=path.read_bytes()
    assert upgrade(path)
    assert upgrade(path,{'invented':{'url':'https://example.org/{board}','items':'rows','fields':{'title':'title','url':'url'}}})
    assert yaml.safe_load(path.read_text())['companies'][0]['feed_recipe']['url']=='https://example.org/board'
    assert path.with_suffix('.yml.before-core').read_bytes()==original
    assert not upgrade(path)
