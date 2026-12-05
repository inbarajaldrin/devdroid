"""Client contracts use the same workflow, with invented postings and isolated dependencies."""
if __package__:
    from . import environment
else:
    import environment
import copy
import subprocess
import sys

import pytest

import questions
from runtime import CODE, Refused, read_json, write_json
from current_requests import CurrentRequests
from test_workflow import api, system, ready, MATERIAL, current_request


def fields(doc):
    return [f for section in doc['sections'] for group in section['groups'] for f in group['fields']]


def test_preview_controls_and_versioned_review_routes_keep_one_approval_gate(system, api):
    system.browser.fields += [
        dict(name='Degree', type='combobox', required=True, options=['Research doctorate','Bachelor degree'], value=''),
        dict(name='Which offices are you willing to work in?', type='multiselect', required=True, options=['Northport','Eastfield'], value=''),
        dict(name='Work pattern', type='radio', required=True, options=['Onsite','Remote'], value='')]
    profile=system.profile()
    profile['standard_answers']={'Start date':'2027-01-01','Degree':'Research doctorate',
                                'Which offices are you willing to work in?':'Northport','Work pattern':'Onsite'}
    import yaml
    (system.root/'profile.yml').write_text(yaml.safe_dump(profile))
    ready(system)
    doc=api('GET','/postings/job-one/preview')[1]
    by={f['label']:f for f in fields(doc)}
    assert by['Degree']['control']=='select'
    assert by['Work pattern']['control']=='radio' and by['Work pattern']['options']==['Onsite','Remote']
    assert by['Which offices are you willing to work in?']['options']==['Northport']
    assert by['Which offices are you willing to work in?']['edit']['options']==['Northport','Eastfield']
    assert by['Resume']['control']=='file' and by['Resume']['file'].startswith('applications/job-one/uploads/')
    assert api('GET','/files/'+by['Resume']['file'])[1].startswith(b'%PDF')
    box=by['Why this role?']['box'];base='/postings/job-one/review/'+box['key']
    assert api('POST',base+'/approve',{'seen':'stale','by':'phone'})[0]==409
    assert api('POST',base+'/edit',{'text':'My exact edited answer.','by':'phone'})[0]==200
    assert api('POST',base+'/approve',{'seen':box['seen'],'by':'phone'})[0]==409
    system.dispatch('apply-edits','job-one')
    doc=api('GET','/postings/job-one/preview')[1]
    box=next(f['box'] for f in fields(doc) if f['label']=='Why this role?')
    assert api('POST',base+'/approve',{'seen':box['seen'],'by':'phone'})[0]==200
    assert api('POST',base+'/comment',{'text':'Please check the example.','by':'phone'})[0]==200
    doc=api('GET','/postings/job-one/preview')[1]
    assert doc['action']=='hold' and not doc['can_submit']
    assert api('POST','/postings/job-one/approve-submit',{'fill_digest':doc['fill_digest'],'by':'phone'})[0]==409
    assert not system.browser.clicks
    assert api('POST','/postings/job-one/review/unknown/approve',{'seen':'stale'})[0]==404
    assert api('POST',base+'/comment',{'text':'No unauthorized comment'},token='wrong')[0]==401


def test_chat_page_cursor_and_manual_applied_route_do_not_forge_submission(system, api):
    system.dispatch('chat',text='A synthetic reply.',reply=True)
    status,page=api('GET','/chat/page?since=0')
    assert status==200 and page['last']==1 and len(page['messages'])==1
    assert api('GET','/chat/page?since=1')[1]['messages']==[]
    assert api('GET','/chat/page?since=invalid')[0]==400
    assert api('GET','/chat/page',token='wrong')[0]==401
    ready(system)
    assert api('POST','/postings/job-one/applied',{'by':'agent'})[0]==409
    assert api('POST','/postings/job-one/applied',{'by':'phone'})[0]==409
    assert system.record('job-one')['status']=='ready' and not system.browser.clicks
    system.browser.show_confirmation=False
    request_id = current_request(system)
    with pytest.raises(Refused) as uncertain:
        system.dispatch('submit','job-one', current_request_id=request_id)
    assert uncertain.value.code == 'SUBMISSION_UNCONFIRMED' and len(system.browser.clicks) == 1
    assert CurrentRequests(system.root).read(request_id)['applications']['job-one']['state'] == 'uncertain'
    system.browser.show_confirmation=True
    assert api('POST','/postings/job-one/applied',{'by':'phone'})[0]==200
    rec=api('GET','/postings/job-one')[1]
    assert rec['application']['state']=='submitted'
    assert rec['application']['days_since_submitted']==0
    assert all(isinstance(e['text'],str) and e['at'] for e in rec['application']['timeline'])
    assert system.browser.clicks==['Submit application']


def test_mixed_flat_motivation_evidence_is_repaired_by_source_and_old_missing_plan_retries(system):
    name='Why do you want to work at Example Company?'
    system.browser.fields=[dict(name=name,type='textarea',required=True,value='')]
    rec=system.record('job-one')
    company='Example Company builds inspection tools for research laboratories.'
    role_text='The team develops reliable robotic inspection systems.'
    summary='The role connects practical instrumentation and applied research.'
    rec.update(posting={'description':role_text},company_info={'what_they_do':company},summary_ai={'text':summary})
    system.save(rec)
    task=system.agents.task
    system.agents.task=lambda role,context:task(role,context) if role!='drafter' else {'value':None,'evidence':[]}
    system.dispatch('pick','job-one',decision='approved')
    with pytest.raises(Refused):system.dispatch('fill','job-one')
    plan=read_json(system.adir('job-one')/'plan.json')
    for row in plan['rows']:
        row.pop('draft_contract',None);row['material_dependent']=False
    write_json(system.adir('job-one')/'plan.json',plan)
    personal=[MATERIAL[:60],MATERIAL[10:80],MATERIAL[:90],MATERIAL.strip()]
    value='I built a sensor calibration tool. I am interested in these inspection systems.'
    flat={'value':value,'evidence':[company,role_text,*personal,summary]}
    calls=[]
    def draft(role,context):
        if role!='drafter':return task(role,context)
        calls.append(copy.deepcopy(context))
        if len(calls)==1:return flat
        assert context['revision']['draft']==flat
        return {'value':value,'claims':[
            dict(text='I built a sensor calibration tool.',scope='person',evidence=[personal[-1]]),
            dict(text='I am interested in these inspection systems.',scope='role',evidence=[company,role_text,summary]) ]}
    system.agents.task=draft
    system.dispatch('fill','job-one')
    assert system.review('job-one')['boxes'][0]['value']==value
    assert system.review('job-one')['boxes'][0]['source']=='draft'
    assert len(calls)==2 and sum(r=='reviewer' for r,c in system.agents.tasks)==2
    reviews = [context['filled_form'] for role, context in system.agents.tasks if role == 'reviewer']
    assert reviews[0]['rows'][0]['missing'] and reviews[1]['rows'][0]['value'] == value
    paths=questions.Paths(questions=system.root/'data/questions',postings=system.root/'data/postings',profile=system.root/'profile.yml',applications=system.root/'data/applications')
    assert not questions.list_q(paths,'open')
    assert not system.browser.clicks


def test_mixed_evidence_repair_is_bounded_and_never_accepts_role_quotes_for_person_claims(system):
    name='Explain your fit for this role'
    system.browser.fields=[dict(name=name,type='textarea',required=True,value='')]
    rec=system.record('job-one');rec['company_info']={'text':'Example Company builds reliable laboratory instruments.'};system.save(rec)
    calls=[];task=system.agents.task
    def draft(role,context):
        if role!='drafter':return task(role,context)
        calls.append(context)
        return {'value':'I have a doctoral degree.','evidence':[MATERIAL.strip(),rec['company_info']['text']]}
    system.agents.task=draft
    system.dispatch('pick','job-one',decision='approved')
    with pytest.raises(Refused):system.dispatch('fill','job-one')
    box=system.review('job-one')['boxes'][0]
    assert len(calls)==2 and box.get('missing') and box['state']=='pending'
    assert not any(write[0]==name for write in system.browser.writes)
    assert next(row for row in system.fill('job-one')['rows'] if row['name']==name).get('draft_note')


@pytest.mark.skipif(sys.platform != 'darwin', reason='Native Foundation protocol proof requires macOS')
def test_shipped_native_pairing_checks_the_actual_authenticated_screen_protocol(system, api, tmp_path, monkeypatch):
    import threading
    from http.server import ThreadingHTTPServer
    import screens
    import serve

    # Compile the actual Foundation boundary used by the shipped WKWebView shell.
    # The native runner never calls PairingStore or any Keychain operation.
    sources = CODE / 'base/app/Sources'
    source = (sources / 'CareerApp.swift').read_text()
    connection = tmp_path / 'ShellConnection.swift'
    connection.write_text('import Foundation\n' + source[source.index('enum ShellError:'):source.index('\nstruct ShellView:')])
    main = tmp_path / 'main.swift'
    main.write_text('''import Foundation
@main struct CheckShell {
    static func main() async throws {
        let origin = CommandLine.arguments[1], mode = CommandLine.arguments[2]
        let token = mode == "unauthorized" ? "wrong-fixture-token" : "synthetic-api-token"
        let pairing = Pairing(host: origin + "/api", token: token)
        let request = try pairing.request("screens")
        assert(request.url?.absoluteString == origin + "/api/screens")
        assert(request.value(forHTTPHeaderField: "Authorization") == "Bearer " + token)
        assert(pairing.webURL?.absoluteString == origin + "/web/")
        assert(Pairing(host: origin + "/web/api", token: token).webURL == pairing.webURL)
        assert(Pairing(host: origin + "/unrelated", token: token).serverURL == nil)
        assert(Pairing(host: origin + "/api?unexpected=value", token: token).serverURL == nil)
        do {
            try await pairing.checkProtocol()
            assert(mode == "valid")
        } catch ShellError.rejected {
            assert(mode == "unauthorized")
        } catch ShellError.incompatible {
            assert(mode == "incompatible")
        }
        print("Thin shell protocol: " + mode)
    }
}
''')
    binary = tmp_path / 'shell-protocol-tests'
    result = subprocess.run(['xcrun', 'swiftc', '-parse-as-library', '-module-cache-path', str(tmp_path / 'modules'),
        str(sources / 'Pairing.swift'), str(connection), str(main), '-o', str(binary)], text=True, capture_output=True)
    assert result.returncode == 0, result.stderr
    # api configures the real handler with fixture storage and bearer token.
    server = ThreadingHTTPServer(('127.0.0.1', 0), serve.Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
    try:
        origin = 'http://127.0.0.1:' + str(server.server_port)
        for mode in ('valid', 'unauthorized', 'incompatible'):
            if mode == 'incompatible': monkeypatch.setattr(screens, 'PROTOCOL', 2)
            result = subprocess.run([str(binary), origin, mode], text=True, capture_output=True, timeout=20)
            assert result.returncode == 0, result.stderr
            assert result.stdout.strip() == 'Thin shell protocol: ' + mode
        assert not system.browser.opened and not system.browser.clicks
    finally:
        server.shutdown(); server.server_close(); thread.join()
