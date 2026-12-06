"""Opted-in public DATA preparation and the actual schema consumer; no browser."""
import environment
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import subprocess

import pytest

from application_schema import ApplicationSchema, require_values
from runtime import CODE, Refused
from site_adapters import SiteAdapters
from site_adapter_import import Source
from site_schema_reads import render_site_reads
from test_site_schema_reads import source, core_source, policy_source, run_read
from test_site_companies import public_runtime

URL='https://apply.workable.com/example/j/ABC123/apply/'
ROWS=[dict(id='email',label='Email',type='email',required=True,options=[]),
      dict(id='optional',label='Optional',type='text',required=False,options=[])]
RESPONSE=[dict(name='Basics',fields=deepcopy(ROWS))]


def invoke(tmp_path,source,ctx,*,url=URL,responses=None,phase='prefill'):
    return run_read(tmp_path,source,'workable',helper='core-schema',
        arguments=dict(url=url,phase=phase,prepare=dict(version=1,ctx=ctx)),
        responses=[dict(json=RESPONSE)] if responses is None else responses)


@pytest.mark.parametrize('ctx,expected,assigned,origin,count',[
    ({},{'api_required':[]},['api_required'],'none',0),
    ({'api_fields':None},{'api_fields':None,'api_required':[]},['api_required'],'none',0),
    ({'api_fields':[],'live':True},{'api_fields':[],'live':True,'api_required':[]},['api_required'],'caller-supplied',0),
    ({'api_fields':[],'api_required':[]},{'api_fields':[],'api_required':[]},['api_required'],'caller-supplied',0),
    ({'api_fields':ROWS,'live':True},{'api_fields':ROWS,'live':True,'api_required':['email']},['api_required'],'caller-supplied',0),
])
def test_public_context_presence_supplied_empty_and_nonempty(policy_source,tmp_path,public_runtime,ctx,expected,assigned,origin,count):
    ctx=deepcopy(ctx);ctx['unrelated']={'ordered':[False,0,None,{'text':'keep me'}]}
    expected=deepcopy(expected);expected['unrelated']=deepcopy(ctx['unrelated']);before=deepcopy(ctx)
    result,calls,_=invoke(tmp_path,policy_source,ctx,responses=[])
    assert result.returncode==0,result.stderr
    data=json.loads(result.stdout)['data']
    assert data['prepare']==dict(version=1,ctx=expected,assigned_keys=assigned,api_required_encoding='unordered-set')
    assert data['status']==('available' if ctx.get('api_fields') is not None else 'unavailable')
    if ctx.get('api_fields'):assert data['fields'][0]['key']=='email'
    else:assert data['fields']==([] if ctx.get('api_fields')==[] else None)
    assert data['evidence']['preparation']=={'definition_origin':origin} and len(calls)==count
    assert ctx==before


@pytest.mark.parametrize('live',[False,None,0,0.0,'',[],{},True,1,-2,0.5,'false',[False],{'enabled':False}])
@pytest.mark.parametrize('present',[False,True])
def test_original_python_live_truthiness_and_exact_fetch(policy_source,tmp_path,public_runtime,live,present):
    ctx={'live':live,'api_required':['obsolete']}
    if present:ctx['api_fields']=None
    result,calls,_=invoke(tmp_path,policy_source,ctx)
    assert result.returncode==0,result.stderr
    data=json.loads(result.stdout)['data'];post=data['prepare']['ctx']
    assert len(calls)==(1 if bool(live) else 0)
    assert data['prepare']['assigned_keys']==(['api_fields','api_required'] if bool(live) else ['api_required'])
    assert post['live']==live and post['api_required']==(['email'] if bool(live) else [])
    assert ('api_fields' in post)==(present or bool(live))
    assert data['status']==('available' if bool(live) else 'unavailable')
    if calls:
        assert calls[0]['url']=='https://apply.workable.com/api/v1/jobs/ABC123/form'
        assert calls[0]['method']=='GET' and calls[0]['body'] is None
        assert data['evidence']['preparation']['definition_origin']=='public-fetch'


@pytest.mark.parametrize('url,responses,count',[
    ('',[],0),('https://example.invalid/no-shortcode',[],0),
    (URL,[{'status':503,'text':'unavailable'}],1),(URL,[{'error':'offline'}],1),
])
def test_live_unavailable_assigns_null_without_retry_or_fallback(policy_source,tmp_path,public_runtime,url,responses,count):
    result,calls,_=invoke(tmp_path,policy_source,{'live':True,'keep':'value'},url=url,responses=responses)
    assert result.returncode==0,result.stderr
    data=json.loads(result.stdout)['data']
    assert data['status']=='unavailable' and data['fields'] is None
    assert data['prepare']['ctx']=={'live':True,'keep':'value','api_fields':None,'api_required':[]}
    assert data['prepare']['assigned_keys']==['api_fields','api_required'] and len(calls)==count
    assert data['evidence']['preparation']['definition_origin']==('public-fetch' if count else 'none')


def test_successfully_fetched_empty_definition_stays_distinct_from_unavailable(policy_source,tmp_path,public_runtime):
    result,calls,_=invoke(tmp_path,policy_source,{'live':True},responses=[{'json':[]}])
    assert result.returncode==0,result.stderr
    data=json.loads(result.stdout)['data']
    assert data['status']=='available' and data['fields']==[] and len(calls)==1
    assert data['prepare']['ctx']=={'live':True,'api_fields':[],'api_required':[]}
    assert data['evidence']['preparation']['definition_origin']=='public-fetch'


@pytest.mark.parametrize('fields',[False,{},'',0,[{'id':'email'}],[{'id':3,'required':True}],
    [{'id':'email','required':1}],ROWS+[ROWS[0]], [{'id':'email','required':False,'options':[3]}]])
def test_malformed_supplied_domain_holds_before_fetch(policy_source,tmp_path,public_runtime,fields):
    result,calls,_=invoke(tmp_path,policy_source,{'live':True,'api_fields':fields},responses=[])
    assert result.returncode!=0 and not calls
    assert json.loads(result.stderr)['code']=='ADAPTER_SCHEMA_PREPARE'


@pytest.mark.parametrize('phase',['definition',None])
def test_optin_cannot_run_outside_prefill(policy_source,tmp_path,public_runtime,phase):
    result,calls,_=invoke(tmp_path,policy_source,{'live':True},phase=phase,responses=[])
    assert result.returncode!=0 and not calls


def installed(tmp_path,source,responses):
    rendered=render_site_reads(source,'workable');assert rendered.get('schema_resolver',{}).get('policy')
    clis=tmp_path/'clis';site=clis/'workable';site.mkdir(parents=True)
    for name,body in rendered['files'].items():(site/name).write_text(body)
    descriptor=dict(rendered['schema_resolver'],files={name:hashlib.sha256(body.encode()).hexdigest() for name,body in rendered['files'].items()})
    (site/'career.json').write_text(json.dumps(dict(version=1,site='workable',platform=dict(version=1,
        commands={'detail':rendered['command']},schema_resolver=descriptor))))
    log=tmp_path/'fetch-log.json';preload=tmp_path/'fetch.mjs'
    preload.write_text("import fs from 'node:fs';const queue="+json.dumps(responses)+",calls=[];globalThis.fetch=async(url,init={})=>{calls.push({url:String(url),method:init.method||'GET'});fs.writeFileSync("+json.dumps(str(log))+",JSON.stringify(calls));if(!queue.length)throw Error('Unexpected request');const value=queue.shift();return new Response(JSON.stringify(value),{status:200});};")
    commands=[]
    def run(argv,**kwargs):
        commands.append(argv)
        result=subprocess.run([argv[0],'--import',str(preload),*argv[1:]],capture_output=True,text=True,timeout=20)
        assert result.returncode==0,result.stderr
        return result.stdout
    api=SiteAdapters(clis,runner=run)
    return api,api.describe('workable'),commands,log


@pytest.mark.parametrize('ctx',[{'api_fields':ROWS},{'live':True},{'api_fields':[]},{},
    {'live':0.0,'nested':{'number':1.0}},{'live':-0.0,'nested':{'number':-0.0}}])
def test_actual_public_adapter_to_schema_consumer_requiredness(policy_source,tmp_path,public_runtime,ctx):
    api,knowledge,commands,log=installed(tmp_path,policy_source,[RESPONSE])
    before=deepcopy(ctx)
    schema=ApplicationSchema(knowledge,dict(id='job',url=URL),URL,adapters=api,phase='prefill',prepare_context=ctx)
    expected={'email'} if ctx.get('api_fields') or ctx.get('live') else set()
    assert schema.prepared_context['api_required']==expected and ctx==before
    assert len(commands)==1 and commands[0][1].endswith('site-adapter-public.mjs')
    assert len(json.loads(log.read_text()) if log.exists() else [])==(1 if ctx.get('live') else 0)
    page={'fields':[dict(name='Visible email',native_name='email',selector='#native',type='email',
        value='person@example.invalid',required=False,options=[],write={'command':'fill'})],
        'unknown':[{'selector':'#unrelated'}],'blocked':True}
    original=deepcopy(page);observed=schema.observe(page)
    assert page==original and observed['unknown']==original['unknown'] and observed['blocked'] is True
    if expected:
        field=observed['fields'][0]
        assert field['schema_required'] and not field['required'] and field['selector']=='#native'
        schema.require_coverage()
        row=dict(field,schema_key='email',verified=True,missing=False)
        require_values(dict(schema=schema.receipt(),rows=[row]))
    elif 'api_fields' not in ctx:
        assert observed==page
        with pytest.raises(Refused,match='unavailable'):schema.require_coverage()
    else:schema.require_coverage()
    receipt=schema.receipt();assert 'preparation' in receipt['binding']
    changed=ApplicationSchema(knowledge,dict(id='job',url=URL),URL,adapters=api,phase='prefill',prepare_context={**ctx,'unrelated':'changed'})
    assert changed.signature!=schema.signature
    with pytest.raises(Refused) as error:changed.compare(receipt)
    assert error.value.code=='FORM_CHANGED'


def test_ordinary_consumer_identity_and_helper_remain_unchanged(policy_source,tmp_path,public_runtime):
    api,knowledge,commands,log=installed(tmp_path,policy_source,[RESPONSE])
    schema=ApplicationSchema(knowledge,dict(id='job',url=URL),URL,adapters=api,phase='prefill')
    assert schema.prepared_context is None and 'preparation' not in schema.binding
    args=commands[0];payload=json.loads(args[args.index('--input')+1])
    assert 'prepare' not in payload and 'prepare' not in schema.definition
    assert len(json.loads(log.read_text()))==1


def test_missing_and_null_preparation_have_distinct_capture_identity(policy_source,tmp_path,public_runtime):
    api,knowledge,_,_=installed(tmp_path,policy_source,[])
    missing=ApplicationSchema(knowledge,dict(id='job',url=URL),URL,adapters=api,phase='prefill',prepare_context={})
    null=ApplicationSchema(knowledge,dict(id='job',url=URL),URL,adapters=api,phase='prefill',prepare_context={'api_fields':None})
    assert missing.definition['fields'] is null.definition['fields'] is None
    assert missing.signature!=null.signature
    assert 'api_fields' not in missing.prepared_context and null.prepared_context['api_fields'] is None
    with pytest.raises(Refused):null.compare(missing.receipt())


@pytest.mark.parametrize('change',['unrelated','required','set-encoding','omitted','provenance','malformed-provenance'])
def test_consumer_rejects_incoherent_preparation_receipts(policy_source,tmp_path,public_runtime,change):
    api,knowledge,_,_=installed(tmp_path,policy_source,[])
    original=api.invoke
    def altered(*args,**kwargs):
        receipt=original(*args,**kwargs);data=receipt['result']['data']
        if change=='unrelated':data['prepare']['ctx']['keep']=0  # bool and number must stay distinct.
        elif change=='required':data['prepare']['ctx']['api_required']=['other']
        elif change=='set-encoding':data['prepare']['api_required_encoding']='list'
        elif change=='provenance':data['evidence']['preparation']['definition_origin']='browser-verified'
        elif change=='malformed-provenance':data['evidence']['preparation']='bad'
        else:del data['prepare']
        return receipt
    api.invoke=altered
    with pytest.raises(Refused) as error:
        ApplicationSchema(knowledge,dict(id='job',url=URL),URL,adapters=api,phase='prefill',prepare_context={'api_fields':ROWS,'keep':False})
    assert error.value.code=='ADAPTER_SCHEMA_RECEIPT'


def test_required_api_only_and_unverified_values_remain_held(policy_source,tmp_path,public_runtime):
    api,knowledge,_,_=installed(tmp_path,policy_source,[])
    schema=ApplicationSchema(knowledge,dict(id='job',url=URL),URL,adapters=api,phase='prefill',prepare_context={'api_fields':ROWS})
    schema.observe({'fields':[]})
    with pytest.raises(Refused) as error:schema.require_coverage()
    assert error.value.code=='APPLICATION_SCHEMA_UNOBSERVED'
    with pytest.raises(Refused) as error:require_values(dict(schema=schema.receipt(),rows=[]))
    assert error.value.code=='APPLICATION_SCHEMA_INCOMPLETE'


def test_consumer_cycle_is_typed_before_adapter_read():
    ctx={};ctx['self']=ctx
    with pytest.raises(Refused) as error:
        ApplicationSchema({'site':'workable','schema_resolver':{'policy':{}}},{'id':'job'},URL,phase='prefill',prepare_context=ctx)
    assert error.value.code=='ADAPTER_SCHEMA_PREPARE'


@pytest.mark.parametrize('bad',[{'live':float('inf')},{'x':2**60},{'x':{3:'native-key'}},{'x':(1,2)}])
def test_consumer_rejects_nonlossless_native_context_before_adapter_invocation(bad):
    class NoRead:
        def invoke(self,*a,**k):pytest.fail('Malformed preparation must not invoke an adapter')
    with pytest.raises(Refused) as error:
        ApplicationSchema({'site':'workable','schema_resolver':{'policy':{}}},{'id':'job'},URL,
            adapters=NoRead(),phase='prefill',prepare_context=bad)
    assert error.value.code=='ADAPTER_SCHEMA_PREPARE'


@pytest.mark.parametrize('ctx,count',[({'api_fields':[],'live':True},0),({'live':True},1)])
def test_cached_source_preparation_is_nonretiring_data(tmp_path,public_runtime,ctx,count):
    root=os.environ.get('CAREER_WORKABLE_CACHE_ROOT')
    if not root:pytest.skip('Optional existing cached43 input not supplied')
    source=Source(Path(root)/'tools')
    result,calls,generated=invoke(tmp_path,source,ctx)
    assert result.returncode==0,result.stderr
    assert json.loads(result.stdout)['data']['prepare']['ctx']['api_required']==(['email'] if count else []) and len(calls)==count
    assert 'prepare' not in generated['replacements'].get('apply_workable.py',[])
    (tmp_path/'effect-proof.json').write_text(json.dumps(dict(scope='workable-preparation-context',subset='DATA only; no whole-symbol retirement',
        source_module_sha256=hashlib.sha256((source.root/'apply_workable.py').read_bytes()).hexdigest(),
        generated_files={name:hashlib.sha256(body.encode()).hexdigest() for name,body in generated['files'].items()},
        input=dict(url=URL,phase='prefill',prepare={'version':1,'ctx':ctx}),
        output=json.loads(result.stdout)['data'],http_calls=calls),indent=2)+'\n')
