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
    const msg={id:'wake',chat:'owner@lid',senders:['owner@lid'],text:'@tag-test-codex say hi'};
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
