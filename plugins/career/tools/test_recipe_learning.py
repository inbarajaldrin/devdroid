"""Site learning uses installed OpenCLI knowledge; workspace recipes cannot return."""
import json
import subprocess
import sys
from pathlib import Path
import pytest
from runtime import Refused
from test_workflow import system, ready
from test_adapter_workflow import install
from current_requests import CurrentRequests


def test_retired_recipe_entrances_cannot_create_a_career_folder(system):
    from recipes import save
    for action in (lambda:save(system,system.record('job-one'),system='example'),
                   lambda:system.dispatch('recipe','job-one',system='example')):
        with pytest.raises(Refused) as caught:action()
        assert caught.value.code=='OPENCLI_ADAPTER_REQUIRED'
    result=subprocess.run([sys.executable,str(Path(__file__).with_name('recipes.py'))],capture_output=True,text=True)
    assert result.returncode==1 and json.loads(result.stderr)['code']=='OPENCLI_ADAPTER_REQUIRED'
    assert not (system.root/'recipes').exists()


def test_confirmed_application_offers_adapter_learning_without_creating_code(system,monkeypatch):
    site=install(system.root,monkeypatch)
    rec=system.record('job-one');rec['adapter']='example';system.save(rec)
    before={path:path.read_bytes()for path in site.iterdir()}
    ready(system)
    requests=CurrentRequests(system.root)
    current=requests.issue(system,[requests.snapshot(system,'job-one')],by='web')
    result=system.dispatch('submit','job-one',current_request_id=current['id'])
    assert result['adapterOffer']['site']=='example'
    assert result['adapterOffer']['state']=='offered'
    assert result['adapterOffer']['confirmed_at']==result['submission']['confirmed_at']
    assert not result.get('recipeOffer')
    assert before=={path:path.read_bytes()for path in site.iterdir()}
    assert not (system.root/'recipes').exists()
