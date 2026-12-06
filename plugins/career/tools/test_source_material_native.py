"""Public source choice -> immutable CLI preparation -> native upload -> request-aware preflight.

All sources/accounts/documents are synthetic. Original source modules, real
accounts and final actions never execute. Only existing external boundaries
are injected; no reader, writer, material owner or final guard is replaced.
"""
import environment

from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import tempfile

import pytest

import career
import integrations
from current_requests import CurrentRequests
from integrations import OpenCLIBrowser, run as dependency_run
from runtime import Refused, read_json, write_json
from test_form_reader import reader
from test_site_companies import public_runtime
from test_source_material_preparation import selected, PDF, CHANGED
from test_source_materials import world

TOOLS=Path(__file__).resolve().parent
FIXTURE=TOOLS/'fixtures/source-material-native/application.html'
BASE='97f9c4e7802e438ff577c72db9a1395cd0415a91'
CORRECTION='3c909d1cf148a241ef259fa7c14e0adc78f1ca82'


def sha(data):return hashlib.sha256(data).hexdigest()


def closure():
    return {p.name:sha(p.read_bytes()) for p in sorted(TOOLS.iterdir()) if p.is_file() and
            p.suffix in ('.py','.js','.mjs','.json') and not p.name.startswith('test_') and
            p.name not in ('environment.py','conftest.py')}


@pytest.fixture(scope='module')
def retained(tmp_path_factory):
    selected_path=os.environ.get('CAREER_SOURCE_NATIVE_PROOF_DIR')
    root=Path(selected_path).absolute() if selected_path else Path(tempfile.mkdtemp(prefix='career-source-material-native-')).resolve()
    assert not root.resolve().is_relative_to(tmp_path_factory.getbasetemp().resolve())
    assert not any(part.startswith('pytest-of-') for part in root.parts)
    root.mkdir(mode=0o700,parents=True,exist_ok=True)
    assert not list(root.glob('case-*.json')), 'Choose a fresh retained proof directory.'
    (root/'application.html').write_bytes(FIXTURE.read_bytes())
    yield root
    write_json(root/'run-manifest.json',dict(version=1,retirement=False,baseline=BASE,source_correction=CORRECTION,
        case_files={p.name:sha(p.read_bytes()) for p in sorted(root.glob('case-*.json'))},
        note='Consumer/native byte observations only; overall pytest result is separate. No helper or source-stage retirement.'))


@pytest.fixture
def consumer(selected,reader,browser_dependencies,monkeypatch,capsys,retained,request):
    owner,world,original=selected
    initial_core=closure();public_calls=[];native_calls=[];guard_dispatches=[];preflights=[]
    # Keep public_runtime's actual sign-in library entrance for accountless OpenCLI
    # policy discovery. Only its browser context/grant process is externally mocked.
    def public_process(argv,**kwargs):
        assert argv[0]=='node' and Path(argv[1]).name=='site-adapter-public.mjs', argv
        raw=dependency_run(argv,**kwargs)
        public_calls.append(dict(argv=deepcopy(argv),response_sha256=sha(raw.encode()),response=json.loads(raw)))
        return raw
    monkeypatch.setattr(integrations,'run',public_process)
    settings=read_json(owner.root/'settings.json')
    settings.update(live_browser_writes='Enabled',notifications='Disabled',
                    timing={'settle_stable_seconds':.01,'poll_seconds':.01})
    write_json(owner.root/'settings.json',settings);owner.settings=settings
    url=reader.base+'/source-material-consumer'
    reader.pages['/source-material-consumer']=FIXTURE.read_text()
    record=owner.record('job-one');record['url']=url;owner.save(record)
    assert career.main(['--home',str(owner.root),'prepare-materials','job-one','--roles','resume'])==0
    prepared=json.loads(capsys.readouterr().out)
    assert prepared['state']=='ready',prepared
    entry=prepared['files']['resume'];immutable=Path(entry['path'])
    assert entry['mode']=='source-policy' and immutable.read_bytes()==PDF==original.read_bytes()
    assert entry['name']==entry['source_context']['evidence']['result']['submission_name']
    assert entry['name']=='Fixture_Person_CV_Example_Company.pdf' and entry['source_sha256']==sha(PDF)
    assert public_calls and not native_calls and not owner.browser.opened
    def native_process(argv):
        native_calls.append(deepcopy(argv))
        if argv[0]!='node' and len(argv)>7 and argv[6]=='eval' and 'const careerApproved = ' in argv[7]:
            payload,_=json.JSONDecoder().raw_decode(argv[7].split('const careerApproved = ',1)[1].lstrip())
            assert payload['dry_run'] is True
            assert str(immutable) not in json.dumps(payload) and str(original) not in json.dumps(payload)
            guard_dispatches.append(dict(expression_sha256=sha(argv[7].encode()),payload=payload,
                browser={key:owner.browser.state.get(key) for key in ('handle','tab','account','site','context')}))
        return reader.runner(argv)
    owner.browser=OpenCLIBrowser(settings,root=owner.root,runner=native_process)
    owner.dispatch('pick','job-one',decision='approved',by='phone')
    owner.dispatch('fill','job-one')
    fill=owner.fill('job-one');row=next(row for row in fill['rows'] if row.get('material_role')=='resume')
    assert fill['complete'] and row['verified'] and row['value']==str(immutable)
    assert row['upload_name']==entry['name'] and row['upload_sha256']==entry['sha256']==sha(PDF)
    assert owner.verified_materials(owner.record('job-one'))['resume']['path']==str(immutable)
    for box in owner.review('job-one')['boxes']:
        if box['state']!='approved':owner.dispatch('box','job-one',name=box['name'],decision='approve',by='phone')
    owner.dispatch('approve-submit','job-one',fill_digest=owner.review('job-one')['fill_digest'],by='phone')
    assert owner.gate('job-one')==[]
    requests=CurrentRequests(owner.root)
    issued=requests.issue(owner,[requests.snapshot(owner,'job-one')],by='phone')
    context=owner.submit_context('job-one',issued['id'])
    last=deepcopy(owner.fill('job-one')['steps'][-1])
    approved=(deepcopy(last['rows']),last.get('prefix'),last['url'],last)
    def preflight():
        observation=dict(context=deepcopy(context),request_state_before=requests.read(issued['id'])['applications']['job-one']['state'])
        try:
            result=owner.browser.preflight_submit(last['submit_control']['name'],approved=approved,context=context)
            observation['result']=result
            return result
        except Refused as error:
            observation['refusal']=error.code
            raise
        finally:
            observation['request_state_after']=requests.read(issued['id'])['applications']['job-one']['state']
            preflights.append(observation)
    assert preflight()['career_preflight'] is True
    def native_file():
        page=owner.browser.read();field=next(field for field in page['fields'] if field['type']=='file')
        metadata=reader.command('eval', '''(() => {
          const input=document.querySelector('#resume'),file=input.files[0];
          return {url:location.href,count:input.files.length,
            file:file?{name:file.name,size:file.size,type:file.type,lastModified:file.lastModified,native:file instanceof File}:null,
            effects:window.fixtureEffects};
        })()''')
        return dict(field=field,metadata=metadata)
    def uploads():return [argv for argv in native_calls if argv[0]!='node' and len(argv)>6 and argv[6]=='upload']
    def no_execution():
        app=requests.read(issued['id'])['applications']['job-one']
        assert app['state']=='pending' and not app.get('execution_started_at')
        assert not (owner.adir('job-one')/'submit-intent.json').exists()
        assert not owner.record('job-one').get('submission',{}).get('attempted_at')
        effects=reader.command('eval','window.fixtureEffects')
        assert effects['submitClicks']==effects['submits']==0
        assert len(uploads())==1 and not reader.posts
        assert immutable.read_bytes()==PDF
        assert not any(argv[0]!='node' and len(argv)>7 and argv[6]=='eval' and
                       'const careerApproved = ' in argv[7] and '"dry_run": false' in argv[7] for argv in native_calls)
    def prove(case,observed,*,hold=None):
        no_execution();current=closure();assert current==initial_core
        package=Path(browser_dependencies['opencli'])
        stock={str(path.relative_to(package)):sha(path.read_bytes()) for path in sorted((package/'dist').rglob('*.js'))}
        stock['package.json']=sha((package/'package.json').read_bytes())
        write_json(retained/('case-'+case+'.json'),dict(version=1,case=case,baseline=BASE,source_correction=CORRECTION,retirement=False,
            scope='public-source-material-native-consumer',nodeid=request.node.nodeid,
            preparation=prepared,source_owned_name=entry['name'],source_context=entry['source_context'],
            immutable={'path':str(immutable),'sha256':sha(immutable.read_bytes()),'size':immutable.stat().st_size},
            fill_row=row,native=observed,current_request=requests.read(issued['id']),
            request_context=context,preflight_mode='pending-request-aware-dry-run',hold=hold,
            preflights=preflights,native_guard_dispatches=guard_dispatches,
            public_calls=public_calls,native_upload_commands=uploads(),
            core_closure=current,core_closure_sha256=sha(json.dumps(current,sort_keys=True,separators=(',',':')).encode()),
            fixture_sha256=sha(FIXTURE.read_bytes()),
            stock_version=read_json(package/'package.json')['version'],stock_raw_closure=stock,
            harness={name:sha((TOOLS/name).read_bytes()) for name in ('test_source_material_native.py',
                'test_source_material_preparation.py','test_source_materials.py','test_form_reader.py','testing/opencli_local.mjs')},
            limits=['Synthetic public source policy only; no original source module execution or live accounts',
                    'No claim, begin_action, Submit or intent; fixture-person approval is local test data',
                    'Not source stage-copy2, refresh, helper retirement, checkbox eligibility or migration acceptance']))
    yield dict(owner=owner,original=original,entry=entry,immutable=immutable,requests=requests,request=issued,
               preflight=preflight,native_file=native_file,uploads=uploads,no_execution=no_execution,prove=prove,reader=reader)
    no_execution();assert closure()==initial_core


def test_public_source_cli_bytes_and_owned_filename_reach_native_request_aware_preflight(consumer):
    case=consumer;observed=case['native_file']()
    assert observed['metadata']['count']==1 and observed['metadata']['file']['native']
    assert observed['metadata']['file']['name']==case['entry']['name']
    assert observed['metadata']['file']['size']==len(PDF) and observed['field']['sha256']==sha(PDF)
    assert case['preflight']()['career_preflight'] is True
    case['requests'].validate(case['owner'],case['request']['id'],'job-one')
    case['prove']('source-native-positive',observed)


@pytest.mark.parametrize('change',['original-bytes','original-alias'])
def test_original_drift_invalidates_pending_request_without_rewriting_prepared_or_native_bytes(consumer,change):
    case=consumer
    if change=='original-bytes':case['original'].write_bytes(CHANGED)
    else:
        alternate=case['original'].parent/'equal-bytes-other.pdf';alternate.write_bytes(PDF)
        case['original'].unlink();case['original'].symlink_to(alternate)
    with pytest.raises(Refused) as error:case['requests'].validate(case['owner'],case['request']['id'],'job-one')
    with pytest.raises(Refused):case['preflight']()
    observed=case['native_file']()
    assert observed['field']['sha256']==sha(PDF) and observed['metadata']['file']['name']==case['entry']['name']
    assert case['immutable'].read_bytes()==PDF
    case['prove'](change,observed,hold=error.value.code)


def test_same_source_bytes_filename_and_metadata_do_not_weaken_native_file_identity_guard(consumer):
    case=consumer;before=case['native_file']()
    case['reader'].command('eval','window.fixtureArmIdentitySwap();true')
    with pytest.raises(Refused) as error:case['preflight']()
    after=case['native_file']()
    assert after['metadata']['effects']['fileIdentitySwaps']==1
    assert after['metadata']['file']==before['metadata']['file']
    assert after['field']['sha256']==before['field']['sha256']==sha(PDF)
    case['requests'].validate(case['owner'],case['request']['id'],'job-one')
    case['prove']('native-file-identity',after,hold=error.value.code)
