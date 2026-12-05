"""CV producer receipts enter real Workflow material identity and generation history."""
import environment
from copy import deepcopy
from pathlib import Path

import cv_documents as cv
from runtime import read_json, write_json
from test_cv_documents import tools, synthetic_transport, configured
from test_application_materials import TEXT
from test_workflow import system


def test_reextracting_same_document_keeps_prepared_identity_and_originating_build(system, tools, tmp_path):
    toolchain, recipe = tools
    tex=system.root/'selected.tex';tex.write_text(cv.latex_document(TEXT,recipe))
    rendered=cv.extract(tex,destination=system.root/'resume/extractions',toolchain=toolchain)
    source=system.root/'selected.pdf';source.write_bytes(Path(rendered['pdf']['path']).read_bytes())
    first=cv.extract(source,destination=system.root/'resume/extractions',toolchain=toolchain)
    configured(system,tmp_path)
    proposal=cv.guided_choices(strategy='latex',source=source,extraction=first,recipe=recipe)
    settings=read_json(system.root/'settings.json')
    settings.update(proposal['settings'],resume=first['text']['path'],resume_source=str(source))
    write_json(system.root/'settings.json',settings);system.settings=settings
    write_json(system.root/'resume/selection.json',settings['resume_strategy'])
    receipt=system.dispatch('prepare-materials','job-one',roles=['resume'])
    assert receipt['state']=='ready',receipt.get('holds')
    rec=system.record('job-one');entry=receipt['files']['resume']
    before=system.material_digest(rec)
    generation=deepcopy(rec['materials']['prepared']['resume']['generation'])
    for key in ('build','latex_source','document_scope','generation_context_digest'):
        assert generation[key]==entry[key]
    assert generation['document_scope']=='source'
    second=cv.extract(source,destination=system.root/'resume/extractions',toolchain=toolchain)
    assert second['builds'][0]['argv']!=first['builds'][0]['argv']
    proposal=cv.guided_choices(strategy='latex',source=source,extraction=second,recipe=recipe)
    settings.update(proposal['settings']);write_json(system.root/'settings.json',settings);system.settings=settings
    assert system.material_digest(rec)==before
    again=system.dispatch('prepare-materials','job-one',roles=['resume'])
    current=system.record('job-one')
    assert again['state']=='ready' and current['materials']['resume_pdf']==rec['materials']['resume_pdf']
    assert current['materials']['prepared']['resume']['generation']==generation
    assert system.material_digest(current)==before
    assert not system.browser.opened and not system.browser.writes
