"""Workflow deliveries: synthetic dependencies and workspace data."""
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

def test_pending_coordinator_delivery_is_exposed(system):
    system.agents.message=lambda message: (_ for _ in ()).throw(Refused('DEPENDENCY_MISSING','fake missing'))
    system.dispatch('pick','job-one',decision='approved')
    pending=system.deliveries()
    assert pending['pending']==1 and pending['events'][0]['delivery_error']['code']=='DEPENDENCY_MISSING'
    assert 'career.py events' in pending['help']
