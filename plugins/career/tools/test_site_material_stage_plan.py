"""Full source staging bodies predict effects through actual public OpenCLI."""
import environment
import ast
import copy
import hashlib
import json
from pathlib import Path
import shutil
import subprocess

import pytest

from runtime import Refused
from site_adapter_import import Source
from site_material_policy import render_material_policy
from site_material_stage import HASHES
from site_port_protocol import prepare_port
from test_site_material_policy import entry,snapshot_v2,public
from test_site_companies import public_runtime

FIXTURE=Path(__file__).parent/'fixtures/site-material-policy/stage'
SRC='/career/original.pdf';ADIR='/career/applications/example/app';NAME='Fixture_Person_CV_Example.pdf';DEST=ADIR+'/'+NAME


def digest(value):return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':')).encode()).hexdigest()


@pytest.fixture
def source(tmp_path):
    root=tmp_path/'source';shutil.copytree(FIXTURE,root)
    return Source(root)


def context(source,*,dest_kind='absent',rows=None,adir=ADIR,dest=DEST,src=SRC):
    rows=rows or [entry(src,sha='a'*64,size=7)]
    if dest_kind=='file' and not any(row['path']==dest for row in rows):rows=rows+[entry(dest,sha='b'*64,size=8)]
    result=snapshot_v2(source,rows)
    effects=dict(version=1,resolutions=[],contents=[],metadata=[],clock=None)
    def resolve(path,kind):
        if not any(row['path']==path for row in effects['resolutions']):effects['resolutions'].append(dict(path=path,canonical=path,kind=kind))
    for row in rows:resolve(row['path'],'file')
    resolve(dest,dest_kind);resolve(adir,'directory');resolve('/career','directory')
    for index,row in enumerate(rows):
        effects['contents'].append(dict(path=row['path'],ref='bytes-'+str(index),sha256=row['sha256'],size=row['size']))
        effects['metadata'].append(dict(path=row['path'],ref='meta-'+str(index),digest='c'*64,profile='python-shutil-copy2'))
    result['effect_observations']=effects
    return result


def args(operation='stage_for_submission',**changes):
    result=dict(operation=operation,record=dict(id='example--role',company='Example',first_seen='2026-11-14',title='Research Engineer'),adir=ADIR,generic=False)
    if operation=='stage_for_submission':result.update(src=SRC,kind='resume')
    else:result['resume_arg']=SRC
    result.update(changes);return result


def execute(source,tmp_path,inputs,ctx,helper='plan-material'):
    rendered=render_material_policy(source)
    output=tmp_path/'generated';output.mkdir(exist_ok=True)
    path=output/'material-policy.py';path.write_text(rendered['files']['material-policy.py'])
    result=subprocess.run(['python3','-I',str(path)],input=json.dumps(dict(helper=helper,input=json.dumps(inputs),context=json.dumps(ctx))),
        text=True,capture_output=True,timeout=10)
    assert not result.stderr,result.stderr
    return result.returncode,json.loads(result.stdout)


def planned(source,tmp_path,inputs=None,ctx=None):
    status,body=execute(source,tmp_path,inputs or args(),ctx or context(source))
    assert status==0,body
    assert body['data']['status']=='planned',body
    return body['data']


def test_stage_plan_actual_public_tracer_uses_full_unchanged_ast_and_no_original_initializer(source,tmp_path,public_runtime):
    rendered=render_material_policy(source);prepared=prepare_port(source,'application-routing','material-policy',rendered)
    reference=prepared['material_stage_plan'];descriptor=json.loads(prepared['files'][reference['path']])
    assert descriptor['scope']=='material-stage-effect-plan'
    assert reference['sha256']==hashlib.sha256(prepared['files'][reference['path']].encode()).hexdigest()
    assert len(rendered['material_resolver'])==7 and prepared['replacements']=={}
    original={n.name:n for n in source.module('apply')['tree'].body if isinstance(n,ast.FunctionDef)}
    emitted=ast.parse(rendered['files']['material-policy.py'])
    for name in HASHES:
        nodes=[n for n in emitted.body if isinstance(n,ast.FunctionDef) and n.name==name]
        assert len(nodes)==1 and ast.dump(nodes[0])==ast.dump(original[name])
    assert 'ORIGINAL_STAGE_SOURCE_MUST_NOT_EXECUTE' not in rendered['files']['material-policy.py']
    api,_,_=public(source,tmp_path)
    inp=args();ctx=context(source)
    result=api.invoke('application-routing','detail',['--helper','plan-material','--input',json.dumps(inp),'--context',json.dumps(ctx)],company='material-policy')['result']['data']
    assert result['status']=='planned' and [r['op'] for r in result['effects']]==['mkdir','copy2']
    assert result['effects'][1]==dict(id='e2',op='copy2',src=SRC,destination_argument=DEST,actual_destination=DEST,
        follow_symlinks=True,content_ref='bytes-0',metadata_ref='meta-0')
    assert result['result']==dict(path=DEST)
    assert result['input_digest']==digest(inp) and result['context_digest']==digest(ctx)
    assert not (tmp_path/'applications').exists()


def test_stage_plan_same_canonical_path_returns_before_all_effects_and_content(source,tmp_path):
    ctx=context(source,dest_kind='file',src=DEST,rows=[entry(DEST)])
    ctx['effect_observations']['contents']=[];ctx['effect_observations']['metadata']=[]
    result=planned(source,tmp_path,args(src=DEST),ctx)
    assert result['effects']==[] and result['result']==dict(path=DEST)
    assert [r['op'] for r in result['read_trace']]==['resolve','resolve']


def test_stage_plan_equal_bytes_still_mkdir_but_no_copy_or_metadata_refresh(source,tmp_path):
    rows=[entry(SRC,sha='a'*64,size=7),entry(DEST,sha='a'*64,size=7)]
    ctx=context(source,dest_kind='file',rows=rows);ctx['effect_observations']['metadata']=[]
    result=planned(source,tmp_path,ctx=ctx)
    assert [r['op'] for r in result['effects']]==['mkdir']
    assert [r['path'] for r in result['read_trace'] if r['op']=='read-bytes']==[DEST,SRC]


def test_stage_plan_different_bytes_records_copy2_after_source_read_order(source,tmp_path):
    result=planned(source,tmp_path,ctx=context(source,dest_kind='file'))
    assert [r['op'] for r in result['effects']]==['mkdir','copy2']
    assert [r['path'] for r in result['read_trace'] if r['op']=='read-bytes']==[DEST,SRC,SRC]


@pytest.mark.parametrize('missing,op',[('resolutions','resolve'),('contents','read-bytes'),('metadata','copy2-metadata')])
def test_stage_plan_missing_observation_never_exposes_effect_prefix(source,tmp_path,missing,op):
    ctx=context(source);ctx['effect_observations'][missing]=[]
    status,body=execute(source,tmp_path,args(),ctx)
    assert status==0,body
    assert body['data']['status']=='needs-observation' and body['data']['requests'][0]['op']==op
    assert 'effects' not in body['data'] and 'result' not in body['data']


def test_stage_plan_copy2_directory_actual_target_is_separate_from_returned_directory(source,tmp_path):
    ctx=context(source,dest_kind='directory')
    actual=DEST+'/original.pdf';ctx['effect_observations']['resolutions'].append(dict(path=actual,canonical=actual,kind='absent'))
    result=planned(source,tmp_path,ctx=ctx)
    assert result['result']['path']==DEST
    assert result['effects'][-1]['destination_argument']==DEST and result['effects'][-1]['actual_destination']==actual


@pytest.mark.parametrize('kind,name',[('resume','CV'),('portfolio','Portfolio'),('cover_letter','Cover_Letter')])
def test_stage_plan_generic_name_uses_source_table_and_explicit_flag(source,tmp_path,kind,name):
    target=ADIR+'/Fixture_Person_'+name+'.pdf'
    result=planned(source,tmp_path,args(kind=kind,generic=True),context(source,dest=target))
    assert result['result']['path']==target


def test_stage_plan_pick_submission_retains_exact_original_relative_result_and_how(source,tmp_path):
    result=planned(source,tmp_path,args('pick_submission_resume'))
    assert result['result']==dict(path=DEST,how='--resume; uploaded as '+NAME,source='original.pdf')


def test_stage_plan_pick_same_path_preserves_raw_resume_source_without_reading_it(source,tmp_path):
    inputs=args('pick_submission_resume',resume_arg=DEST)
    inputs['record']['materials']={'resume_source':'raw-unread-lineage.pdf'}
    result=planned(source,tmp_path,inputs,context(source,dest_kind='file',src=DEST,rows=[entry(DEST)]))
    assert result['result']['source']=='raw-unread-lineage.pdf' and result['effects']==[]
    assert all('raw-unread' not in row.get('path','') for row in result['read_trace'])


def test_stage_plan_refreshes_only_submission_basename_without_explicit_argument(source,tmp_path):
    inp=args('pick_submission_resume',resume_arg=None)
    inp['record']['materials']={'resume_pdf':DEST,'resume_source':SRC}
    result=planned(source,tmp_path,inp,context(source,dest_kind='file'))
    assert result['effects'][-1]['src']==SRC
    assert result['result']==dict(path=DEST,how='materials.resume_pdf, refreshed from materials.resume_source; uploaded as '+NAME,source='original.pdf')


def test_stage_plan_non_submission_basename_still_resolves_original_before_ignoring_refresh(source,tmp_path):
    other='/career/internal.pdf';inp=args('pick_submission_resume',resume_arg=None)
    inp['record']['materials']={'resume_pdf':other,'resume_source':SRC}
    ctx=context(source,rows=[entry(other),entry(SRC)])
    result=planned(source,tmp_path,inp,ctx)
    assert 'refreshed' not in result['result']['how']
    assert result['effects'][-1]['src']==other
    paths=[r['path'] for r in result['read_trace'] if r['op']=='is_file']
    assert paths[:2]==[other,SRC]


def test_stage_plan_unavailable_pick_has_no_effects_and_original_tuple(source,tmp_path):
    inp=args('pick_submission_resume',resume_arg='/career/missing.pdf')
    ctx=context(source);ctx['filesystem']['lookup_observations']=[dict(path='/career/missing.pdf',kind='absent')]
    result=planned(source,tmp_path,inp,ctx)
    assert result['result']==dict(path=None,how='--resume /career/missing.pdf not found',source=None) and not result['effects']


@pytest.mark.parametrize('appdir',['applications/custom','/custom/application','~/literal-folder'])
def test_stage_plan_full_app_dir_override_is_career_relative_without_tilde_expansion(source,tmp_path,appdir):
    adir=appdir if appdir.startswith('/') else '/career/'+appdir
    inp=args(adir=None);inp['record']['materials']={'application_dir':appdir}
    result=planned(source,tmp_path,inp,context(source,adir=adir,dest=adir+'/'+NAME))
    assert result['result']['path']==adir+'/'+NAME


def test_stage_plan_full_app_dir_clock_is_branch_lazy_and_explicit(source,tmp_path):
    inp=args(adir=None);inp['record'].pop('first_seen')
    ctx=context(source)
    code,body=execute(source,tmp_path,inp,ctx)
    assert code==0 and body['data']['requests']==[dict(op='clock',format='local-datetime')]
    assert 'effects' not in body['data']
    adir='/career/applications/example/2027-03_research-engineer'
    ctx=context(source,adir=adir,dest=adir+'/'+NAME)
    ctx['effect_observations']['clock']=dict(local_datetime='2027-03-04T05:06:07',ref='clock-1')
    assert planned(source,tmp_path,inp,ctx)['result']['path']==adir+'/'+NAME


def test_stage_plan_explicit_adir_needs_no_clock_and_relative_return_is_not_coerced(source,tmp_path):
    inp=args(adir='stage');inp['record'].pop('first_seen')
    result=planned(source,tmp_path,inp,context(source,adir='/cwd/stage',dest='/cwd/stage/'+NAME))
    assert result['result']['path']=='stage/'+NAME


@pytest.mark.parametrize('change',['version','unknown','content-sha','content-size','duplicate-ref','metadata-profile','metadata-ref','resolution-kind','duplicate-path','canonical-conflict','clock-zone'])
def test_stage_plan_malformed_or_conflicting_observations_refuse(source,tmp_path,change):
    ctx=context(source);effect=ctx['effect_observations']
    if change=='version':ctx['filesystem']['version']=1
    elif change=='unknown':effect['grant']=True
    elif change=='content-sha':effect['contents'][0]['sha256']='d'*64
    elif change=='content-size':effect['contents'][0]['size']=True
    elif change=='duplicate-ref':effect['metadata'][0]['ref']=effect['contents'][0]['ref']
    elif change=='metadata-profile':effect['metadata'][0]['profile']='copied-and-proved'
    elif change=='metadata-ref':effect['metadata'][0]['ref']=''
    elif change=='resolution-kind':effect['resolutions'][0]['kind']='absent'
    elif change=='duplicate-path':effect['resolutions'].append(dict(effect['resolutions'][0]))
    elif change=='canonical-conflict':effect['resolutions'][1]['canonical']=SRC
    else:effect['clock']=dict(local_datetime='2027-03-04T00:00:00+00:00',ref='clock')
    code,body=execute(source,tmp_path,args(),ctx)
    assert code!=0 and body['error']['code']=='ADAPTER_CONTEXT_REQUIRED'


@pytest.mark.parametrize('change',['body','hidden-default','rebind','delete','import','global-copy','datetime','root'])
def test_stage_plan_unknown_source_or_binding_withholds_capability_but_keeps_selection(source,tmp_path,change):
    path=source.root/'apply.py';text=path.read_text()
    if change=='body':text=text.replace('dest.parent.mkdir(parents=True, exist_ok=True)',"open('/UNOBSERVED_STAGE_FILE')\n    dest.parent.mkdir(parents=True, exist_ok=True)")
    elif change=='hidden-default':text="def stage_for_submission(src=open('/UNOBSERVED_STAGE_FILE')):pass\n"+text
    elif change=='rebind':text+='\nstage_for_submission=lambda *args:None\n'
    elif change=='delete':text+='\ndel app_dir\n'
    elif change=='import':text+='\nfrom unknown import rel_career\n'
    elif change=='global-copy':text+='\nshutil.copy2=lambda *args:None\n'
    elif change=='datetime':text+='\ndatetime=None\n'
    else:text=text.replace("APPLICATIONS = CAREER / 'applications'","APPLICATIONS = Path('/unknown')")
    # AST unparse spacing differs only in this captured header.
    if change=='root':text=text.replace("APPLICATIONS=CAREER/'applications'","APPLICATIONS=Path('/unknown')")
    path.write_text(text);changed=Source(source.root);rendered=render_material_policy(changed)
    if change=='hidden-default':
        assert not rendered['command'] and not rendered['files']
        return  # Unknown eager IO cannot establish any unchanged environment.
    assert rendered['command'] and rendered['material_stage_plan'] is None
    code,body=execute(changed,tmp_path,args(),context(changed))
    assert code!=0 and body['error']['code']=='ADAPTER_MATERIAL_STAGE_UNSUPPORTED'
    code,body=execute(changed,tmp_path,dict(record={},resume_arg=SRC),snapshot_v2(changed,[entry(SRC)]),helper='select-material')
    assert code==0 and body['data']['status']=='selected'


def test_stage_plan_protocol_refuses_bad_reference_authority_and_forged_retirement(source,public_runtime):
    rendered=render_material_policy(source)
    for change in ('hash','missing','authority','retirement'):
        value=copy.deepcopy(rendered)
        if change=='hash':value['material_stage_plan']['sha256']='0'*64
        elif change=='missing':value['files'].pop(value['material_stage_plan']['path'])
        elif change=='retirement':value['replacements']={'apply.py':['stage_for_submission']}
        else:
            path=value['material_stage_plan']['path'];doc=json.loads(value['files'][path]);doc['grant']=True
            value['files'][path]=json.dumps(doc);value['material_stage_plan']['sha256']=hashlib.sha256(value['files'][path].encode()).hexdigest()
        with pytest.raises(Refused):prepare_port(source,'application-routing','material-policy',value)


@pytest.mark.parametrize('shadow',['re.py','pathlib.py','shutil.py','datetime.py','datetime','shutil.pyc'])
def test_importable_source_shadows_withhold_shared_environment_without_loading(source,shadow):
    baseline=render_material_policy(source)
    (source.root/shadow).write_text("raise AssertionError('SHADOWED_MODULE_MUST_NOT_RUN')")
    rendered=render_material_policy(Source(source.root))
    if shadow=='datetime':
        # A bare regular file is not an importable module/package candidate.
        assert rendered==baseline
    else:
        assert not rendered['command'] and not rendered.get('material_stage_plan')
    assert 'SHADOWED_MODULE_MUST_NOT_RUN' not in rendered['files'].get('material-policy.py','')


@pytest.mark.parametrize('extra',[
    'copy_alias=shutil\ncopy_alias.copy2=lambda *args:None',
    'clock_alias=datetime\nclock_alias.now=lambda:None',
    'stager=stage_for_submission\nstager.__defaults__=None',
    'APPLICATIONS=CAREER/"other"',
])
def test_stage_plan_opaque_alias_initializers_withhold_shared_environment(source,extra):
    path=source.root/'apply.py';path.write_text(path.read_text()+'\n'+extra+'\n')
    rendered=render_material_policy(Source(source.root))
    assert not rendered['command'] and not rendered['files']


def test_stage_plan_missing_resolution_after_mkdir_never_returns_partial_effects(source,tmp_path):
    ctx=context(source,dest_kind='directory')
    code,body=execute(source,tmp_path,args(),ctx)
    assert code==0 and body['data']['requests']==[dict(op='resolve',path=DEST+'/original.pdf',strict=False)]
    assert 'effects' not in body['data']


def test_stage_plan_same_path_can_return_absent_path_without_inventing_file_proof(source,tmp_path):
    ctx=context(source,src=DEST,rows=[entry('/career/unused.pdf')])
    ctx['effect_observations']['contents']=[];ctx['effect_observations']['metadata']=[]
    result=planned(source,tmp_path,args(src=DEST),ctx)
    assert result['result']['path']==DEST and result['effects']==[]
    assert 'sha256' not in result['result'] and 'receipt' not in result


def test_stage_plan_resolved_alias_identity_controls_same_path_not_equal_hashes(source,tmp_path):
    alias='/career/alias.pdf';rows=[entry(DEST,sha='a'*64),entry(alias,canonical=DEST,logical='resume/'+NAME,sha='a'*64)]
    ctx=context(source,src=DEST,dest_kind='file',rows=rows)
    row=next(r for r in ctx['effect_observations']['resolutions'] if r['path']==alias);row['canonical']=DEST
    ctx['effect_observations']['contents']=[];ctx['effect_observations']['metadata']=[]
    result=planned(source,tmp_path,args(src=alias),ctx)
    assert result['effects']==[]


def test_stage_plan_rel_career_preserves_outside_raw_string(source,tmp_path):
    outside='/outside/original.pdf'
    result=planned(source,tmp_path,args('pick_submission_resume',resume_arg=outside),context(source,src=outside))
    assert result['result']['source']==outside


def test_stage_plan_first_seen_skips_clock_and_slug_is_full_source_truncation(source,tmp_path):
    title='EXTREMELY Long Research Title With Many More Words Beyond Forty'
    expected='extremely-long-research-title-with-many'
    adir='/career/applications/example/2026-11_'+expected
    inp=args(adir=None);inp['record']['title']=title
    result=planned(source,tmp_path,inp,context(source,adir=adir,dest=adir+'/'+NAME))
    assert result['result']['path']==adir+'/'+NAME and not any(r['op']=='clock' for r in result['read_trace'])


def test_stage_plan_generic_filename_also_triggers_original_source_refresh(source,tmp_path):
    generic=ADIR+'/Fixture_Person_CV.pdf';inp=args('pick_submission_resume',resume_arg=None,generic=False)
    inp['record']['materials']={'resume_pdf':generic,'resume_source':SRC}
    ctx=context(source,rows=[entry(SRC),entry(generic)],dest=DEST)
    result=planned(source,tmp_path,inp,ctx)
    assert 'refreshed' in result['result']['how'] and result['effects'][-1]['src']==SRC
    assert result['result']['path']==DEST


@pytest.mark.parametrize('case',['same-path','refresh','directory','clock-demand','equal-bytes'])
def test_stage_plan_public_roundtrip_retains_branch_predictions(source,tmp_path,public_runtime,case):
    inp=args();ctx=context(source)
    if case=='same-path':
        inp=args(src=DEST);ctx=context(source,dest_kind='file',src=DEST,rows=[entry(DEST)])
    elif case=='refresh':
        inp=args('pick_submission_resume',resume_arg=None);inp['record']['materials']={'resume_pdf':DEST,'resume_source':SRC}
        ctx=context(source,dest_kind='file')
    elif case=='directory':
        ctx=context(source,dest_kind='directory');ctx['effect_observations']['resolutions'].append(dict(path=DEST+'/original.pdf',canonical=DEST+'/original.pdf',kind='absent'))
    elif case=='clock-demand':inp=args(adir=None);inp['record'].pop('first_seen')
    else:ctx=context(source,dest_kind='file',rows=[entry(SRC,sha='a'*64),entry(DEST,sha='a'*64)])
    api,_,_=public(source,tmp_path)
    result=api.invoke('application-routing','detail',['--helper','plan-material','--input',json.dumps(inp),'--context',json.dumps(ctx)],company='material-policy')['result']['data']
    if case=='clock-demand':assert result['status']=='needs-observation' and 'effects' not in result
    elif case=='same-path':assert result['effects']==[]
    elif case=='equal-bytes':assert [e['op'] for e in result['effects']]==['mkdir']
    elif case=='refresh':assert 'refreshed' in result['result']['how'] and result['effects'][-1]['src']==SRC
    else:assert result['result']['path']==DEST and result['effects'][-1]['actual_destination']==DEST+'/original.pdf'


@pytest.mark.parametrize('change',['missing-source','duplicate-source','source-authority','malformed-symbol'])
def test_stage_plan_metadata_must_reference_entire_scoped_closure(source,public_runtime,change):
    rendered=render_material_policy(source);reference=rendered['material_stage_plan'];doc=json.loads(rendered['files'][reference['path']])
    if change=='missing-source':doc['sources'].pop()
    elif change=='duplicate-source':doc['sources'][-1]=doc['sources'][0]
    elif change=='malformed-symbol':doc['sources'][0]['symbol']=[]
    else:doc['sources'][0]['grant']=True
    text=json.dumps(doc);rendered['files'][reference['path']]=text;reference['sha256']=hashlib.sha256(text.encode()).hexdigest()
    with pytest.raises(Refused) as error:prepare_port(source,'application-routing','material-policy',rendered)
    assert error.value.code=='ADAPTER_PORT_PROOF'


def test_stage_plan_post_copy_missing_observation_never_exposes_complete_effect_prefix(source,tmp_path):
    ctx=context(source);ctx['effect_observations']['resolutions']=[row for row in ctx['effect_observations']['resolutions'] if row['path']!='/career']
    code,body=execute(source,tmp_path,args('pick_submission_resume'),ctx)
    assert code==0 and body['data']['requests']==[dict(op='resolve',path='/career',strict=False)]
    assert 'effects' not in body['data'] and 'result' not in body['data']


@pytest.mark.parametrize('alias',[
    'stager: object = stage_for_submission',
    'stager = [stage_for_submission][0]',
    'stager = {"stage": stage_for_submission}["stage"]',
    'stager, = (stage_for_submission,)',
    'stager = (lambda fn=stage_for_submission: fn)()',
])
def test_stage_plan_annotated_or_container_alias_mutation_withholds_capability(source,alias):
    path=source.root/'apply.py';path.write_text(path.read_text()+'\n'+alias+'\nstager.__defaults__=("portfolio",None,True)\n')
    rendered=render_material_policy(Source(source.root))
    assert not rendered.get('material_resolver') and not rendered.get('material_stage_plan')


@pytest.mark.parametrize('helper',['pick_resume','resolve_path','submission_name'])
def test_stage_plan_shared_helper_captured_alias_is_also_checked(source,helper):
    path=source.root/'apply.py';path.write_text(path.read_text()+f'\naliased: object=[{helper}][0]\naliased.__defaults__=None\n')
    rendered=render_material_policy(Source(source.root))
    assert not rendered.get('material_resolver')
    assert rendered.get('material_stage_plan') is None


@pytest.mark.parametrize('kind,negative',[('directory','absent'),('absent','directory')])
def test_stage_plan_canonical_kind_cannot_contradict_exact_negative_endpoint(source,tmp_path,kind,negative):
    ctx=context(source);canonical='/real/application'
    row=next(r for r in ctx['effect_observations']['resolutions'] if r['path']==ADIR)
    row.update(canonical=canonical,kind=kind)
    ctx['filesystem']['lookup_observations']=[dict(path=canonical,kind=negative)]
    code,body=execute(source,tmp_path,args(),ctx)
    assert code!=0 and body['error']['code']=='ADAPTER_CONTEXT_REQUIRED'


@pytest.mark.parametrize('kind',['directory','absent'])
def test_stage_plan_consistent_exact_canonical_endpoint_remains_usable(source,tmp_path,kind):
    ctx=context(source);canonical='/real/application'
    row=next(r for r in ctx['effect_observations']['resolutions'] if r['path']==ADIR)
    row.update(canonical=canonical,kind=kind)
    next(r for r in ctx['effect_observations']['resolutions'] if r['path']==DEST)['canonical']=canonical+'/'+NAME
    ctx['filesystem']['lookup_observations']=[dict(path=canonical,kind=kind)]
    assert planned(source,tmp_path,ctx=ctx)['result']['path']==DEST


def test_trusted_syntax_timeout_is_a_typed_refusal(monkeypatch):
    import site_port_protocol as protocol
    import integrations
    import subprocess
    monkeypatch.setattr(integrations,'script',lambda *args:'/fixture/sign-in.mjs')
    def timeout(*args,**kwargs):raise subprocess.TimeoutExpired(args[0],15)
    monkeypatch.setattr(protocol.subprocess,'run',timeout)
    with pytest.raises(Refused) as error:protocol.javascript_knowledge('const data=1','imports')
    assert error.value.code=='ADAPTER_SOURCE_METADATA'


@pytest.mark.parametrize('branch',['copy','equal','same'])
def test_full_stage_body_reports_the_actual_source_even_without_a_copy(source,tmp_path,branch):
    ctx=context(source,dest_kind='file' if branch!='copy' else 'absent')
    inputs=args()
    if branch=='equal':
        src=next(row for row in ctx['filesystem']['entries'] if row['path']==SRC)
        dest=next(row for row in ctx['filesystem']['entries'] if row['path']==DEST)
        dest.update(sha256=src['sha256'],size=src['size'])
        token=next(row for row in ctx['effect_observations']['contents'] if row['path']==DEST)
        token.update(sha256=src['sha256'],size=src['size'])
    elif branch=='same':inputs['src']=DEST
    result=planned(source,tmp_path,inputs,ctx)
    assert result['stage_source']==(DEST if branch=='same' else SRC)


@pytest.mark.parametrize('tracking',[None,{},dict(version=True,stage_source='full-body-argument',empty_material_reads='source-derived-negative-leaves')])
def test_native_tracking_metadata_requires_the_exact_typed_contract(source,tracking,public_runtime):
    rendered=render_material_policy(source);reference=rendered['material_stage_plan']
    value=json.loads(rendered['files'][reference['path']]);value['tracking']=tracking
    text=json.dumps(value);rendered['files'][reference['path']]=text;reference['sha256']=hashlib.sha256(text.encode()).hexdigest()
    with pytest.raises(Refused) as error:prepare_port(source,'application-routing','material-policy',rendered)
    assert error.value.code=='ADAPTER_PORT_FORMAT'
