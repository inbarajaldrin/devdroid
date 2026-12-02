require('../../../test-support/home.cjs');
// /usage --sign-in: every declared account signed in on the /usage machine, each step a pop-up on the owner's
// screen. Run against fake ssh, fake zenity, fake claude and fake codex; every email and token is invented.
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const http = require('node:http');
const { spawn, spawnSync } = require('node:child_process');

const scripts = path.resolve(__dirname, '../scripts');
const script = path.join(scripts, 'usage.py');
const skip = !['linux', 'darwin'].includes(process.platform);
const CODE = 'fixture-auth-code#fixture-state';
const DEVICE = 'FX12-AB345';
const SECRETS = ['fixture-auth-code', 'fixture-new-access', 'fixture-new-refresh', 'fixture-old-access', 'fixture-old-lab',
  'fixture-codex-new-access', 'fixture-codex-new-refresh', 'fixture-codex-old', DEVICE, 'oauth/authorize', 'codex/device'];

function py(source) {
  const result = spawnSync('python3', ['-I', '-c', `import sys, json\nsys.path.insert(0, ${JSON.stringify(scripts)})\n${source}`], { encoding: 'utf8' });
  assert.equal(result.status, 0, result.stderr);
  return JSON.parse(result.stdout);
}

const FAKE_SSH = `import os, sys, json
args = sys.argv[1:]; i = 0
while args[i].startswith('-'):
    i += 2 if args[i] in ('-o', '-p', '-i', '-l') else 1
open(os.environ['FAKE_LOG'], 'a').write(json.dumps({'tool': 'ssh', 'host': args[i], 'argv': sys.argv[1:]}) + '\\n')
env = dict(os.environ, HOME=os.environ['FAKE_REMOTE_HOME'], PATH=os.environ['FAKE_REMOTE_PATH'])
os.execve('/bin/sh', ['sh', '-c', ' '.join(args[i + 1:])], env)
`;
const FAKE_ZENITY = `import os, sys, json, time
argv = sys.argv[1:]
open(os.environ['FAKE_LOG'], 'a').write(json.dumps({'tool': 'zenity', 'argv': argv, 'display': os.environ.get('DISPLAY')}) + '\\n')
scenario = json.load(open(os.environ['FAKE_SCENARIO']))
def opt(name): return argv[argv.index(name) + 1] if name in argv else ''
def nth(key):
    file = os.path.join(os.environ['FAKE_STATE'], key.replace('/', '_'))
    n = int(open(file).read()) if os.path.exists(file) else 0
    open(file, 'w').write(str(n + 1))
    return n
if '--info' in argv and opt('--ok-label') != 'Cancel': sys.exit(0)
if '--forms' in argv:
    forms = scenario.get('forms', []); n = nth('forms')
    if n >= len(forms): sys.exit(1)
    print('\\t'.join(forms[n])); sys.exit(0)
answers = scenario.get('popups', {}).get(opt('--title') + ' ' + opt('--ok-label'), ['wait'])
answer = answers[min(nth(opt('--title') + opt('--ok-label')), len(answers) - 1)]
if answer == 'wait': time.sleep(120); sys.exit(0)
if answer == 'cancel': time.sleep(0.3); sys.exit(1)
print(answer); sys.exit(0)
`;
const FAKE_OSASCRIPT = `import os, sys, json, time
spec = json.load(sys.stdin)
open(os.environ['FAKE_LOG'], 'a').write(json.dumps({'tool':'osascript','argv':sys.argv[1:],'hint':spec['question'] if 'already has a /usage login' in spec['question'] else ''})+'\\n')
if not spec['fields'] and len(spec['buttons']) == 2: print(json.dumps({'status':'accepted','choice':'done','values':[]})); sys.exit(0)
scenario = json.load(open(os.environ['FAKE_SCENARIO']))
key = spec['title'] + (' Done' if spec['fields'] else ' Cancel')
file = os.path.join(os.environ['FAKE_STATE'], key.replace('/', '_'))
n = int(open(file).read()) if os.path.exists(file) else 0
open(file,'w').write(str(n+1))
answers = scenario.get('popups',{}).get(key,['wait'])
answer = answers[min(n,len(answers)-1)]
if answer == 'wait': time.sleep(120);sys.exit(0)
if answer == 'cancel': time.sleep(0.3);print(json.dumps({'status':'cancel','values':[]}));sys.exit(0)
if answer == 'timeout': print(json.dumps({'status':'timeout','values':[]}));sys.exit(0)
print(json.dumps({'status':'accepted','choice':'done','values':[answer]}))
`;
const FAKE_CLAUDE = `import os, sys, json, time
if any(os.environ.get(k) for k in ['ANTHROPIC_API_KEY','ANTHROPIC_AUTH_TOKEN','CLAUDE_CODE_OAUTH_TOKEN']): sys.exit(4)
open(os.environ['FAKE_LOG'], 'a').write(json.dumps({'tool': 'claude', 'argv': sys.argv[1:], 'tty': os.isatty(0)}) + '\\n')
if sys.argv[1:3] == ['auth', 'status']:
 try:
  info=json.load(open(os.path.join(os.environ['CLAUDE_CONFIG_DIR'],'.claude.json')))['oauthAccount']
  print(json.dumps({'loggedIn':True,'email':info['emailAddress'],'orgId':info.get('organizationUuid'),'orgName':info.get('organizationName'),'planTier':info.get('planTier'),'subscriptionType':info.get('subscriptionType')}))
 except: print('{}')
 sys.exit(0)
if sys.argv[1:3] != ['auth', 'login'] or not os.isatty(0): sys.exit(2)
folder = os.environ['CLAUDE_CONFIG_DIR']
name = os.path.basename(folder).lstrip('.').split('.signin-')[0]
scenario = json.load(open(os.path.join(os.environ['HOME'], 'fixture.json')))
link = 'https://claude.ai/oauth/authorize?code=true&client_id=fixture&state=fixture-state'
sys.stdout.write('\\x1b[?25l\\x1b]0;Claude Code\\x07Opening browser to sign in\\r\\nIf the browser didn\\'t open, visit: '
                 '\\x1b]8;;' + link + '\\x07' + link + '\\x1b]8;;\\x07\\r\\n\\r\\n\\x1b[1CPaste\\x1b[1Ccode\\x1b[1Chere\\x1b[1Cif\\x1b[1Cprompted\\x1b[1C>\\x1b[1C')
sys.stdout.flush()
code = sys.stdin.readline().strip()
if code != ${JSON.stringify(CODE)}: print('Invalid code'); sys.exit(1)
json.dump({'claudeAiOauth': {'accessToken': 'fixture-new-access', 'refreshToken': 'fixture-new-refresh', 'expiresAt': 4102444800000, 'subscriptionType': 'max'}}, open(os.path.join(folder, '.credentials.json'), 'w'))
org=scenario.get('organizations',{}).get(name,{'id':'org-'+scenario['emails'][name],'name':'Example organization'}) or {}
json.dump({'oauthAccount': {'emailAddress': scenario['emails'][name],'organizationUuid':org.get('id'),'organizationName':org.get('name'),'planTier':org.get('planTier'),'subscriptionType':org.get('subscriptionType')}}, open(os.path.join(folder, '.claude.json'), 'w'))
print('Login successful.')
`;
const FAKE_CODEX = `import os, sys, json, time, base64
if any(os.environ.get(k) for k in ['OPENAI_API_KEY','CODEX_API_KEY']): sys.exit(4)
home = os.environ['CODEX_HOME']
def email_of(file):
    part = json.load(open(file))['tokens']['id_token'].split('.')[1]
    return json.loads(base64.urlsafe_b64decode(part + '=' * (-len(part) % 4)))['email']
if sys.argv[1] == 'app-server':
    for line in sys.stdin:
        m = json.loads(line)
        if 'id' not in m: continue
        if m['method'] == 'account/read': result = {'account': {'type': 'chatgpt', 'email': email_of(os.path.join(home, 'auth.json')), 'planType': 'plus'}}
        elif m['method'] == 'account/rateLimits/read': result = {'rateLimits': {'primary': {'usedPercent': 12, 'windowDurationMins': 300}}}
        else: result = {}
        sys.stdout.write(json.dumps({'id': m['id'], 'result': result}) + '\\n'); sys.stdout.flush()
    sys.exit(0)
open(os.environ['FAKE_LOG'], 'a').write(json.dumps({'tool': 'codex', 'argv': sys.argv[1:], 'tty': os.isatty(0)}) + '\\n')
if sys.argv[1:3] != ['login', '--device-auth']: sys.exit(2)
name = os.path.basename(home).lstrip('.').split('.signin-')[0]
scenario = json.load(open(os.path.join(os.environ['HOME'], 'fixture.json')))
sys.stdout.write('Welcome to Codex\\r\\nFollow these steps to sign in with ChatGPT using device code authorization:\\r\\n\\r\\n'
                 '1. Open this link in your browser and sign in to your account\\r\\n   \\x1b[94mhttps://auth.openai.com/codex/device\\x1b[0m\\r\\n\\r\\n'
                 '2. Enter this one-time code \\x1b[90m(expires in 15 minutes)\\x1b[0m\\r\\n   \\x1b[94m${DEVICE}\\x1b[0m\\r\\n')
sys.stdout.flush()
time.sleep(scenario.get('delays', {}).get(name, 1.5))
workspace=scenario.get('workspaces',{}).get(name)
claims = base64.urlsafe_b64encode(json.dumps({'email': scenario['emails'][name], 'https://api.openai.com/auth':{'chatgpt_account_id':workspace}}).encode()).decode().rstrip('=')
os.makedirs(os.path.join(home, 'log'), exist_ok=True)
open(os.path.join(home, 'log', 'codex-login.log'), 'w').write('fake log')
json.dump({'tokens': {'id_token': 'e30.' + claims + '.sig', 'access_token': 'fixture-codex-new-access', 'refresh_token': 'fixture-codex-new-refresh'}}, open(os.path.join(home, 'auth.json'), 'w'))
print('Successfully logged in')
`;

function server() {
  const srv = http.createServer((req, res) => {
    const token = (req.headers.authorization || '').replace(/^Bearer /, '');
    const ok = ['fixture-new-access', 'fixture-old-access', 'fixture-old-lab'].includes(token);
    res.writeHead(ok ? 200 : 401, { 'content-type': 'application/json' });
    res.end(JSON.stringify(ok ? { limits: [{ group: 'session', percent: 10, resets_at: null }] } : {}));
  });
  return new Promise(resolve => srv.listen(0, '127.0.0.1', () => resolve({ srv, base: `http://127.0.0.1:${srv.address().port}` })));
}

function world(t, base, scenario) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'usage-signin-'));
  t.after(() => fs.rmSync(root, { recursive: true, force: true, maxRetries: 20, retryDelay: 100 }));
  const put = (rel, content, mode = 0o600) => { const file = path.join(root, rel); fs.mkdirSync(path.dirname(file), { recursive: true }); fs.writeFileSync(file, typeof content === 'string' ? content : JSON.stringify(content), { mode }); return file; };
  for (const [name, body] of [['ssh', FAKE_SSH], ['zenity', FAKE_ZENITY], ['osascript', FAKE_OSASCRIPT]]) put(`local-bin/${name}`, `#!/usr/bin/python3\n${body}`, 0o700);
  for (const [name, body] of [['claude', FAKE_CLAUDE], ['codex', FAKE_CODEX]]) put(`remote/.local/bin/${name}`, `#!/usr/bin/python3\n${body}`, 0o700);
  put('remote/.local/bin/security', '#!/bin/sh\nexit 44\n', 0o700);
  put('remote/fixture.json', scenario.remote);
  put('scenario.json', scenario.local);
  fs.mkdirSync(path.join(root, 'state'));
  fs.mkdirSync(path.join(root, 'local-home'));
  const env = { HOME: path.join(root, 'local-home'), PATH: `${path.join(root, 'local-bin')}:/usr/bin:/bin`, DISPLAY: ':99', LANG: 'C.UTF-8',
    FAKE_LOG: path.join(root, 'log.jsonl'), FAKE_STATE: path.join(root, 'state'), FAKE_SCENARIO: path.join(root, 'scenario.json'),
    FAKE_REMOTE_HOME: path.join(root, 'remote'), FAKE_REMOTE_PATH: `${path.join(root, 'remote/.local/bin')}:/usr/bin:/bin`,
    DEVDROID_USAGE_CLAUDE_BASE: base, DEVDROID_USAGE_CLAUDE_TOKEN_URL: `${base}/v1/oauth/token`,
    ANTHROPIC_API_KEY:'fixture-ambient-api-key', OPENAI_API_KEY:'fixture-ambient-api-key' };
  const remote = rel => path.join(root, 'remote', rel);
  const log = () => fs.existsSync(env.FAKE_LOG) ? fs.readFileSync(env.FAKE_LOG, 'utf8').trim().split('\n').map(l => JSON.parse(l)) : [];
  return { root, put, env, remote, log };
}

function run(args, env) {
  return new Promise(resolve => {
    const child = spawn('python3', [script, ...args], { env });
    let stdout = '', stderr = '';
    child.stdout.on('data', d => { stdout += d; });
    child.stderr.on('data', d => { stderr += d; });
    child.on('close', status => resolve({ status, stdout, stderr }));
    child.stdin.end();
  });
}

function leftovers(dir) {
  return fs.readdirSync(dir).filter(n => /\.signin-|\.previous-/.test(n));
}

function assertQuiet(result, log) {
  for (const secret of SECRETS) assert.ok(!result.stdout.includes(secret) && !result.stderr.includes(secret), `${secret} reached the output`);
  // The Claude code is never in any command line: not the pop-up's, not ssh's, not the login's.
  for (const entry of log) assert.ok(!JSON.stringify(entry.argv).includes('fixture-auth-code'), `${entry.tool} got the code in argv`);
}

test('sign-in: a link and a code are read from a login\'s terminal output, escapes and all', () => {
  const found = py(`import usage_signin as s
claude = '\\x1b[?25l\\x1b]0;Claude\\x07Opening browser\\r\\nIf the browser didn\\'t open, visit: \\x1b]8;;https://claude.ai/oauth/authorize?code=true&state=a-b_c\\x07https://claude.ai/oauth/authorize?code=true&state=a-b_c\\x1b]8;;\\x07\\r\\n\\x1b[1CPaste\\x1b[1Ccode here if prompted > '
codex = 'Welcome\\r\\n1. Open https://example.com/help first.\\r\\n   \\x1b[94mhttps://auth.openai.com/codex/device\\x1b[0m\\r\\n2. Enter this one-time code \\x1b[90m(expires in 15 minutes)\\x1b[0m\\r\\n   \\x1b[1;94mQW12-ER345\\x1b[0m\\r\\n'
print(json.dumps({'plain': s.plain(claude), 'claude': s.claude_link(s.plain(claude)), 'none': s.claude_link('visit https://claude.ai/ now'),
  'codex': s.codex_device(s.plain(codex)), 'early': s.codex_device(s.plain('1. Open \\x1b[94mhttps://auth.openai.com/codex/device\\x1b[0m\\r\\n'))}))`);
  assert.equal(found.claude, 'https://claude.ai/oauth/authorize?code=true&state=a-b_c');
  assert.match(found.plain, /\n Paste code here if prompted > $/);
  assert.equal(found.none, null);
  assert.deepEqual(found.codex, ['https://example.com/help', 'QW12-ER345']);
  assert.equal(found.early, null, 'no prompt before the code is printed');
});

test('sign-in: a refused Claude code reports Claude Code\'s own reason, without links or the code', () => {
  const found = py(`import usage_signin as s
out = 'Paste code here if prompted > fixture-auth-code#st\\r\\n\\x1b[31mCouldn\\'t log in: That code wasn\\'t accepted. It may be from an earlier sign-in attempt. See https://claude.ai/x\\x1b[0m\\r\\n'
print(json.dumps({'said': s.login_refusal(out), 'none': s.login_refusal('Signing in...')}))`);
  assert.equal(found.said, "That code wasn't accepted. It may be from an earlier sign-in attempt. See the link");
  assert.equal(found.none, null);
});

test('sign-in: whose login it is comes from the login itself, decoded here', t => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'usage-signin-id-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true, maxRetries: 20, retryDelay: 100 }));
  const claims = Buffer.from(JSON.stringify({ 'https://api.openai.com/profile': { email: 'Owner.Two@Example.com' } })).toString('base64url');
  fs.writeFileSync(path.join(dir, 'auth.json'), JSON.stringify({ tokens: { id_token: `e30.${claims}.sig`, access_token: 'fixture-codex-old' } }));
  fs.writeFileSync(path.join(dir, '.claude.json'), JSON.stringify({ oauthAccount: { emailAddress: 'owner.one@example.com' } }));
  const found = py(`import usage_signin as s
from pathlib import Path
d = ${JSON.stringify(dir)}
codex=s.usage.codex_profile(d)
print(json.dumps([codex.get('email'), s.usage.login_profile(Path(d),None).get('email'), s.same_email(codex.get('email'), 'owner.two@example.com'), s.same_email('', ''), s.usage.codex_profile('/nonexistent').get('email')]))`);
  assert.deepEqual(found, ['Owner.Two@Example.com', 'owner.one@example.com', true, false, null]);
});

test('sign-in: verified logins replace their folders through exchange or rename fallback and remove staging folders', t => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'usage-signin-swap-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true, maxRetries: 20, retryDelay: 100 }));
  const found = py(`import usage_signin as s, os
from pathlib import Path
d = Path(${JSON.stringify(dir)}); out = {}
for exchange in (True, False):
    folder, new = d / f'claude-{exchange}', d / f'.claude-{exchange}.signin-x'
    folder.mkdir(); (folder / 'old').write_text('old'); new.mkdir(); (new / 'new').write_text('new')
    s.swap_folder(new, folder, use_exchange=exchange)
    out[str(exchange)] = sorted(os.listdir(folder))
fresh = d / '.claude-fresh.signin-y'; fresh.mkdir(); (fresh / 'new').write_text('new')
s.swap_folder(fresh, d / 'claude-fresh')
out['fresh'] = sorted(os.listdir(d / 'claude-fresh'))
out['left'] = sorted(n for n in os.listdir(d) if not n.startswith('claude-'))
print(json.dumps(out))`);
  assert.deepEqual(found.True, ['new']);
  assert.deepEqual(found.False, ['new']);
  assert.deepEqual(found.fresh, ['new']);
  assert.deepEqual(found.left, []);
});

test('sign-in: undeclared accounts are requested in chat, with no collection form', { skip }, async t => {
  const { env, log } = world(t, 'http://127.0.0.1:9', {remote:{emails:{}},local:{}});
  const result = await run(['--sign-in','fixture-host'],env);
  assert.equal(result.status,1,result.stderr);
  assert.match(result.stdout,/(?:ask|request).*(?:owner|person).*chat/i);
  assert.ok(!log().some(e=>['zenity','osascript','claude','codex'].includes(e.tool)));
});

test('sign-in host: explicit and saved choices override the configured WhatsApp home', t => {
  const dir=fs.mkdtempSync(path.join(os.tmpdir(),'usage-host-'));t.after(()=>fs.rmSync(dir,{recursive:true,force:true}));
  const out=py(`import usage as u, usage_signin as s, os
from pathlib import Path
from unittest.mock import patch
d=Path(${JSON.stringify(dir)});(d/'config.json').write_text(json.dumps(dict(host='screen.invalid',homeHost='home.invalid')))
called=[]
def run(host,**kw): called.append(host);return 0
with patch.dict(os.environ,{'TEXT_HOME':str(d),'TEXT_ACCOUNT':'main'}),patch.object(s,'run',side_effect=run):
 args=['--settings',str(d/'settings.json'),'--sign-in']
 u.main(args)
 (d/'settings.json').write_text(json.dumps(dict(host='saved.invalid')))
 u.main(args);u.main(args+['explicit.invalid'])
 (d/'settings.json').unlink();(d/'config.json').write_text(json.dumps(dict(host='home.invalid',homeHost='home.invalid')))
 u.main(args)
print(json.dumps(called))`);
  assert.deepEqual(out,['home.invalid','saved.invalid','explicit.invalid','local']);
});

test('sign-in: both providers keep matching emails, discard mismatches, and preserve old logins on cancel', { skip }, async t => {
  const { srv, base } = await server(); t.after(()=>srv.close());
  const { env, put, remote, log } = world(t,base,{
    remote:{ emails:{'claude-main':'one@example.com','claude-wrong':'another@example.com','codex-main':'two@example.com','codex-wrong':'another@example.com','codex-cancel':'cancel@example.com'}, delays:{'codex-cancel':60}},
    local:{popups:{'Claude · one@example.com Done':[CODE], 'Claude · wrong@example.com Done':[CODE], 'Codex · cancel@example.com Cancel':['cancel']}}
  });
  const entries=[['claude','main','one@example.com'],['claude','wrong','wrong@example.com'],['codex','main','two@example.com'],['codex','wrong','wrong@example.com'],['codex','cancel','cancel@example.com']];
  put('remote/.devdroid/usage/accounts.json',{version:1,accounts:entries.map(([provider,name,email])=>({provider,email,[provider==='claude'?'login':'home']:`~/.devdroid/usage/${provider}-${name}`}))});
  const claims=email=>Buffer.from(JSON.stringify({email})).toString('base64url');
  for (const name of ['main','wrong']) {
    put(`remote/.devdroid/usage/claude-${name}/.credentials.json`,{claudeAiOauth:{accessToken:'fixture-old-access',expiresAt:4102444800000}});
    put(`remote/.devdroid/usage/claude-${name}/.claude.json`,{oauthAccount:{emailAddress:name==='main'?'one@example.com':'wrong@example.com'}});
    put(`remote/.devdroid/usage/codex-${name}/auth.json`,{tokens:{id_token:`e30.${claims(name==='main'?'two@example.com':'wrong@example.com')}.sig`,access_token:'fixture-codex-old'}});
  }
  put('remote/.devdroid/usage/claude-main/old-marker','old');
  put('remote/.devdroid/usage/codex-main/config.toml','model = "fixture"');
  const before=provider=>fs.readFileSync(remote(`.devdroid/usage/${provider}-wrong/${provider==='claude'?'.credentials.json':'auth.json'}`),'utf8');
  const originals=['claude','codex'].map(before);
  const result=await run(['--sign-in','fixture-host','--again'],env);
  assert.equal(result.status,2,result.stdout+result.stderr);
  assert.equal(JSON.parse(fs.readFileSync(remote('.devdroid/usage/claude-main/.credentials.json'))).claudeAiOauth.accessToken,'fixture-new-access');
  assert.ok(!fs.existsSync(remote('.devdroid/usage/claude-main/old-marker')));
  assert.equal(JSON.parse(fs.readFileSync(remote('.devdroid/usage/codex-main/auth.json'))).tokens.access_token,'fixture-codex-new-access');
  assert.equal(fs.readFileSync(remote('.devdroid/usage/codex-main/config.toml'),'utf8'),'model = "fixture"');
  assert.deepEqual(['claude','codex'].map(before),originals);
  assert.ok(!fs.existsSync(remote('.devdroid/usage/codex-cancel/auth.json')));
  assert.deepEqual(leftovers(remote('.devdroid/usage')),[]);
  assert.match(result.stdout,/2 of 5 accounts are ready/);
  for(const email of ['another@example.com','wrong@example.com'])assert.ok(result.stdout.includes(email));
  assert.match(result.stdout,/(?:discard|reject|mismatch)/i);
  assert.match(result.stdout,/cancel(?:led|ed)?.*(?:previous|existing|old).*(?:kept|preserv|retain)/i);
  assertQuiet(result,log());
  fs.writeFileSync(env.FAKE_LOG,'');
  const again=await run(['--sign-in','fixture-host'],env);
  assert.match(again.stdout,/Claude · one@example.com: already signed in/);
  assert.match(again.stdout,/Codex · two@example.com: already signed in/);
  assertQuiet(again,log());
});

test('sign-in: --add uses provider/email and invalid codes retry without exposing them', { skip }, async t => {
  const {env,remote,log}=world(t,'http://127.0.0.1:9',{
    remote:{emails:{}},local:{popups:{'Claude · one@example.com Done':['wrong code','fixture-wrong-code']}}
  });
  const result=await run(['--sign-in','fixture-host','--add','claude:one@example.com'],env);
  assert.equal(result.status,2,result.stdout+result.stderr);
  assert.match(result.stdout,/(?:invalid|not a).*code/i);
  assert.match(result.stdout,/Claude.*(?:not accept|reject|invalid)/i);
  const accounts=JSON.parse(fs.readFileSync(remote('.devdroid/usage/accounts.json'))).accounts;
  assert.equal(accounts[0].email,'one@example.com');assert.equal(accounts[0].label,undefined);
  assert.ok(accounts[0].login.includes('/logins/claude-'));
  assert.ok(!result.stdout.includes('fixture-wrong-code'));
  assertQuiet(result,log());
});

for(const provider of ['claude','codex']) test(`sign-in organizations: ${provider} refuses clashes and records a different organization in the selected slot`, {skip}, async t=>{
  const {srv,base}=await server();t.after(()=>srv.close());
  const email='same@example.com';
  const scenario={remote:{emails:{[provider+'-first']:email,[provider+'-second']:email},organizations:{[provider+'-second']:{id:'org-first',name:'First organization'}},workspaces:{[provider+'-second']:'org-first'}},local:{popups:{['Claude · '+email+' Done']:[CODE]}}};
  const {env,put,remote,log}=world(t,base,scenario);
  const field=provider==='claude'?'login':'home';
  const accountFile=put('remote/.devdroid/usage/accounts.json',{version:1,accounts:[
    {provider,email,[field]:`~/.devdroid/usage/${provider}-first`},
    {provider,email,slot:2,[field]:`~/.devdroid/usage/${provider}-second`}
  ]});
  const claims=Buffer.from(JSON.stringify({email,'https://api.openai.com/auth':{chatgpt_account_id:'org-first'}})).toString('base64url');
  if(provider==='claude'){
    put('remote/.devdroid/usage/claude-first/.credentials.json',{claudeAiOauth:{accessToken:'fixture-old-access',expiresAt:4102444800000}});
    put('remote/.devdroid/usage/claude-first/.claude.json',{oauthAccount:{emailAddress:email,organizationUuid:'org-first',organizationName:'First organization'}});
    put('remote/.devdroid/usage/claude-second/.credentials.json',{claudeAiOauth:{accessToken:'fixture-old-access',expiresAt:4102444800000}});
    put('remote/.devdroid/usage/claude-second/.claude.json',{oauthAccount:{emailAddress:email,organizationUuid:'org-second-old',organizationName:'Old second organization'}});
  }else{
    put('remote/.devdroid/usage/codex-first/auth.json',{tokens:{id_token:`e30.${claims}.sig`,access_token:'fixture-codex-old'}});
    put('remote/.devdroid/usage/codex-second/auth.json',{tokens:{id_token:`e30.${claims}.sig`,access_token:'fixture-codex-old'}});
  }
  const loginFile=remote(`.devdroid/usage/${provider}-second/${provider==='claude'?'.credentials.json':'auth.json'}`);
  const before=fs.readFileSync(loginFile,'utf8');const declarationBefore=fs.readFileSync(accountFile,'utf8');
  const clash=await run(['--sign-in','fixture-host','--account',`${provider}:${email}#2`,'--again'],env);
  assert.equal(clash.status,2,clash.stdout+clash.stderr);
  assert.match(clash.stdout,/same (?:organization|org)/i);assert.ok(clash.stdout.includes(email));
  assert.match(clash.stdout,/other (?:organization|org)/i);
  assert.equal(fs.readFileSync(loginFile,'utf8'),before);
  assert.equal(fs.readFileSync(accountFile,'utf8'),declarationBefore);
  if(provider==='claude'){
    const hints=log().filter(e=>e.tool==='osascript').map(e=>e.hint).filter(Boolean);
    if(process.platform==='darwin')assert.ok(hints.some(h=>h.includes('First organization')&&h.includes('Pick the other organization')));
    else assert.ok(log().some(e=>e.tool==='zenity'&&e.argv.some(v=>v.includes('First organization')&&v.includes('Pick the other organization'))));
  }
  assertQuiet(clash,log());
  scenario.remote.organizations[provider+'-second']={id:'org-second',name:'Company organization',subscriptionType:'enterprise'};
  scenario.remote.workspaces[provider+'-second']='org-second';
  put('remote/fixture.json',scenario.remote);
  const success=await run(['--sign-in','fixture-host','--account',`${provider}:${email}#2`,'--again'],env);
  assert.equal(success.status,0,success.stdout+success.stderr);
  const stored=JSON.parse(fs.readFileSync(accountFile));
  assert.equal(stored.accounts[0].orgId,undefined);
  assert.equal(stored.accounts[1].slot,2);assert.equal(stored.accounts[1].orgId,'org-second');
  assert.equal(stored.accounts[1].orgName,provider==='claude'?'Company organization':null);
  const logins=log().filter(e=>e.tool===provider&&e.argv.includes('login'));
  assert.equal(logins.length,2,'only the selected slot attempts sign-in');
  assertQuiet(success,log());
});

test('sign-in organizations: an unidentified existing Claude organization blocks another slot before login', t=>{
  const dir=fs.mkdtempSync(path.join(os.tmpdir(),'usage-org-unknown-'));t.after(()=>fs.rmSync(dir,{recursive:true,force:true}));
  const out=py(`import usage_signin as s, queue
from pathlib import Path
from unittest.mock import patch
d=Path(${JSON.stringify(dir)})
old=dict(provider='claude',email='same@example.com',login=str(d/'old'));Path(old['login']).mkdir();(Path(old['login'])/'.credentials.json').write_text('{}')
new=dict(provider='claude',email='same@example.com',slot=2,login=str(d/'new'))
with patch.object(s,'claude_binary',return_value='/fixture/claude'),patch.object(s,'profile_of',return_value={'email':'same@example.com'}),patch.object(s,'Terminal') as terminal:
 result=s.sign_in(new,queue.Queue(),lambda event:None,[old,new])
 print(json.dumps(dict(ok=result['ok'],reason=result['reason'],started=terminal.called)))`);
  assert.equal(out.ok,false);assert.equal(out.started,false);assert.match(out.reason,/could not identify the organization/);
});

test('sign-in organizations: slots with no login yet never block each other', t=>{
  const dir=fs.mkdtempSync(path.join(os.tmpdir(),'usage-org-empty-'));t.after(()=>fs.rmSync(dir,{recursive:true,force:true}));
  const out=py(`import usage_signin as s
from pathlib import Path
from unittest.mock import patch
d=Path(${JSON.stringify(dir)})
first=dict(provider='claude',email='same@example.com',slot=1,login=str(d/'first'));Path(first['login']).mkdir();(Path(first['login'])/'.claude.json').write_text('{}')
second=dict(provider='claude',email='same@example.com',slot=2,login=str(d/'second'))
with patch.object(s,'profile_of',return_value={}),patch.object(s.sys,'platform','linux'):
 print(json.dumps(dict(found=s.other_organizations(second,[first,second]),has=s.has_claude_login(Path(first['login'])))))`);
  assert.deepEqual(out.found,[]);assert.equal(out.has,false);
});

test('pop-up forms: macOS NSAlert data, Linux clickable links, timeout and Cancel are distinct', () => {
  const out=py(`import usage_signin as u, io
from unittest.mock import patch
class Popup:
 def __init__(self,out='',code=0): self.stdout=io.StringIO(out);self.returncode=code
 def wait(self): return self.returncode
with patch('shutil.which',return_value='/fixture/tool'):
 mac=u.Screen(platform='darwin');linux=u.Screen(platform='linux',env={'DISPLAY':':99'})
 calls=[]
 def start(argv,content=None): calls.append([argv,json.loads(content) if content else None]);return Popup()
 mac._start=start;linux._start=start
 mac.code('Claude','person@example.com','https://example.invalid/sign-in')
 mac.device('Codex','person@example.com','https://example.invalid/sign-in','example-only')
 linux.code('Claude','person@example.com','https://example.invalid/sign-in?a=1&b=2')
 linux.device('Codex','person@example.com','https://example.invalid/sign-in','example-only')
 replies=[mac.outcome(Popup(json.dumps(x))) for x in [dict(status='accepted',choice='done',values=['fixture-returned']),dict(status='timeout',values=[]),dict(status='cancel',values=[]),dict(status='accepted',choice='done',values=[])]]
 replies += [linux.outcome(Popup('',c)) for c in [5,1,9]]
 print(json.dumps(dict(calls=calls,replies=replies)))`);
  const [claude,codex,linuxClaude,linuxCodex]=out.calls;
  assert.ok(claude[0][1].endsWith('usage-alert.applescript'));
  assert.equal(claude[1].fields[0].label,'Sign-in code');assert.equal(claude[1].fields[0].value,'');
  assert.deepEqual(claude[1].buttons,[{id:'done',label:'Done'},{id:'cancel',label:'Cancel'}]);
  assert.deepEqual(codex[1].fields,[]);assert.match(codex[1].body,/example-only/);
  assert.deepEqual(codex[1].buttons,[{id:'cancel',label:'Cancel'}]);
  assert.ok(linuxClaude[0].some(s=>s.includes('<a href=')) && linuxCodex[0].some(s=>s.includes('<a href=')));
  assert.deepEqual(out.replies,[['text','fixture-returned'],['timeout'],['cancel'],['error'],['timeout'],['cancel'],['error']]);
});

test('macOS: every /usage AppleScript compiles', {skip:process.platform!=='darwin'}, t => {
  const home=fs.mkdtempSync(path.join(os.tmpdir(),'usage-compile-'));t.after(()=>fs.rmSync(home,{recursive:true,force:true}));
  const files=fs.readdirSync(scripts).filter(f=>f.endsWith('.applescript')&&f.startsWith('usage'));
  assert.ok(files.length);
  for(const file of files){const r=spawnSync('osacompile',['-o',path.join(home,file+'.scpt'),path.join(scripts,file)],{encoding:'utf8'});assert.equal(r.status,0,r.stderr);}
});

test('sign-in: a macOS staging keychain login is retained only after its email matches', t => {
  const dir=fs.mkdtempSync(path.join(os.tmpdir(),'usage-keychain-'));t.after(()=>fs.rmSync(dir,{recursive:true,force:true}));
  const out=py(`import usage_signin as s, queue
from pathlib import Path
from unittest.mock import patch
root=Path(${JSON.stringify(dir)})
class Process:
 returncode=0
 def poll(self): return 0
 def wait(self): return 0
class Terminal:
 def __init__(self,argv,env,cwd):
  self.process=Process()
  (Path(cwd)/'.claude.json').write_text(json.dumps({'oauthAccount':{'emailAddress':actual,'organizationUuid':'org-fixture','organizationName':'Fixture organization'}}))
 def wait_for(self,*args): return 'https://example.invalid/authorize'
 def close(self): pass
calls=[]
def security(argv,**kw):
 if 'delete-generic-password' in argv: calls.append(argv)
 return type('Result',(),{'returncode':0})()
answers=[]
for match in (True,False):
 actual='declared@example.com' if match else 'different@example.com'
 folder=root/str(match);folder.mkdir();(folder/'old').write_text('keep')
 oauth={'accessToken':'fixture-access','refreshToken':'fixture-refresh'}
 with patch.object(s,'Terminal',Terminal),patch.object(s,'claude_binary',return_value='/fixture/claude'),patch.object(s.sys,'platform','darwin'),patch.object(s.shutil,'which',return_value='/fixture/security'),patch.object(s.usage,'login_credentials',return_value=(oauth,'keychain')),patch.object(s.subprocess,'run',side_effect=security):
  result=s.sign_in(dict(provider='claude',email='declared@example.com',login=str(folder)),queue.Queue(),lambda event:None)
 answers.append(dict(ok=result['ok'],old=(folder/'old').exists(),kept=(folder/'.credentials.json').exists()))
print(json.dumps(dict(answers=answers,services=[argv[-1] for argv in calls],left=[p.name for p in root.iterdir() if p.name.startswith('.')])) )`);
  assert.deepEqual(out.answers,[{ok:true,old:false,kept:true},{ok:false,old:true,kept:false}]);
  assert.equal(out.services.length,2);
  assert.ok(out.services.every(s=>/^Claude Code-credentials-[0-9a-f]{8}$/.test(s)));
  assert.deepEqual(out.left,[]);
});
