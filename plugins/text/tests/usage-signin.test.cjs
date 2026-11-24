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
const skip = process.platform === 'linux' ? false : 'the fakes need a Linux pty';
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
if '--info' in argv: sys.exit(0)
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
const FAKE_CLAUDE = `import os, sys, json, time
open(os.environ['FAKE_LOG'], 'a').write(json.dumps({'tool': 'claude', 'argv': sys.argv[1:], 'tty': os.isatty(0)}) + '\\n')
if sys.argv[1:3] == ['auth', 'status']: print('{}'); sys.exit(0)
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
json.dump({'oauthAccount': {'emailAddress': scenario['emails'][name]}}, open(os.path.join(folder, '.claude.json'), 'w'))
print('Login successful.')
`;
const FAKE_CODEX = `import os, sys, json, time, base64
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
claims = base64.urlsafe_b64encode(json.dumps({'email': scenario['emails'][name]}).encode()).decode().rstrip('=')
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
  for (const [name, body] of [['ssh', FAKE_SSH], ['zenity', FAKE_ZENITY]]) put(`local-bin/${name}`, `#!/usr/bin/python3\n${body}`, 0o700);
  for (const [name, body] of [['claude', FAKE_CLAUDE], ['codex', FAKE_CODEX]]) put(`remote/.local/bin/${name}`, `#!/usr/bin/python3\n${body}`, 0o700);
  put('remote/fixture.json', scenario.remote);
  put('scenario.json', scenario.local);
  fs.mkdirSync(path.join(root, 'state'));
  fs.mkdirSync(path.join(root, 'local-home'));
  const env = { HOME: path.join(root, 'local-home'), PATH: `${path.join(root, 'local-bin')}:/usr/bin:/bin`, DISPLAY: ':99', LANG: 'C.UTF-8',
    FAKE_LOG: path.join(root, 'log.jsonl'), FAKE_STATE: path.join(root, 'state'), FAKE_SCENARIO: path.join(root, 'scenario.json'),
    FAKE_REMOTE_HOME: path.join(root, 'remote'), FAKE_REMOTE_PATH: `${path.join(root, 'remote/.local/bin')}:/usr/bin:/bin`,
    DEVDROID_USAGE_CLAUDE_BASE: base, DEVDROID_USAGE_CLAUDE_TOKEN_URL: `${base}/v1/oauth/token` };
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

test('sign-in: whose login it is comes from the login itself, decoded here', t => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'usage-signin-id-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true, maxRetries: 20, retryDelay: 100 }));
  const claims = Buffer.from(JSON.stringify({ 'https://api.openai.com/profile': { email: 'Owner.Two@Example.com' } })).toString('base64url');
  fs.writeFileSync(path.join(dir, 'auth.json'), JSON.stringify({ tokens: { id_token: `e30.${claims}.sig`, access_token: 'fixture-codex-old' } }));
  fs.writeFileSync(path.join(dir, '.claude.json'), JSON.stringify({ oauthAccount: { emailAddress: 'owner.one@example.com' } }));
  const found = py(`import usage_signin as s
d = ${JSON.stringify(dir)}
print(json.dumps([s.codex_email(d), s.claude_email(d), s.same_email(s.codex_email(d), 'owner.two@example.com'), s.same_email('', ''), s.codex_email('/nonexistent')]))`);
  assert.deepEqual(found, ['Owner.Two@Example.com', 'owner.one@example.com', true, false, null]);
});

test('sign-in: a new login replaces the folder in one step, and the previous one stays until then', t => {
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

test('sign-in: with nothing declared it asks for the accounts, writes them, and signs each in through pop-ups', { skip }, async t => {
  const { srv, base } = await server();
  t.after(() => srv.close());
  const { env, remote, log } = world(t, base, {
    remote: { emails: { 'claude-main': 'owner.one@example.com', 'codex-personal': 'owner.two@example.com' } },
    // The first answer is the untouched link, so the code pop-up is shown again.
    local: { forms: [['Claude', 'main', 'owner.one@example.com'], ['Codex', 'personal', 'owner.two@example.com']],
      popups: { 'Claude · main Sign in': ['https://claude.ai/oauth/authorize?code=true&client_id=fixture&state=fixture-state', CODE] } },
  });
  const result = await run(['--sign-in', 'dual-a4500'], env);
  assert.equal(result.status, 0, result.stdout + result.stderr);
  const declared = JSON.parse(fs.readFileSync(remote('.devdroid/usage/accounts.json'), 'utf8'));
  assert.deepEqual(declared.accounts, [
    { provider: 'claude', label: 'main', email: 'owner.one@example.com', login: '~/.devdroid/usage/claude-main' },
    { provider: 'codex', label: 'personal', email: 'owner.two@example.com', home: '~/.devdroid/usage/codex-personal' }]);
  assert.equal(fs.statSync(remote('.devdroid/usage/accounts.json')).mode & 0o777, 0o600);
  assert.equal(JSON.parse(fs.readFileSync(remote('.devdroid/usage/claude-main/.credentials.json'))).claudeAiOauth.accessToken, 'fixture-new-access');
  assert.equal(JSON.parse(fs.readFileSync(remote('.devdroid/usage/codex-personal/auth.json'))).tokens.access_token, 'fixture-codex-new-access');
  assert.deepEqual(leftovers(remote('.devdroid/usage')), []);
  assert.match(result.stdout, /2 of 2 accounts are ready for \/usage\./);
  assert.match(result.stdout, /ready — Claude · main: signed in \(own…one@example\.com\)/);
  assert.match(result.stdout, /ready — Codex · personal: signed in \(own…two@example\.com\)/);
  assert.match(result.stdout, /\nClaude · main( \([^)]*\))?: 5-hour 10%/, 'a first reading follows');
  assert.match(result.stdout, /\nCodex · personal \(own…two@example\.com · Plus\): 5-hour 12%/);
  const entries = log();
  assert.ok(entries.some(e => e.tool === 'ssh' && e.host === 'dual-a4500'));
  const popups = entries.filter(e => e.tool === 'zenity');
  assert.ok(popups.every(p => p.display === ':99'));
  const claudePopups = popups.filter(p => p.argv.includes('Claude · main') && p.argv.includes('Sign in'));
  assert.equal(claudePopups.length, 2);
  assert.ok(claudePopups[0].argv.includes('https://claude.ai/oauth/authorize?code=true&client_id=fixture&state=fixture-state'));
  const codexPopup = popups.find(p => p.argv.includes('Codex · personal'));
  assert.ok(codexPopup.argv.includes('https://auth.openai.com/codex/device') && codexPopup.argv.some(a => a.includes(DEVICE)));
  assert.ok(popups.some(p => p.argv.includes('--info')), 'one summary pop-up');
  const logins = entries.filter(e => e.tool === 'claude' && e.argv[1] === 'login').concat(entries.filter(e => e.tool === 'codex'));
  assert.ok(logins.length === 2 && logins.every(e => e.tty), 'each login runs in a terminal');
  assertQuiet(result, entries);
});

test('sign-in: a login of another account is discarded and the previous one kept; a cancelled one changes nothing', { skip }, async t => {
  const { srv, base } = await server();
  t.after(() => srv.close());
  const { env, put, remote, log } = world(t, base, {
    remote: { emails: { 'claude-main': 'owner.one@example.com', 'claude-lab': 'someone.else@example.net',
      'codex-personal': 'owner.two@example.com', 'codex-team': 'someone.else@example.net', 'codex-spare': 'owner.two@example.com' },
    delays: { 'codex-spare': 60 } },
    local: { popups: { 'Claude · main Sign in': [CODE], 'Claude · lab Sign in': [CODE], 'Codex · spare Hide': ['cancel'] } },
  });
  const claims = email => Buffer.from(JSON.stringify({ email })).toString('base64url');
  put('remote/.devdroid/usage/accounts.json', { version: 1, accounts: [
    { provider: 'claude', label: 'main', email: 'owner.one@example.com', login: '~/.devdroid/usage/claude-main' },
    { provider: 'claude', label: 'lab', email: 'lab.person@example.org', login: '~/.devdroid/usage/claude-lab' },
    { provider: 'codex', label: 'personal', email: 'owner.two@example.com', home: '~/.devdroid/usage/codex-personal' },
    { provider: 'codex', label: 'team', email: 'team.person@example.org', home: '~/.devdroid/usage/codex-team' },
    { provider: 'codex', label: 'spare', email: 'owner.two@example.com', home: '~/.devdroid/usage/codex-spare' },
    { provider: 'claude', label: 'home', email: 'owner.one@example.com', login: '~/.claude' }] });
  put('remote/.devdroid/usage/claude-main/.credentials.json', { claudeAiOauth: { accessToken: 'fixture-old-access', expiresAt: 4102444800000 } });
  put('remote/.devdroid/usage/claude-main/old-marker', 'old');
  put('remote/.devdroid/usage/claude-lab/.credentials.json', { claudeAiOauth: { accessToken: 'fixture-old-lab', expiresAt: 4102444800000 } });
  put('remote/.devdroid/usage/claude-lab/.claude.json', { oauthAccount: { emailAddress: 'lab.person@example.org' } });
  put('remote/.devdroid/usage/codex-personal/auth.json', { tokens: { id_token: `e30.${claims('owner.two@example.com')}.sig`, access_token: 'fixture-codex-old' } });
  put('remote/.devdroid/usage/codex-personal/config.toml', 'model = "fixture"\n');
  put('remote/.devdroid/usage/codex-team/auth.json', { tokens: { id_token: `e30.${claims('team.person@example.org')}.sig`, access_token: 'fixture-codex-old' } });
  const kept = rel => fs.readFileSync(remote(`.devdroid/usage/${rel}`), 'utf8');
  const labBefore = [kept('claude-lab/.credentials.json'), kept('claude-lab/.claude.json')];
  const teamBefore = kept('codex-team/auth.json');

  const result = await run(['--sign-in', 'dual-a4500', '--again'], env);
  assert.equal(result.status, 2, result.stdout + result.stderr);
  // A match replaces the whole folder; nothing of the previous login is left.
  assert.equal(JSON.parse(kept('claude-main/.credentials.json')).claudeAiOauth.accessToken, 'fixture-new-access');
  assert.ok(!fs.existsSync(remote('.devdroid/usage/claude-main/old-marker')));
  // A mismatch keeps the previous login byte for byte.
  assert.deepEqual([kept('claude-lab/.credentials.json'), kept('claude-lab/.claude.json')], labBefore);
  assert.equal(kept('codex-team/auth.json'), teamBefore);
  // Codex replaces only auth.json, keeping the home's own settings.
  assert.equal(JSON.parse(kept('codex-personal/auth.json')).tokens.access_token, 'fixture-codex-new-access');
  assert.equal(kept('codex-personal/config.toml'), 'model = "fixture"\n');
  assert.ok(!fs.existsSync(remote('.devdroid/usage/codex-spare')) || !fs.existsSync(remote('.devdroid/usage/codex-spare/auth.json')));
  assert.deepEqual(leftovers(remote('.devdroid/usage')), []);
  assert.match(result.stdout, /Claude · lab: that signed in som…lse@example\.net, not lab…son@example\.org, so it was discarded; the previous login is kept/);
  assert.match(result.stdout, /Codex · team: that signed in som…lse@example\.net, not tea…son@example\.org, so it was discarded/);
  assert.match(result.stdout, /Codex · spare: cancelled; the previous login is kept/);
  assert.match(result.stdout, /Claude · home: skipped — .*\.claude is this machine's own login/);
  assert.match(result.stdout, /2 of 6 accounts are ready for \/usage\./);
  assertQuiet(result, log());

  // Without --again an account already signed in as itself is left alone.
  fs.writeFileSync(env.FAKE_LOG, '');
  const again = await run(['--sign-in', 'dual-a4500'], env);
  assert.match(again.stdout, /Claude · main: already signed in\n/);
  assert.match(again.stdout, /Codex · personal: already signed in\n/);
  assert.ok(!log().some(e => e.tool === 'zenity' && (e.argv.includes('Claude · main') || e.argv.includes('Codex · personal'))));
  assertQuiet(again, log());
});

test('sign-in: --add declares an account, and a refused code is asked for again without leaking', { skip }, async t => {
  const { srv, base } = await server();
  t.after(() => srv.close());
  const { env, remote, log } = world(t, base, {
    remote: { emails: { 'claude-work': 'owner.one@example.com' } },
    local: { popups: { 'Claude · work Sign in': ['wrong code', 'fixture-wrong-code'] } },
  });
  const result = await run(['--sign-in', 'dual-a4500', '--add', 'claude:work:owner.one@example.com'], env);
  assert.equal(result.status, 2);
  assert.match(result.stdout, /Claude · work: that is not a sign-in code\n/);
  assert.match(result.stdout, /Claude · work: Claude Code did not accept the code; the previous login is kept/);
  assert.deepEqual(JSON.parse(fs.readFileSync(remote('.devdroid/usage/accounts.json'))).accounts.map(a => a.label), ['work']);
  assert.ok(!fs.existsSync(remote('.devdroid/usage/claude-work')));
  assert.deepEqual(leftovers(remote('.devdroid/usage')), []);
  assert.ok(!result.stdout.includes('wrong code') && !result.stdout.includes('fixture-wrong-code'));
  assertQuiet(result, log());
});
test('two accounts with one email are told apart by organization', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'usage-org-'));
  const put = (name, org) => { fs.mkdirSync(path.join(dir, name)); fs.writeFileSync(path.join(dir, name, '.claude.json'), JSON.stringify({ oauthAccount: { emailAddress: 'same.person@example.edu', organizationUuid: org, organizationName: org + ' plan' } })); };
  put('team', 'org-a'); put('new-same', 'org-a'); put('new-other', 'org-b');
  const script = `
import sys, json; sys.path.insert(0, ${JSON.stringify(path.join(__dirname, '../scripts'))})
import usage_signin as u
u.folder_of = lambda a: __import__('pathlib').Path(${JSON.stringify(dir)}) / a['label']
sib = [{'provider': 'claude', 'label': 'team', 'email': 'same.person@example.edu'}]
print(json.dumps([u.same_organization('claude', u.folder_of({'label': 'new-same'}), sib), u.same_organization('claude', u.folder_of({'label': 'new-other'}), sib)]))`;
  const out = JSON.parse(require('node:child_process').execFileSync('python3', ['-c', script], { encoding: 'utf8' }));
  assert.deepEqual(out, [['org-a plan', 'team'], ['org-b plan', null]]);
  fs.rmSync(dir, { recursive: true, force: true });
});
test('on macOS, the button that means "use what is typed" keeps the answer, and an account can be added', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'usage-mac-'));
  // A stand-in osascript that answers each dialog the way a person clicking would.
  fs.writeFileSync(path.join(dir, 'osascript'), `#!/usr/bin/env python3
import sys, os
argv = sys.argv[3:]
log = os.path.join(${JSON.stringify(dir)}, 'n'); n = int(open(log).read()) if os.path.exists(log) else 0; open(log, 'w').write(str(n + 1))
if 'Done' in argv: print('Claude' if n == 0 else 'Done')            # first: Claude; later: Done
elif argv[-2] == 'Next': print('Next\\n' + ('lab' if 'short name' in argv[1] else 'person@example.edu'))
else: print(argv[-2] + '\\n')
`, { mode: 0o755 });
  const script = `
import sys, json; sys.path.insert(0, ${JSON.stringify(path.join(__dirname, '../scripts'))})
import usage_signin as u, os
s = u.Screen(platform='darwin', env=dict(os.environ, PATH=${JSON.stringify(dir)} + ':' + os.environ['PATH']))
print(json.dumps([s.account(0), s.account(1)]))`;
  const out = JSON.parse(require('node:child_process').execFileSync('python3', ['-c', script], { encoding: 'utf8' }));
  assert.deepEqual(out, [{ provider: 'claude', label: 'lab', email: 'person@example.edu' }, null]);
  fs.rmSync(dir, { recursive: true, force: true });
});
