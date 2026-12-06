"""Fresh preparation resolves installed role prompts before any user choices."""
import environment
import json

import pytest

import career
import onboarding
import onboarding_apply
from roles import DEFAULTS, RoleCatalog, document
from runtime import Refused, read_json, write_json
from setup import prepare
from test_onboarding import roles, values


def test_clean_prepare_public_role_inspection_uses_installed_defaults(tmp_path,capsys):
    root=tmp_path/'career'
    prepare(root)
    settings=(root/'settings.json').read_bytes()
    catalog=RoleCatalog(root)
    assert set(catalog.default_digests())==set(roles())
    assert career.main(['--home',str(root),'roles'])==0
    shown=json.loads(capsys.readouterr().out)
    for row in shown['roles']:
        assert row['prompt']==document(DEFAULTS/(row['name']+'.md'))[1]
        assert row['missing']==['app','model','reasoning_effort']
        assert row['overridden'] is False
    assert (root/'settings.json').read_bytes()==settings
    assert not list((root/'roles').iterdir()) and not (root/'prompts').exists()
    assert not (root/'.private/role-defaults.json').exists()


def test_clean_prepare_interview_can_explicitly_configure_without_prompt_copies(tmp_path):
    root=tmp_path/'career';prepare(root)
    source=tmp_path/'provided-cv.txt';source.write_text('Synthetic person CV.\n')
    view=onboarding.plan(root)
    while view['next_step']!='tour_result':
        step=view['next_step'];answer=values(step)
        if step=='intake_resume':answer=dict(resume=str(source),update_resume=False,convert_latex=False,all_upfront=False)
        elif step=='cv_curation':answer=dict(strategy='as-is',instructions='')
        view=onboarding.answer(root,step,answer,expected_revision=view['revision'])
    proposed=onboarding_apply.proposal(root,expected_revision=view['revision'])
    onboarding_apply.configure(root,expected_revision=view['revision'],expected_digest=proposed['digest'],by='phone')
    catalog=RoleCatalog(root)
    for name,choice in roles().items():
        selected=catalog.get(name)
        assert selected['app']==choice['app'] and selected['model']==choice['model']
        assert selected['reasoning_effort']==choice['reasoning_effort']
        assert selected['prompt']==document(DEFAULTS/(name+'.md'))[1]
    assert not list((root/'roles').iterdir()) and not (root/'prompts').exists()
    assert read_json(root/'.private/role-defaults.json')==catalog.default_digests()
    assert not (root/'.private/current-requests').exists()


@pytest.mark.parametrize('exists',[True,False])
def test_prepare_preserves_explicit_workspace_prompt_mapping_and_missing_path_hold(tmp_path,exists):
    root=tmp_path/'career';root.mkdir()
    settings={'prompts':{'drafter':'my-prompts/drafter.md'},'roles':{}}
    write_json(root/'settings.json',settings)
    if exists:
        path=root/'my-prompts/drafter.md';path.parent.mkdir();path.write_text('Person-owned wording.\n')
    before=(root/'settings.json').read_bytes()
    prepare(root)
    assert (root/'settings.json').read_bytes()==before
    if exists:
        assert RoleCatalog(root).get('drafter')['prompt']=='Person-owned wording.\n'
    else:
        with pytest.raises(Refused) as held:RoleCatalog(root).default_digests()
        assert held.value.code=='ROLE_CONFIG'
        assert not (root/'my-prompts').exists()
