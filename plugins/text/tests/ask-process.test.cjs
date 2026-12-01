const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { Ask } = require('../engine/lib/ask.cjs');
const { Engine } = require('../engine/lib/engine.cjs');
const { write } = require('../engine/lib/store.cjs');
test('asleep tags use real /ask and Codex CLI parsing, receipts and held failures with a fake server',async t=>{
  const {promisify}=require('node:util'),execute=promisify(require('node:child_process').execFile);
  const askFile=path.resolve(__dirname,'../../session-tools/skills/ask/scripts/ask.py');
  for(const failure of ['', 'deleted', 'systemError'])await t.test(failure || 'accepted',async t=>{
    const directory=fs.mkdtempSync(path.join(os.tmpdir(),'text-asleep-'));t.after(()=>fs.rmSync(directory,{recursive:true,force:true}));
    const script=path.join(directory,'fake-server.py'),sid='11111111-1111-4111-8111-111111111111';
    fs.writeFileSync(script,`import importlib.util,json,socket,sys,types
from pathlib import Path
from unittest.mock import patch
root=Path(__file__).parent
def load(name,file):
    spec=importlib.util.spec_from_file_location(name,file)
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
ask=load('ask',${JSON.stringify(askFile)})
codex=load('codex',Path(ask.__file__).parent/'codex/send_to_codex_session.py')
sid=${JSON.stringify(sid)}
failure=${JSON.stringify(failure)}
class Server:
    socket_path=root/'fake.sock'
    def request(self,method,params):
        with (root/'requests.jsonl').open('a') as f: f.write(json.dumps([method,params])+'\\n')
        if method=='thread/list': return {'data':[{'id':sid,'cwd':'/w/tag-test','updatedAt':2000000000,'status':{'type':'notLoaded'}}]}
        if method=='thread/resume':
            if failure=='deleted': raise codex.RequestError(method,{'code':-32600,'message':'thread was deleted'})
            return {'thread':{'id':sid,'status':{'type':failure or 'idle'}}}
        if method=='turn/start': return {'turn':{'id':'fake-turn','status':'inProgress'}}
        raise AssertionError(method)
    def close(self): pass
def backend(command,*args,**kwargs):
    assert command[1]==str(ask.codex_helper_path()),command
    with patch.object(sys,'argv',command[1:]):
        try: codex.main()
        except codex.ProtocolError as error:
            print('ERROR: '+str(error),file=sys.stderr)
            return types.SimpleNamespace(returncode=1)
    return types.SimpleNamespace(returncode=0)
sys.modules['codex_move']=types.SimpleNamespace(moved_destination=lambda _:None,Refused=RuntimeError)
with patch.object(ask,'ensure_codex_daemon'),patch.object(ask.subprocess,'run',side_effect=backend),patch.object(codex,'connect_app_server',return_value=Server()),patch.object(codex,'daemon_identity',return_value={}),patch.object(socket,'socket',side_effect=AssertionError('real socket forbidden')):
    ask.main()
`);
    const rulesFile=path.join(directory,'rules.json');write(rulesFile,{version:1,rules:[]});
    const sends=[],ask=new Ask({script,directory});ask.inspect=async()=>({});
    const e=new Engine({config:{host:'test',homeHost:'test',ownerChat:'owner@lid',owners:['owner@lid'],aiPrefix:'AI: '},rulesFile,stateFile:path.join(directory,'state.json'),ask,
      wa:{messageId:require('./native-id.cjs').nativeId,resolve:async c=>c,send:async(chat,text)=>sends.push({chat,text})}});
    e.agentExecute=async(bin,args,options)=>bin==='claude'?{stdout:'[]'}:execute(bin,args,options);
    const msg={id:'wake',chat:'owner@lid',senders:['owner@lid'],text:'@tag-test say hi'};
    if(failure){
      await assert.rejects(e.receive(msg),error=>error.code==='ASK_FAILED' && error.notDelivered && error.message.includes(failure==='deleted'?'thread was deleted':failure));
      const failures=Object.values(e.state.failures);assert.equal(failures.length,1);assert.equal(failures[0].status,'held');
      assert.ok(sends.some(s=>s.text.includes(failure==='deleted'?'thread was deleted':failure)));
    }else{
      await e.receive(msg);assert.equal(Object.values(e.state.deliveries)[0].status,'accepted');
      assert.equal(Object.keys(e.state.failures).length,0);
    }
    await e.receive(msg);
    const requests=fs.readFileSync(path.join(directory,'requests.jsonl'),'utf8').trim().split('\n').map(JSON.parse);
    assert.equal(requests.filter(([m])=>m==='thread/resume').length,1);
    assert.equal(requests.filter(([m])=>m==='turn/start').length,failure?0:1);
    assert.ok(!requests.some(([m])=>m==='thread/start'));
  });
});
test('recent done and stopped Claude sessions list as asleep and wake their exact UUID through /ask',async t=>{
  const askFile=path.resolve(__dirname,'../../session-tools/skills/ask/scripts/ask.py');
  for(const state of ['done','stopped'])await t.test(state,async t=>{
    const directory=fs.mkdtempSync(path.join(os.tmpdir(),'text-claude-wake-'));t.after(()=>fs.rmSync(directory,{recursive:true,force:true}));
    const script=path.join(directory,'fake-claude.py'),sid='44444444-4444-4444-8444-444444444444',now=Date.parse('2026-12-01T12:00:00Z');
    fs.writeFileSync(script,`import importlib.util,json,socket,sys,types
from pathlib import Path
from unittest.mock import patch
root=Path(__file__).parent
spec=importlib.util.spec_from_file_location('ask',${JSON.stringify(askFile)})
ask=importlib.util.module_from_spec(spec)
spec.loader.exec_module(ask)
sid=${JSON.stringify(sid)}
row={'sessionId':sid,'name':'tag-test-claude','cwd':str(root),'state':${JSON.stringify(state)}}
opened=dict(row,messagingSocketPath=str(root/'fake.sock'))
launched=False
def record(event):
    with (root/'events.jsonl').open('a') as f: f.write(json.dumps(event)+'\\n')
def launch(command,**kwargs):
    global launched
    assert command[:6]==['claude','--bg','--resume',sid,'--name','tag-test-claude'],command
    assert len(command)==8 and command[6]=='--allowedTools' and command[7].startswith('Bash(node ') and command[7].endswith(' respond --stdin)'),command
    assert kwargs['cwd']==str(root),kwargs
    launched=True
    record(['resume',command])
    return types.SimpleNamespace(returncode=0,stdout='backgrounded',stderr='')
def send(sock,text):
    assert launched and sock==opened['messagingSocketPath']
    record(['inbox',sock,text])
    return True,'fake inbox'
def forbid_launch(*args,**kwargs):
    raise AssertionError('real process launch forbidden')
ask.subprocess.Popen=forbid_launch
with patch.object(ask.Path,'home',return_value=root),patch.object(ask.tempfile,'gettempdir',return_value=str(root)),patch.object(ask,'native_roster',return_value=[]),patch.object(ask,'native_self_identity',return_value=None),patch.object(ask,'session_continuation',return_value=row),patch.object(ask,'moved_away',return_value=None),patch.object(ask,'session_last_settings',return_value=(str(root),None,None)),patch.object(ask,'session_process_running',return_value=False),patch.object(ask,'session_inbox',side_effect=lambda _:opened if launched else None),patch.object(ask,'set_job_state_aside',return_value=None),patch.object(ask,'carry_crons',return_value=None),patch.object(ask,'_local_session_files',return_value=[]),patch.object(ask.subprocess,'run',side_effect=launch),patch.object(ask,'direct_socket_send',side_effect=send),patch.object(socket,'socket',side_effect=AssertionError('real socket forbidden')):
    ask.main()
`);
    const rulesFile=path.join(directory,'rules.json');write(rulesFile,{version:1,rules:[]});
    const ask=new Ask({script,directory});ask.inspect=async()=>({});
    const e=new Engine({config:{host:'test',homeHost:'test',ownerChat:'owner@lid',owners:['owner@lid'],aiPrefix:'AI: '},rulesFile,stateFile:path.join(directory,'state.json'),ask,
      wa:{messageId:require('./native-id.cjs').nativeId,resolve:async c=>c,send:async()=>({})}});
    e.now=()=>now;e.agentExecute=async(bin,args)=>{
      if(bin==='claude'){assert.deepEqual(args,['agents','--json','--all']);return {stdout:JSON.stringify([{sessionId:sid,name:'tag-test-claude',cwd:directory,state,updatedAt:now-3600000}])};}
      assert.equal(bin,'python3');assert.ok(args.includes('--list'));return {stdout:'[]'};
    };
    const list=await e.request({cmd:'agents'});assert.match(list.text,/@tag-test-claude\s+Claude\s+asleep/);
    const msg={id:'wake',chat:'owner@lid',senders:['owner@lid'],text:'@tag-test-claude say hi'};
    await e.receive(msg);await e.receive(msg);
    const events=fs.readFileSync(path.join(directory,'events.jsonl'),'utf8').trim().split('\n').map(JSON.parse);
    assert.deepEqual(events.map(e=>e[0]),['resume','inbox']);assert.match(events[1][2],/say hi/);
    const delivery=Object.values(e.state.deliveries)[0];assert.equal(delivery.target.id,sid);assert.equal(delivery.status,'accepted');
    assert.equal(Object.keys(e.state.failures).length,0);
  });
});
test('engine invokes real Python fake /ask process; home survives engine restart', async t => {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'text-process-')); t.after(() => fs.rmSync(directory, { recursive: true, force: true }));
  const script = path.join(directory, 'fake-ask.py');
  fs.writeFileSync(script, `import sys,json\nfrom pathlib import Path\na=sys.argv[1:]\np=Path(__file__).parent\nwith (p/'calls.jsonl').open('a') as f: f.write(json.dumps({'args':a,'prompt':Path(a[a.index('--prompt-file')+1]).read_text()})+'\\n')\nPath(a[a.index('--metadata')+1]).write_text(json.dumps({'threadId':'11111111-1111-4111-8111-111111111111','status':'accepted'}))\nPath(a[a.index('--outcome')+1]).write_text(json.dumps({'version':1,'kind':'accepted','code':'ENQUEUED'}))\n`);
  const rulesFile = path.join(directory, 'rules.json');
  write(rulesFile, { version: 1, rules: [{ chat: 'project@g.us', private: true, target: { kind: 'home', agent: 'codex', homeKey:'fixture-choice', rolePrompt:'Instructions chosen in the fixture setup conversation.', permissions:{sandbox:'read-only',approvalPolicy:'on-request'}, host: 'test', cwd: '/project' }, triggers: { every: true } }] });
  const options = { config: { host: 'test', homeHost: 'test', ownerChat: 'owner@lid', owners: ['owner@lid'], aiPrefix: 'AI: ' }, rulesFile,
    stateFile: path.join(directory, 'state.json'), wa: { messageId:require('./native-id.cjs').nativeId, resolve: async c => c, send: async (_c, _t, opts) => ({ key: { id: opts.id } }) }, ask: new Ask({ script, directory }) };
  const makeEngine=()=>{const e=new Engine(options);e.agentExecute=async()=>({stdout:'[]'});return e;};
  await makeEngine().receive({ id: 'one', chat: 'project@g.us', senders: ['owner@lid'], text: '`$HOME` $(literal)' });
  await makeEngine().receive({ id: 'two', chat: 'project@g.us', senders: ['owner@lid'], text: 'follow up' });
  const calls = fs.readFileSync(path.join(directory, 'calls.jsonl'), 'utf8').trim().split('\n').map(JSON.parse);
  assert.equal(calls.length, 2); assert.ok(calls[0].args.includes('--start')); assert.ok(!calls[1].args.includes('--start'));
  assert.ok(calls[1].args.includes('11111111-1111-4111-8111-111111111111')); assert.match(calls[0].prompt, /\$\(literal\)/);
  const restarted = makeEngine();
  const notification = await restarted.request({ cmd: 'send', chat: 'owner@lid', message: 'done', target: { kind: 'live', agent: 'codex', host: 'test', id: '11111111-1111-4111-8111-111111111111' } });
  assert.equal(restarted.state.sent[notification.id].target.kind, 'home');
});
