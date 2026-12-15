"""Recipe learning: synthetic dependencies and workspace data."""
if __package__:
    from . import environment
else:
    import environment
import copy
import json
from pathlib import Path
import pytest
import yaml
import questions
from runtime import Refused, read_json, write_json
from test_workflow import Agents, Browser, Text, MATERIAL, ready, seed, system
from workflow import Workflow
from integrations import run as dependency_run

def test_learned_recipe_is_a_workspace_page_script_with_no_personal_values(system):
    ready(system);system.dispatch('submit','job-one')
    result=system.dispatch('recipe','job-one',system='example-system',learning={'steps':['Application']})
    path=Path(result['path'])
    assert path.name=='page.js' and path.is_file()
    learned=read_json(path.parent/'learning.json')
    assert learned['steps']==['Application']
    assert all(set(field)=={'name','type','write','compare'} for field in learned['fields'])
    assert MATERIAL.strip() not in path.read_text() and 'person@example.org' not in path.read_text()
