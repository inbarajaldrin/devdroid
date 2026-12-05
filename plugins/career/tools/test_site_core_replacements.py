"""Distinguish generic failure reporting from operations needing browser proof."""
import environment
import ast
import json
from integrations import run as dependency_run

from site_adapter_import import convert
from site_core_replacements import replacement
from test_site_companies import public_runtime

GUARD='''
def guarded(fn):
    import functools
    @functools.wraps(fn)
    def wrap(*a, **kw):
        try:
            return fn(*a, **kw)
        except DriverError as e:
            return (False, f'OpenCLI error: {str(e)[:160]}')
    return wrap
'''


def test_empty_error_types_and_exact_driver_wrapper_are_not_browser_operations(tmp_path):
    source=tmp_path/'source';source.mkdir()
    (source/'workday_page.py').write_text('STATE="() => ({})"\nclass Refused(RuntimeError):\n    "A refused operation."\nclass DriverError(RuntimeError):\n    pass\n'+GUARD)
    (source/'apply_workday.py').write_text('class Blocked(RuntimeError):\n    pass\n')
    (source/'apply.py').write_text('class DefinitionUnavailable(RuntimeError):\n    pass\n')
    receipt=convert(source,tmp_path/'clis')
    assert receipt['complete'] and not receipt['pending'] and not receipt['binding_checks']
    for module,name in [('workday_page.py','Refused'),('workday_page.py','DriverError'),
                        ('apply_workday.py','Blocked'),('apply.py','DefinitionUnavailable')]:
        spec=receipt['core_replacements'][module][name]
        assert spec['target']=='runtime.Refused' and spec['binding']=='shared-engine'
    assert receipt['core_replacements']['workday_page.py']['guarded']['target']=='integrations.OpenCLIBrowser._command'


def test_error_policy_or_changed_wrapper_cannot_use_the_generic_failure_mapping(tmp_path):
    changed=GUARD.replace('return fn(*a, **kw)','audit_write(); return fn(*a, **kw)')
    node=ast.parse(changed).body[0]
    assert replacement('workday_page',node) is None
    for text in ('class Refused(RuntimeError):\n    def run(self):\n        policy()\n',
                 '@register\nclass DriverError(RuntimeError):\n    pass\n',
                 'class Blocked(SomeSitePolicy):\n    pass\n',
                 'class BrowserError(SomeSitePolicy):\n    pass\n'):
        assert replacement('workday_page',ast.parse(text).body[0]) is None
    assert replacement('apply',ast.parse('class BrowserError(SomeSitePolicy):\n    pass\n').body[0]) is None
    source=tmp_path/'source';source.mkdir()
    (source/'workday_page.py').write_text('STATE="() => ({})"\n'+changed)
    result=convert(source,tmp_path/'clis')
    assert not result['complete'] and any('guarded' in row.get('definitions',[]) for row in result['pending'])


def test_native_writers_and_browser_classes_still_require_exact_binding_proof():
    for node in ast.parse('class Page:\n    pass\ndef set_text(page,field,value):\n    page.fill(field,value)\n').body:
        spec=replacement('workday_page',node)
        assert spec['binding']=='requires-visible-proof'


def test_generic_review_refresh_wrapper_has_current_core_proof_and_rejects_site_effects(tmp_path):
    from site_core_replacements import _REVIEW_WRAPPER
    text=ast.unparse(_REVIEW_WRAPPER)
    node=ast.parse(text).body[0]
    node.body.insert(0,ast.Expr(value=ast.Constant('Generic CLI orchestration.')))
    spec=replacement('apply',node)
    assert spec['binding']=='shared-engine' and spec['target']=='workflow.Workflow.dispatch'
    source=tmp_path/'source';source.mkdir();(source/'apply.py').write_text(text)
    result=convert(source,tmp_path/'clis')
    assert result['complete'] and not result['pending'] and not result['binding_checks']
    node.body.insert(1,ast.parse('perform_site_action()').body[0])
    assert replacement('apply',node) is None


def test_empty_error_with_shadowed_builtin_base_keeps_the_policy_pending(tmp_path):
    for index,binding in enumerate(['RuntimeError = SomePolicy','from custom_policy import RuntimeError',
                                  'def construct(value=(RuntimeError := SomePolicy)):pass']):
        root=tmp_path/str(index);root.mkdir()
        (root/'apply_workday.py').write_text(binding+'\nclass Blocked(RuntimeError):\n    pass\n')
        result=convert(root,tmp_path/('clis-'+str(index)))
        assert not result['complete'] and any('Blocked' in row.get('definitions',[]) for row in result['pending'])


def test_source_material_choices_are_not_generic_record_or_fact_wrappers():
    for name in ('submission_name','stage_for_submission','pick_submission_resume','resolve_key','pick_resume'):
        node=ast.parse('def '+name+'(*args,**kwargs):\n    return source_material_policy(*args,**kwargs)\n').body[0]
        assert replacement('apply',node) is None
    assert replacement('apply_workday',ast.parse('def pick_resume(arg,rec):\n    return A.pick_submission_resume(arg,rec)\n').body[0]) is None


def test_personal_resume_fallback_and_submission_delegate_remain_pending(tmp_path):
    source=tmp_path/'source';source.mkdir()
    (source/'apply.py').write_text('''raise AssertionError("ORIGINAL_MUST_NOT_EXECUTE")
from pathlib import Path
FLAVORS = Path('/source/personal/flavors')

def pick_resume(arg, rec):
    if arg:
        return resolve_path(arg), '--resume'
    material = (rec.get('materials') or {}).get('resume_pdf')
    if material:
        return resolve_path(material), 'materials.resume_pdf'
    default = FLAVORS / 'Fixture Person - CV (2-page).pdf'
    if default.is_file():
        return default.resolve(), 'default 2-page CV'
    pdfs = sorted(FLAVORS.rglob('*.pdf'), key=lambda path:path.stat().st_mtime, reverse=True)
    return (pdfs[0].resolve(), 'latest PDF') if pdfs else (None, 'no resume')
''')
    (source/'apply_workday.py').write_text('import apply as A\ndef pick_resume(arg,rec):\n    return A.pick_submission_resume(arg,rec)\n')
    result=convert(source,tmp_path/'clis')
    for name in ('apply.py','apply_workday.py'):
        assert 'pick_resume' not in result['core_replacements'].get(name,{})
        assert any(row['source']==name and 'pick_resume' in row.get('definitions',[]) for row in result['pending'])
    assert not result['complete'] and not result['code_complete']


def test_information_write_policy_and_signature_dates_need_whole_step_automation_proof(tmp_path):
    source=tmp_path/'source';source.mkdir()
    (source/'apply_workday.py').write_text('''raise AssertionError("ORIGINAL_MUST_NOT_EXECUTE")
def fill_my_information(page,ctx,step):
    return fill_source_aids(page,ctx,only_if_empty=True,cascade=True)
def fill_questions(page,ctx,step):
    return fill_source_questions_and_signature_date(page,ctx,step)
''')
    receipt=convert(source,tmp_path/'clis')
    checks={row['symbol']:row for row in receipt['binding_checks']}
    assert set(checks)=={'fill_my_information','fill_questions'}
    assert all(row['status']=='requires-automation-proof' and not row['proof'] for row in checks.values())
    assert {'only-if-empty-preservation','alternatives-and-cascade-selection','required-leftover-resolution'}<=set(checks['fill_my_information']['expected_effects'])
    assert 'self-id-signature-date' in checks['fill_questions']['expected_effects']
    assert not receipt['complete'] and not receipt['code_complete']


def test_source_submission_filename_runs_as_actual_public_data_and_effects_stay_pending(tmp_path,public_runtime):
    from site_adapters import SiteAdapters
    source=tmp_path/'source';source.mkdir()
    original='''raise AssertionError("ORIGINAL_MODULE_MUST_NOT_EXECUTE")
import re
from pathlib import Path
import shutil
SUBMIT_PERSON = 'Fixture_Person'
SUBMIT_KINDS = {'resume':'CV','portfolio':'WorkSample','cover_letter':'Letter'}

def submission_name(kind: str, company: str | None) -> str:
    co = re.sub('[^A-Za-z0-9]+', '_', company or '').strip('_')
    return f'{SUBMIT_PERSON}_{SUBMIT_KINDS[kind]}' + (f'_{co}' if co else '') + '.pdf'

def stage_for_submission(src: Path, rec: dict, kind: str='resume', adir: Path | None=None, generic: bool=False) -> Path:
    dest = (adir or app_dir(rec)) / submission_name(kind, None if generic else rec.get('company'))
    if Path(src).resolve() == dest.resolve():
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    if not dest.is_file() or dest.read_bytes() != Path(src).read_bytes():
        shutil.copy2(src, dest)
    return dest

def pick_submission_resume(arg, rec, adir=None, generic=False):
    return stage_for_submission(pick_resume(arg, rec)[0], rec, 'resume', adir, generic=generic)

def resolve_key(key, profile, field, ats, resume, rec):
    return source_specific_answer(key, profile, field, ats, resume, rec)
'''
    (source/'apply.py').write_text(original)
    destination=tmp_path/'clis';receipt=convert(source,destination)
    pending={name for item in receipt['pending'] for name in item.get('definitions',[])}
    assert {'stage_for_submission','pick_submission_resume','resolve_key'} <= pending
    assert 'submission_name' not in pending
    assert not {'submission_name','stage_for_submission','pick_submission_resume','resolve_key'} & set(receipt['core_replacements'].get('apply.py',{}))
    adapter=SiteAdapters(root=destination,runner=dependency_run)
    for arguments,expected in [({'kind':'resume','company':'Acme / Research & Co'},'Fixture_Person_CV_Acme_Research_Co.pdf'),
            ({'kind':'resume','company':None},'Fixture_Person_CV.pdf'),
            ({'kind':'portfolio','company':'Acme'},'Fixture_Person_WorkSample_Acme.pdf')]:
        result=adapter.invoke('application-routing','detail',['--helper','submission_name','--input',json.dumps(arguments)])
        assert result['result']==dict(ok=True,data=expected)
    assert (source/'apply.py').read_text()==original


def test_shared_pure_policy_runs_verbatim_instead_of_claiming_generic_equivalence(tmp_path,public_runtime):
    from site_adapters import SiteAdapters
    source=tmp_path/'source';source.mkdir()
    original='''raise AssertionError("ORIGINAL_MODULE_MUST_NOT_EXECUTE")

def norm(value):
    return str(value).strip().replace(' ', '_').upper()

def choose_option(options, value, alternatives=None):
    candidates = [norm(value)] + [norm(item) for item in alternatives or []]
    matches = [index for index, option in enumerate(options) if norm(option) in candidates]
    return matches[-1] if matches else None

def profile_drift(profile, saved):
    return [key for key, value in saved.items() if profile.get(key) != value]

def stage_for_submission(path):
    return original_filesystem_writer(path)
'''
    (source/'apply.py').write_text(original)
    destination=tmp_path/'clis';receipt=convert(source,destination)
    helpers={'norm','choose_option','profile_drift'}
    assert not helpers & set(receipt['core_replacements']['apply.py'])
    assert receipt['sites']['application-routing']['data_helpers']['apply']==sorted(helpers)
    assert any('stage_for_submission' in row.get('definitions',[]) for row in receipt['pending'])
    assert not receipt['complete'] and not receipt['binding_checks']
    adapter=SiteAdapters(root=destination,runner=dependency_run)
    cases=[('norm',{'value':'  source policy  '},'SOURCE_POLICY'),
           ('choose_option',{'options':['Chosen value','Other','chosen value'],'value':'Chosen value'},2),
           ('choose_option',{'options':['Other','Alternate'],'value':'Missing','alternatives':['Alternate']},1),
           ('profile_drift',{'profile':{'title':'New'},'saved':{'title':'Old','name':'Saved'}},['title','name'])]
    for helper,arguments,expected in cases:
        result=adapter.invoke('application-routing','detail',['--helper',helper,'--input',json.dumps(arguments)])
        assert result['result']==dict(ok=True,data=expected)
    assert (source/'apply.py').read_text()==original
    assert not receipt['sites']['application-routing'].get('field_resolver')
