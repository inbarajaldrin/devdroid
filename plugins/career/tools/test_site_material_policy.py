"""Exact recognized material source bodies run only on explicit snapshot data."""
import environment
import ast
import copy
import hashlib
import json
from pathlib import Path
import shutil
import subprocess

import pytest

from integrations import run as dependency_run
from runtime import Refused
from site_adapter_import import Source
from site_adapters import SiteAdapters
from site_material_policy import render_material_policy
from site_port_protocol import prepare_port
from test_site_companies import public_runtime


FIXTURE=Path(__file__).parent/'fixtures/site-material-policy'
DEFAULT='/career/base/cv/flavors/Aldrin Inbaraj - CV (2-page).pdf'


@pytest.fixture
def source(tmp_path):
    root=tmp_path/'source';shutil.copytree(FIXTURE,root)
    return Source(root)


def entry(path,mtime=1,*,logical=None,canonical=None,size=10,sha=None):
    return dict(path=path,canonical=canonical or path,logical_path=logical or 'resume/'+Path(path).name,
        mtime=mtime,size=size,sha256=sha or hashlib.sha256(path.encode()).hexdigest())


def snapshot(rows=(),glob_paths=None):
    fs=dict(version=1,complete=True,roots=dict(career='/career',harness='/career/harness',cwd='/cwd',home='/home'),entries=list(rows))
    if glob_paths is not None:fs['glob_observations']=[dict(root='/career/base/cv/flavors',pattern='*.pdf',paths=glob_paths)]
    return dict(filesystem=fs)


def snapshot_v2(source,rows=(),lookups=(),globs=None):
    rendered=render_material_policy(source)
    context=snapshot(rows)
    context['filesystem'].pop('complete')
    context['filesystem'].update(version=2,readset_sha256=hashlib.sha256(rendered['files']['material-readset.json'].encode()).hexdigest(),
        lookup_observations=list(lookups))
    if globs is not None:context['filesystem']['glob_observations']=globs
    return context


def execute_rendered(source,tmp_path,args,context):
    rendered=render_material_policy(source)
    target=tmp_path/'generated';target.mkdir(exist_ok=True)
    path=target/'material-policy.py';path.write_text(rendered['files']['material-policy.py'])
    result=subprocess.run(['python3','-I',str(path)],input=json.dumps(dict(helper='select-material',input=json.dumps(args),context=json.dumps(context))),
        text=True,capture_output=True)
    assert not result.stderr,result.stderr
    return result.returncode,json.loads(result.stdout)


def public(source,tmp_path):
    rendered=render_material_policy(source)
    prepared=prepare_port(source,'application-routing','material-policy',rendered)
    clis=tmp_path/'clis';site=clis/'application-routing';site.mkdir(parents=True)
    for name,text in prepared['files'].items():(site/name).write_text(text)
    (site/'package.json').write_text('{"type":"module"}')
    descriptor={**rendered['material_resolver'],'files':prepared['file_hashes']}
    manifest=dict(version=1,site='application-routing',platform=dict(version=1,commands={},notes=[]),
        companies={'material-policy':dict(version=1,commands={'detail':prepared['command']},notes=prepared['notes'])})
    (site/'career.json').write_text(json.dumps(manifest))
    return SiteAdapters(clis,runner=dependency_run),descriptor,prepared


@pytest.mark.parametrize('arg,materials,rows,wanted,how',[
    ('given.pdf',{'resume_pdf':'record.pdf'},[entry('/career/given.pdf'),entry('/career/record.pdf')],'resume/given.pdf','--resume'),
    ('missing.pdf',{'resume_pdf':'record.pdf'},[entry('/career/record.pdf')],None,'--resume missing.pdf not found'),
    (None,{'resume_pdf':'record.pdf'},[entry('/career/record.pdf'),entry(DEFAULT)],'resume/record.pdf','materials.resume_pdf'),
    (None,{'resume_pdf':'missing.pdf'},[entry(DEFAULT)],None,'materials.resume_pdf missing.pdf not found'),
    (None,{},[entry(DEFAULT),entry('/career/base/cv/flavors/newest.pdf',50)],'resume/'+Path(DEFAULT).name,'default 2-page CV'),
])
def test_argument_record_and_personal_default_precedence_never_read_fallback_glob(source,tmp_path,arg,materials,rows,wanted,how):
    status,body=execute_rendered(source,tmp_path,dict(record={'company':'Example','materials':materials},resume_arg=arg),snapshot(rows))
    assert status==0,body
    assert body['data']['logical_path']==wanted and how in body['data']['how']
    assert body['data']['status']==('selected' if wanted else 'unavailable')
    assert body['data']['pending_effects']==['stage-copy','submission-source-refresh']
    if wanted:assert body['data']['submission_name']=='Fixture_Person_CV_Example.pdf'


@pytest.mark.parametrize('paths,wanted',[
    (['older.pdf','first.pdf','second.pdf'],'first.pdf'),
    (['older.pdf','second.pdf','first.pdf'],'second.pdf'),
    ([],None),
])
def test_observed_glob_order_and_mtime_preserve_exact_source_fallback(source,tmp_path,paths,wanted):
    rows=[entry('/career/base/cv/flavors/'+name,1 if name=='older.pdf' else 50) for name in paths]
    context=snapshot(rows,[row['path'] for row in rows])
    status,body=execute_rendered(source,tmp_path,dict(record={'company':'Example'}),context)
    assert status==0,body
    assert body['data']['logical_path']==('resume/'+wanted if wanted else None)
    assert ('latest PDF' if wanted else 'no resume') in body['data']['how']


@pytest.mark.parametrize('rows,wanted',[
    ([entry('/career/file.pdf'),entry('/career/harness/file.pdf'),entry('/cwd/file.pdf')],'/career/file.pdf'),
    ([entry('/career/harness/file.pdf'),entry('/cwd/file.pdf')],'/career/harness/file.pdf'),
    ([entry('/cwd/file.pdf')],'/cwd/file.pdf'),
])
def test_relative_resolution_uses_exact_legacy_career_harness_cwd_order(source,tmp_path,rows,wanted):
    for row in rows:row['logical_path']=row['path'][1:]
    status,body=execute_rendered(source,tmp_path,dict(record={},resume_arg='file.pdf'),snapshot(rows))
    assert status==0,body
    assert body['data']['logical_path']==wanted[1:]


def test_explicit_home_and_canonical_path_aliases_are_data_only(source,tmp_path):
    rows=[entry('/home/cv.pdf',canonical='/career/owned.pdf',logical='resume/owned.pdf'),
          entry('/career/owned.pdf',logical='resume/owned.pdf',sha=hashlib.sha256(b'/home/cv.pdf').hexdigest())]
    status,body=execute_rendered(source,tmp_path,dict(record={},resume_arg='~/cv.pdf'),snapshot(rows))
    assert status==0,body
    assert body['data']['logical_path']=='resume/owned.pdf'
    assert body['data']['sha256']==rows[0]['sha256'] and body['data']['size']==10


@pytest.mark.parametrize('exclusion',['same-resume','record-resume','source-resume','submission-name','unrelated'])
def test_portfolio_source_exclusions_are_preserved(source,tmp_path,exclusion):
    portfolio='/career/work.pdf';rows=[entry(portfolio),entry('/career/cv.pdf')]
    materials={'portfolio_pdf':portfolio};args=dict(kind='portfolio',record=dict(company='Example',materials=materials))
    if exclusion=='same-resume':args['resume']=portfolio
    elif exclusion=='record-resume':materials['resume_pdf']=portfolio
    elif exclusion=='source-resume':materials['resume_source']=portfolio
    elif exclusion=='submission-name':
        portfolio='/career/fIxTuRe_PeRsOn_CV_ExAmPlE.PDF';rows=[entry(portfolio)];materials['portfolio_pdf']=portfolio
    status,body=execute_rendered(source,tmp_path,args,snapshot(rows))
    assert status==0,body
    assert body['data']['status']==('selected' if exclusion=='unrelated' else 'unavailable')
    if exclusion=='unrelated':assert body['data']['submission_name']=='Fixture_Person_Portfolio_Example.pdf'


@pytest.mark.parametrize('bad',['incomplete','mtime-bool','mtime-nan','size-bool','size-negative','sha','duplicate','canonical-conflict','missing-glob','wrong-glob','outside-glob','unknown-root'])
def test_unobserved_or_malformed_inventory_has_a_typed_context_hold(source,tmp_path,bad):
    row=entry('/career/base/cv/flavors/latest.pdf');context=snapshot([row],[row['path']]);args=dict(record={})
    if bad=='incomplete':context['filesystem']['complete']=False
    elif bad=='mtime-bool':row['mtime']=True
    elif bad=='mtime-nan':row['mtime']=float('nan')
    elif bad=='size-bool':row['size']=True
    elif bad=='size-negative':row['size']=-1
    elif bad=='sha':row['sha256']='NOT_A_DIGEST'
    elif bad=='duplicate':context['filesystem']['entries'].append(dict(row))
    elif bad=='canonical-conflict':context['filesystem']['entries'].append({**row,'path':'/career/alias.pdf','size':11})
    elif bad=='missing-glob':context['filesystem'].pop('glob_observations')
    elif bad=='wrong-glob':context['filesystem']['glob_observations'][0]['pattern']='*.PDF'
    elif bad=='outside-glob':context['filesystem']['glob_observations'][0]['paths']=['/career/not-observed.pdf']
    else:args['resume_arg']='/outside/not-admitted.pdf'
    status,body=execute_rendered(source,tmp_path,args,context)
    assert status==1 and body['error']['code']=='ADAPTER_CONTEXT_REQUIRED'
    assert 'data' not in body


def test_full_input_snapshot_and_declared_entry_metadata_are_digest_bound(source,tmp_path):
    row=entry('/career/cv.pdf',size=123);context=snapshot([row]);args=dict(record={'company':'Company / Research & Co'},resume_arg='cv.pdf')
    status,body=execute_rendered(source,tmp_path,args,context)
    assert status==0,body
    result=body['data']
    expected=hashlib.sha256(json.dumps(dict(context=context,input=args),sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()
    assert result['inventory_digest']==expected
    assert result['sha256']==row['sha256'] and result['size']==123
    assert result['submission_name']=='Fixture_Person_CV_Company_Research_Co.pdf'
    args['generic']=True
    _,other=execute_rendered(source,tmp_path,args,context)
    assert other['data']['submission_name']=='Fixture_Person_CV.pdf' and other['data']['inventory_digest']!=expected


def test_actual_public_opencli_uses_only_generated_source_closure_and_explicit_inventory(source,tmp_path,public_runtime):
    api,descriptor,prepared=public(source,tmp_path)
    assert descriptor['adapter']=='application-routing' and descriptor['company']=='material-policy'
    assert descriptor['operations']==['resume','portfolio']
    assert not prepared['replacements']
    assert all(proof['scope']=='material-selection-policy' and proof['subset'] for proof in prepared['proof'])
    expected={node.name:ast.dump(node) for node in source.module('apply')['tree'].body if isinstance(node,ast.FunctionDef)}
    generated=ast.parse(prepared['files']['material-policy.py'])
    assert all(ast.dump(node)==expected[node.name] for node in generated.body if isinstance(node,ast.FunctionDef) and node.name in expected)
    site=api.root/'application-routing'
    (site/'json.py').write_text('raise AssertionError("ADAPTER_LOCAL_MODULE_MUST_NOT_LOAD")')
    shutil.rmtree(source.root)
    row=entry('/career/cv.pdf',sha='1'*64,size=5)
    result=api.invoke('application-routing','detail',['--helper','select-material','--input',json.dumps(dict(record={'company':'Example'},resume_arg='cv.pdf')),
        '--context',json.dumps(snapshot([row]))],company='material-policy')
    assert result['result']['data']['logical_path']=='resume/cv.pdf'
    assert result['result']['data']['sha256']=='1'*64 and result['result']['data']['size']==5
    assert not result['knowledge']['registration_needs']
    assert not list(tmp_path.rglob('host-created.pdf'))
    rows=[entry('/career/base/cv/flavors/older.pdf',1),entry('/career/base/cv/flavors/latest.pdf',20)]
    result=api.invoke('application-routing','detail',['--input',json.dumps(dict(record={'company':'Example'})),
        '--context',json.dumps(snapshot(rows,[row['path'] for row in rows]))],company='material-policy')
    assert result['result']['data']['logical_path']=='resume/latest.pdf'
    result=api.invoke('application-routing','detail',['--input',json.dumps(dict(kind='portfolio',record={'materials':{'portfolio_pdf':'work.pdf'}})),
        '--context',json.dumps(snapshot([entry('/career/work.pdf')]))],company='material-policy')
    assert result['result']['data']['logical_path']=='resume/work.pdf'
    with pytest.raises(Refused) as error:
        api.invoke('application-routing','detail',['--input','{"record":{}}','--context',json.dumps(snapshot([]))],company='material-policy')
    assert error.value.code=='ADAPTER_CONTEXT_REQUIRED'


@pytest.mark.parametrize('changed,available', [('pick_resume',['portfolio']),('portfolio_pdf',['resume']),('resolve_path',[]),('submission_name',[])])
def test_changed_complete_source_bodies_withhold_only_their_dependent_operations(source,changed,available):
    path=source.root/'apply.py';tree=ast.parse(path.read_text())
    node=next(node for node in tree.body if isinstance(node,ast.FunctionDef) and node.name==changed)
    node.body.append(ast.parse('raise ValueError("Changed source behavior")').body[0])
    path.write_text(ast.unparse(tree))
    rendered=render_material_policy(Source(source.root))
    assert rendered.get('material_resolver',{}).get('operations',[])==available
    assert rendered['replacements']=={}
    if not available:assert not rendered['files'] and rendered['command'] is None


def test_unknown_constant_or_root_layout_never_executes_an_initializer(source):
    path=source.root/'apply.py';text=path.read_text().replace('"Fixture_Person"','read_private_profile()')
    path.write_text(text)
    rendered=render_material_policy(Source(source.root))
    assert rendered['command'] is None and not rendered['files']


def test_scalar_material_policy_proof_cannot_retire_a_selection_or_staging_wrapper(source):
    rendered=render_material_policy(source)
    rendered['replacements']={'apply.py':['pick_resume']}
    with pytest.raises(Refused) as error:prepare_port(source,'application-routing','material-policy',rendered)
    assert error.value.code=='ADAPTER_PORT_PROOF'


@pytest.mark.parametrize('change',['Path = FakePath','re = FakeRegex',"SUBMIT_KINDS['resume']='Different'",
    "SUBMIT_KINDS.update({'resume':'Different'})",'def unrelated(value=(Path := FakePath)):pass'])
def test_shadowed_or_mutated_source_globals_do_not_match_the_data_policy(source,change):
    path=source.root/'apply.py';path.write_text(path.read_text()+'\n'+change+'\n')
    rendered=render_material_policy(Source(source.root))
    assert not rendered['files'] and rendered['command'] is None


def test_absent_original_operation_does_not_invent_a_lost_feature(source):
    path=source.root/'apply.py';tree=ast.parse(path.read_text())
    tree.body=[node for node in tree.body if not isinstance(node,ast.FunctionDef) or node.name!='portfolio_pdf']
    path.write_text(ast.unparse(tree))
    rendered=render_material_policy(Source(source.root))
    assert rendered['material_resolver']['operations']==['resume']
    assert not rendered['pending'] and not rendered['replacements']


@pytest.mark.parametrize('symbol,affected',[
    ('resolve_path',{'resume','portfolio'}),('submission_name',{'resume','portfolio'}),
    ('pick_resume',{'resume'}),('portfolio_pdf',{'portfolio'}),
])
@pytest.mark.parametrize('binding', ['assignment','import','delete','duplicate-before','duplicate-after','default-walrus','class','async'])
def test_helper_symbol_has_one_recognized_binding_before_any_node_is_emitted(source,symbol,affected,binding):
    path=source.root/'apply.py';text=path.read_text()
    statements={
        'assignment':symbol+' = None',
        'import':'from unexecuted_other_module import helper as '+symbol,
        'delete':'del '+symbol,
        'duplicate-before':'def '+symbol+'(value=open("/fixture/UNOBSERVED_FILE_MUST_NOT_OPEN")):\n    return None',
        'duplicate-after':'def '+symbol+'(*args,**kwargs):\n    return None',
        'default-walrus':'def unrelated(value=('+symbol+' := None)):\n    pass',
        'class':'class '+symbol+':\n    pass',
        'async':'async def '+symbol+'(*args):\n    return None',
    }
    path.write_text(statements[binding]+'\n'+text if binding=='duplicate-before' else text+'\n'+statements[binding]+'\n')
    rendered=render_material_policy(Source(source.root))
    operations=set(rendered.get('material_resolver',{}).get('operations',[]))
    # An eager unknown IO default makes the entire dependency environment
    # unproved; it is not only a different binding of this helper.
    assert operations==(set() if binding=='duplicate-before' else {'resume','portfolio'}-affected)
    program=rendered.get('files',{}).get('material-policy.py','')
    assert 'UNOBSERVED_FILE_MUST_NOT_OPEN' not in program
    generated=ast.parse(program)
    assert not any(isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef)) and node.name==symbol for node in generated.body)


def test_every_selected_helper_is_emitted_exactly_once_from_its_verified_node(source):
    rendered=render_material_policy(source)
    nodes=[node for node in ast.parse(rendered['files']['material-policy.py']).body if isinstance(node,ast.FunctionDef)]
    names={proof['symbol'] for proof in rendered['proof']}
    assert all(sum(node.name==name for node in nodes)==1 for name in names)


@pytest.mark.parametrize('binding,affected',[
    ("globals()['pick_resume'] = None",{'resume'}),
    ("locals()['portfolio_pdf'] = None",{'portfolio'}),
    ("globals().update({'resolve_path': None})",{'resume','portfolio'}),
    ("del globals()['submission_name']",{'resume','portfolio'}),
    ("setattr(pick_resume,'__code__',(lambda *args:None).__code__)",{'resume'}),
    ("exec('pick_resume = None')",{'resume','portfolio'}),
])
def test_module_namespace_or_function_mutation_cannot_supply_unverified_helper_code(source,binding,affected):
    path=source.root/'apply.py';path.write_text(path.read_text()+'\n'+binding+'\n')
    rendered=render_material_policy(Source(source.root))
    assert not set(rendered.get('material_resolver',{}).get('operations',[]))&affected


def test_v2_relative_resolution_requests_exact_observations_in_original_order(source,tmp_path):
    context=snapshot_v2(source);args={'record':{'materials':{'resume_pdf':'unused-fallback.pdf'}},'resume_arg':'choice.pdf'}
    for path,kind in [('/career/choice.pdf','absent'),('/career/harness/choice.pdf','directory'),('/cwd/choice.pdf','absent')]:
        status,body=execute_rendered(source,tmp_path,args,context)
        assert status==0 and body['data']['status']=='needs-observation',body
        assert body['data']['requests']==[{'op':'is_file','path':path}]
        assert 'logical_path' not in body['data'] and 'submission_name' not in body['data']
        context['filesystem']['lookup_observations'].append(dict(path=path,kind=kind))
    status,body=execute_rendered(source,tmp_path,args,context)
    assert status==0 and body['data']['status']=='unavailable',body
    assert '--resume choice.pdf not found'==body['data']['how']
    assert [row['path'] for row in body['data']['read_trace']]==['/career/choice.pdf','/career/harness/choice.pdf','/cwd/choice.pdf']
    assert not any('unused-fallback' in row['path'] or row['op']=='rglob' for row in body['data']['read_trace'])


def test_v2_does_not_require_unread_cwd_home_or_fallback_for_a_positive_fastpath(source,tmp_path):
    context=snapshot_v2(source,[entry('/career/choice.pdf')])
    context['filesystem']['roots'].update(cwd='/__unbound__/cwd',home='/__unbound__/home')
    status,body=execute_rendered(source,tmp_path,dict(record={},resume_arg='choice.pdf'),context)
    assert status==0 and body['data']['status']=='selected',body
    assert body['data']['logical_path']=='resume/choice.pdf'
    assert all('/__unbound__/' not in row['path'] and row['op']!='rglob' for row in body['data']['read_trace'])
    assert not {'requests','complete'}&set(body['data'])


def test_v2_unobserved_absolute_path_outside_roots_is_a_demand_never_false_absence(source,tmp_path):
    args=dict(record={},resume_arg='/unbound-external/resume.pdf')
    status,body=execute_rendered(source,tmp_path,args,snapshot_v2(source))
    assert status==0 and body['data']['status']=='needs-observation'
    assert body['data']['requests']==[dict(op='is_file',path='/unbound-external/resume.pdf')]
    assert body['data']['read_trace']==[dict(op='is_file',path='/unbound-external/resume.pdf',state='unobserved')]
    # Host admission is deliberately not fabricated by this DATA renderer.
    assert 'logical_path' not in body['data'] and 'sha256' not in body['data']


def test_v2_named_default_then_exact_complete_glob_are_separate_demands(source,tmp_path):
    context=snapshot_v2(source);args=dict(record={})
    _,body=execute_rendered(source,tmp_path,args,context)
    assert body['data']['requests']==[dict(op='is_file',path=DEFAULT)]
    context['filesystem']['lookup_observations'].append(dict(path=DEFAULT,kind='absent'))
    _,body=execute_rendered(source,tmp_path,args,context)
    assert body['data']['requests']==[dict(op='rglob',path='/career/base/cv/flavors',pattern='*.pdf')]
    context['filesystem']['glob_observations']=[dict(root='/career/base/cv/flavors',pattern='*.pdf',paths=[],complete=True)]
    status,body=execute_rendered(source,tmp_path,args,context)
    assert status==0 and body['data']['status']=='unavailable'
    assert body['data']['read_trace'][-1]==dict(op='rglob',path='/career/base/cv/flavors',state='observed',pattern='*.pdf',paths=[])


@pytest.mark.parametrize('order',[['first.pdf','second.pdf'],['second.pdf','first.pdf']])
def test_v2_glob_uses_only_observed_native_members_and_preserves_tie_order(source,tmp_path,order):
    prefix='/career/base/cv/flavors/'
    rows=[entry(prefix+name,20) for name in order]+[entry(prefix+'linked-dir/never-enumerated.pdf',200)]
    context=snapshot_v2(source,rows,[dict(path=DEFAULT,kind='absent')],
        [dict(root=prefix.rstrip('/'),pattern='*.pdf',paths=[prefix+name for name in order],complete=True)])
    status,body=execute_rendered(source,tmp_path,dict(record={}),context)
    assert status==0 and body['data']['status']=='selected',body
    assert body['data']['logical_path']=='resume/'+order[0]
    assert not any(row['path']==rows[-1]['path'] for row in body['data']['read_trace'])


@pytest.mark.parametrize('change',['root-complete','readset','no-lookups','duplicate','positive-negative','kind','partial-glob','glob-no-complete'])
def test_v2_malformed_coverage_never_claims_selection_or_new_observation(source,tmp_path,change):
    context=snapshot_v2(source,lookups=[dict(path=DEFAULT,kind='absent')],
        globs=[dict(root='/career/base/cv/flavors',pattern='*.pdf',paths=[],complete=True)])
    fs=context['filesystem']
    if change=='root-complete':fs['complete']=True
    elif change=='readset':fs['readset_sha256']='0'*64
    elif change=='no-lookups':fs.pop('lookup_observations')
    elif change=='duplicate':fs['lookup_observations'].append(dict(fs['lookup_observations'][0]))
    elif change=='positive-negative':fs['entries'].append(entry(DEFAULT))
    elif change=='kind':fs['lookup_observations'][0]['kind']='unadmitted'
    elif change=='partial-glob':fs['glob_observations'][0]['complete']=False
    else:fs['glob_observations'][0].pop('complete')
    status,body=execute_rendered(source,tmp_path,dict(record={}),context)
    assert status==1 and body['error']['code']=='ADAPTER_CONTEXT_REQUIRED'
    assert 'data' not in body


def test_v2_trace_and_digest_bind_each_accumulated_snapshot_without_altering_source_nodes(source,tmp_path):
    context=snapshot_v2(source);args=dict(record={},resume_arg='cv.pdf')
    _,initial=execute_rendered(source,tmp_path,args,context)
    context['filesystem']['entries'].append(entry('/career/cv.pdf',size=99))
    _,selected=execute_rendered(source,tmp_path,args,context)
    assert initial['data']['inventory_digest']!=selected['data']['inventory_digest']
    expected=hashlib.sha256(json.dumps(dict(context=context,input=args),sort_keys=True,separators=(',',':')).encode()).hexdigest()
    assert selected['data']['inventory_digest']==expected
    assert selected['data']['sha256']==context['filesystem']['entries'][0]['sha256'] and selected['data']['size']==99
    rendered=render_material_policy(source)
    parsed=json.loads(rendered['files']['material-readset.json'])
    assert parsed['filesystem_version']==2
    assert parsed['operations']['resume']['glob_queries']==[dict(anchor='career',parts=['base','cv','flavors'],pattern='*.pdf')]
    assert parsed['root_layout']['cwd']=='explicit-context-or-unbound'
    assert not rendered['replacements'] and all(row.get('subset') for row in rendered['proof'])


def test_v2_same_pinned_public_entrance_returns_demands_then_selected_data(source,tmp_path,public_runtime):
    api,descriptor,prepared=public(source,tmp_path)
    context=snapshot_v2(source);args=dict(record={},resume_arg='cv.pdf')
    def invoke():
        return api.invoke(descriptor['adapter'],'detail',[*descriptor['arguments'],'--input',json.dumps(args),
            '--context',json.dumps(context)],company=descriptor['company'])['result']['data']
    result=invoke()
    assert result['status']=='needs-observation' and result['requests']==[dict(op='is_file',path='/career/cv.pdf')]
    context['filesystem']['entries'].append(entry('/career/cv.pdf'))
    result=invoke()
    assert result['status']=='selected' and result['logical_path']=='resume/cv.pdf' and result['read_trace']
    assert 'material-readset.json' in prepared['file_hashes']


@pytest.mark.parametrize('kind,materials,arg,expected',[
    ('resume',{'resume_pdf':'unread.pdf'},'chosen.pdf',[]),
    ('resume',{'resume_pdf':{'unused':'not a path'}},'chosen.pdf',[]),
    ('resume',{'resume_pdf':'chosen.pdf'},None,['record.materials','record.materials.resume_pdf']),
    ('resume',None,None,['record.materials']),
    ('resume',{},None,['record.materials']),
    ('portfolio',{'portfolio_pdf':'chosen.pdf'},None,
        ['record.materials','record.materials.portfolio_pdf','record.materials.resume_pdf','record.materials.resume_source']),
    ('portfolio',{},None,['record.materials']),
])
def test_source_reports_actual_record_accesses_without_changing_its_body(source,tmp_path,kind,materials,arg,expected):
    record={'company':'Example','materials':materials}
    rows=[entry('/career/chosen.pdf'),entry(DEFAULT)]
    status,body=execute_rendered(source,tmp_path,dict(kind=kind,record=record,resume_arg=arg),snapshot(rows))
    assert status==0,body
    assert body['data']['record_reads']==expected
    expected_negative=(['record.materials.'+('resume_pdf' if kind=='resume' else 'portfolio_pdf')]
                       if not materials and not arg else [])
    assert body['data']['record_negative_reads']==expected_negative


@pytest.mark.parametrize('boundary',['code','offset'])
def test_empty_material_facts_require_the_exact_gated_caller_and_call_offset(source,tmp_path,boundary):
    path=tmp_path/'material-policy.py';path.write_text(render_material_policy(source)['files'][path.name])
    probe='''import runpy,sys,types
namespace=runpy.run_path(sys.argv[1])
function=namespace['pick_resume']
if sys.argv[2]=='code':function=types.FunctionType(function.__code__.replace(),function.__globals__)
else:function.__globals__['EMPTY_MATERIAL_CALLS']=[(function.__code__,{})]
record=namespace['_RecordReads']({},[],negative_reads=[])
try:function(None,record)
except namespace['ContextRequired'] as error:
    assert 'exact recognized source code/call offset' in str(error)
    print('typed-context-required')
else:raise AssertionError('Unproved caller metadata must not produce a negative fact')
'''
    result=subprocess.run(['python3','-I','-c',probe,str(path),boundary],text=True,capture_output=True)
    assert result.returncode==0 and result.stdout.strip()=='typed-context-required',result.stderr


@pytest.mark.parametrize('helper,expected',[
    ('resolve_path',set()),('submission_name',set()),('pick_resume',{'portfolio'}),('portfolio_pdf',{'resume'}),
])
@pytest.mark.parametrize('alias',[
    'aliased = HELPER',
    'aliased: object = HELPER',
    'aliased = [HELPER][0]',
])
def test_selector_module_helper_capture_with_code_mutation_withholds_only_dependent_operations(source,helper,expected,alias):
    path=source.root/'apply.py'
    path.write_text(path.read_text()+'\ndef unknown_replacement(*args,**kwargs):\n    return None\n'+
        alias.replace('HELPER',helper)+'\naliased.__code__=unknown_replacement.__code__\n')
    rendered=render_material_policy(Source(source.root))
    assert set(rendered.get('material_resolver',{}).get('operations',[]))==expected
    if expected:
        emitted=ast.parse(rendered['files']['material-policy.py'])
        assert not any(isinstance(node,ast.FunctionDef) and node.name in (helper,'unknown_replacement') for node in emitted.body)
