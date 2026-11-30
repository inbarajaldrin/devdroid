// /usage uses only invented accounts and isolated homes; every network answer is local.
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const http = require('node:http');
const { spawnSync, spawn } = require('node:child_process');

const script = path.resolve(__dirname, '../scripts/usage.py');
// The one Python the tests run usage.py with: the python3 found first on PATH, resolved once, and checked for Pillow.
const PYTHON = spawnSync('python3', ['-c', 'import sys;print(sys.executable)'], { encoding: 'utf8' }).stdout.trim() || 'python3';
const python = spawnSync(PYTHON, ['-c', 'import PIL'], { encoding: 'utf8' });
const skip = python.status === 0 ? false : 'python3 with Pillow is not available';
const FAR = '2099-01-05T15:00:00.000000+00:00'; // a Monday, 3 PM UTC
const CLIENT_ID = '9d1c250a-e61b-44d9-88ed-5944d1962f5e';
const SECRETS = ['fixture-login-token', 'fixture-legacy-token', 'fixture-stale-token', 'fixture-refresh-good',
  'fixture-refresh-next', 'fixture-renewed-token', 'fixture-refresh-revoked', 'fixture-home-token',
  'fixture-home-refresh', 'fixture-codex-access', 'fixture-mcp-token'];

function claudeServer() {
  const seen = [];
  const server = http.createServer((req, res) => {
    const token = (req.headers.authorization || '').replace(/^Bearer /, '');
    let body = '';
    req.on('data', chunk => { body += chunk; });
    req.on('end', () => {
      seen.push({ method: req.method, url: req.url, token, body });
      if (req.method === 'GET' && req.url === '/api/oauth/usage') {
        if (token === 'fixture-login-token' || token === 'fixture-renewed-token') return json(res, 200, {
          five_hour: { utilization: 41, resets_at: new Date(Date.now() + 9000e3).toISOString() },
          seven_day: { utilization: 62, resets_at: FAR },
          limits: [
            { kind: 'session', group: 'session', percent: 41, resets_at: new Date(Date.now() + 9000e3).toISOString(), scope: null },
            { kind: 'weekly_all', group: 'weekly', percent: 62, resets_at: FAR, scope: null },
            { kind: 'weekly_scoped', group: 'weekly', percent: 91, resets_at: FAR, scope: { model: { id: null, display_name: 'Fable' }, surface: null } },
          ],
        });
        if (token === 'fixture-legacy-token') return json(res, 200, { five_hour: null, seven_day: { utilization: 7, resets_at: FAR }, seven_day_opus: { utilization: 12.5, resets_at: FAR } });
        return json(res, 401, { error: { type: 'authentication_error' } });
      }
      if (req.method === 'POST' && req.url === '/v1/oauth/token') {
        const asked = JSON.parse(body);
        if (asked.grant_type === 'refresh_token' && asked.refresh_token === 'fixture-refresh-good') {
          return json(res, 200, { access_token: 'fixture-renewed-token', refresh_token: 'fixture-refresh-next', expires_in: 28800, scope: asked.scope });
        }
        return json(res, 400, { error: 'invalid_grant' });
      }
      json(res, 404, {});
    });
  });
  return new Promise(resolve => server.listen(0, '127.0.0.1', () => resolve({ server, seen, base: `http://127.0.0.1:${server.address().port}` })));
}
function json(res, status, value) { res.writeHead(status, { 'content-type': 'application/json' }); res.end(JSON.stringify(value)); }

// A stand-in for `codex app-server`: newline-delimited JSON-RPC, answering from fixture files in CODEX_HOME.
const FAKE_CODEX = `
const fs=require('fs'),path=require('path'),readline=require('readline');
if(process.env.OPENAI_API_KEY||process.env.CODEX_API_KEY)process.exit(4);
if(process.argv[2]!=='app-server')process.exit(2);
const home=process.env.CODEX_HOME,fixture=JSON.parse(fs.readFileSync(path.join(home,'fixture.json'),'utf8'));
const rl=readline.createInterface({input:process.stdin});
rl.on('line',line=>{const m=JSON.parse(line);if(m.id===undefined)return;let result;
  if(m.method==='initialize')result={userAgent:'fake'};
  else if(m.method==='account/read'){if(m.params.refreshToken)process.exit(3);result={account:fixture.account,requiresOpenaiAuth:true};}
  else if(m.method==='account/rateLimits/read'){if(fixture.renew)fs.utimesSync(path.join(home,'auth.json'),new Date(),new Date(Date.now()+5000));result=fixture.limits;}
  process.stdout.write(JSON.stringify({id:m.id,result})+'\\n');});
`;

function workspace(t, base) {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), 'usage-test-'));
  t.after(() => fs.rmSync(home, { recursive: true, force: true }));
  const put = (rel, content, mode = 0o600) => { const file = path.join(home, rel); fs.mkdirSync(path.dirname(file), { recursive: true }); fs.writeFileSync(file, typeof content === 'string' ? content : JSON.stringify(content), { mode }); return file; };
  const later = Date.now() + 3600e3;
  put('logins/main/.credentials.json', { claudeAiOauth: { accessToken: 'fixture-login-token', expiresAt: later, subscriptionType: 'max', rateLimitTier: 'default_claude_max_5x' } });
  put('logins/legacy/.credentials.json', { claudeAiOauth: { accessToken: 'fixture-legacy-token', expiresAt: later, subscriptionType: 'pro' } });
  put('logins/stale/.credentials.json', { claudeAiOauth: { accessToken: 'fixture-stale-token', refreshToken: 'fixture-refresh-good', expiresAt: Date.now() - 1000, scopes: ['user:inference', 'user:profile'], subscriptionType: 'max' }, mcpOAuth: { other: { accessToken: 'fixture-mcp-token' } } });
  put('logins/revoked/.credentials.json', { claudeAiOauth: { accessToken: 'fixture-stale-token', refreshToken: 'fixture-refresh-revoked', expiresAt: Date.now() - 1000, scopes: ['user:inference'] } });
  fs.mkdirSync(path.join(home, 'logins/never'), { recursive: true });
  const codex = put('bin/codex', `#!${process.execPath}\n${FAKE_CODEX}`, 0o700);
  const limits = (five, week, extra) => ({ rateLimits: { limitId: 'codex', primary: { usedPercent: five, windowDurationMins: 300, resetsAt: Date.parse(FAR) / 1000 }, secondary: { usedPercent: week, windowDurationMins: 10080, resetsAt: Date.parse(FAR) / 1000 }, planType: 'plus' }, rateLimitsByLimitId: extra || null });
  put('codex-a/auth.json', { tokens: { access_token: 'fixture-codex-access' } });
  put('codex-a/fixture.json', { account: { type: 'chatgpt', email: 'someone.example@example.com', planType: 'pro' }, limits: limits(5, 48, { codex: {}, codex_other: { limitId: 'codex_other', limitName: 'Other model', primary: { usedPercent: 70, windowDurationMins: 10080, resetsAt: Date.parse(FAR) / 1000 } } }) });
  put('codex-b/auth.json', { tokens: { access_token: 'fixture-codex-access' } });
  put('codex-b/fixture.json', { account: { type: 'chatgpt', email: 'ab@example.org', planType: 'plus' }, limits: limits(88, 30), renew: true });
  fs.mkdirSync(path.join(home, 'codex-empty'));
  const accounts = put('accounts.json', { version: 1, timezone: 'UTC', accounts: [
    { provider: 'claude', email: 'main@example.com', login: path.join(home, 'logins/main') },
    { provider: 'claude', email: 'old@example.com', login: path.join(home, 'logins/legacy') },
    { provider: 'claude', email: 'stale@example.com', login: path.join(home, 'logins/stale') },
    { provider: 'claude', email: 'revoked@example.com', login: path.join(home, 'logins/revoked') },
    { provider: 'claude', email: 'never@example.com', login: path.join(home, 'logins/never') },
    { provider: 'codex', email: 'someone.example@example.com', home: path.join(home, 'codex-a'), codex },
    { provider: 'codex', email: 'ab@example.org', home: path.join(home, 'codex-b'), codex },
    { provider: 'codex', email: 'unsigned@example.com', home: path.join(home, 'codex-empty'), codex },
  ] });
  for (const [folder, email] of [['main', 'main@example.com'], ['legacy', 'old@example.com'], ['stale', 'stale@example.com']]) put(`logins/${folder}/.claude.json`, { oauthAccount: { emailAddress: email } });
  const env = { HOME: home, PATH: [path.dirname(process.execPath), '/usr/bin', '/bin'].join(':'), DEVDROID_USAGE_CLAUDE_BASE: base,
    DEVDROID_USAGE_CLAUDE_TOKEN_URL: `${base}/v1/oauth/token`, LANG: 'C.UTF-8', OPENAI_API_KEY:'fixture-ambient-api-key' };
  return { home, accounts, env };
}

function run(args, env) {
  return new Promise(resolve => {
    const child = spawn(PYTHON, [script, ...args], { env });
    let stdout = '', stderr = '';
    child.stdout.on('data', d => { stdout += d; });
    child.stderr.on('data', d => { stderr += d; });
    child.on('close', status => resolve({ status, stdout, stderr }));
    child.stdin.end();
  });
}

function assertNoSecret(result) {
  for (const secret of SECRETS) assert.ok(!result.stdout.includes(secret) && !result.stderr.includes(secret), secret);
}

test('usage JSON: full identity, every limit, unreadable accounts, free renewal, and no rendering', { skip }, async t => {
  const { server, seen, base } = await claudeServer();
  t.after(() => server.close());
  const { home, accounts, env } = workspace(t, base);
  const authBefore = fs.readFileSync(path.join(home, 'codex-a/auth.json'), 'utf8');
  const revokedBefore = fs.readFileSync(path.join(home, 'logins/revoked/.credentials.json'), 'utf8');
  const result = await run(['--accounts', accounts, '--json', '--renderer', 'missing'], env);
  assert.equal(result.status, 0, result.stderr);
  const data = JSON.parse(result.stdout), rows = data.accounts;
  assert.equal(data.version, 1);
  assert.equal(data.timezone, 'UTC');
  assert.ok(data.measured_at <= Date.now() / 1000);
  assert.equal(rows.length, 8);
  for (const row of rows) assert.deepEqual(Object.keys(row).sort(), ['email','limits','plan','provider','reason','state']);
  assert.equal(rows[0].email, 'main@example.com');
  assert.equal(rows[0].plan, 'default_claude_max_5x');
  assert.equal(rows[0].reason, null);
  assert.deepEqual(rows[0].limits.map(w => [w.name, w.percent]), [['5-hour',41], ['weekly',62], ['weekly Fable',91]]);
  assert.equal(rows[0].limits[1].resets_at, Date.parse(FAR) / 1000);
  assert.deepEqual(rows[1].limits.map(w => [w.name, w.percent]), [['5-hour',null], ['weekly',7], ['weekly Opus',12.5]]);
  assert.equal(rows[2].state, 'read');
  assert.equal(rows[3].reason, 'sign in for /usage');
  assert.equal(rows[4].email, 'never@example.com');
  assert.equal(rows[4].state, 'unreadable');
  assert.deepEqual(rows[4].limits, []);
  assert.deepEqual(rows[5].limits.map(w => [w.name, w.percent]), [['5-hour',5], ['weekly',48], ['weekly Other model',70]]);
  assert.equal(rows[6].email, 'ab@example.org');
  assert.equal(rows[7].state, 'unreadable');
  assert.ok(!fs.existsSync(path.join(home, '.devdroid/usage/images')));
  assertNoSecret(result);
  assert.ok(seen.every(s => ['/api/oauth/usage', '/v1/oauth/token'].includes(s.url)));
  assert.ok(!seen.some(s => s.token === 'fixture-stale-token'));
  assert.deepEqual(seen.filter(s => s.method === 'POST').map(s => JSON.parse(s.body)).map(r => [r.grant_type,r.client_id,r.scope]).sort(),
    [['refresh_token',CLIENT_ID,'user:inference'], ['refresh_token',CLIENT_ID,'user:inference user:profile']]);
  const file = path.join(home, 'logins/stale/.credentials.json');
  const saved = JSON.parse(fs.readFileSync(file));
  assert.equal(saved.claudeAiOauth.accessToken, 'fixture-renewed-token');
  assert.equal(saved.claudeAiOauth.refreshToken, 'fixture-refresh-next');
  assert.equal(saved.mcpOAuth.other.accessToken, 'fixture-mcp-token');
  assert.equal(fs.statSync(file).mode & 0o777, 0o600);
  assert.equal(fs.readFileSync(path.join(home, 'logins/revoked/.credentials.json'), 'utf8'), revokedBefore);
  assert.equal(fs.readFileSync(path.join(home, 'codex-a/auth.json'), 'utf8'), authBefore);
  const again = await run(['--accounts', accounts, '--json'], env);
  assert.equal(again.status, 0, again.stderr);
  assert.equal(seen.filter(s => s.method === 'POST' && JSON.parse(s.body).refresh_token === 'fixture-refresh-good').length, 1);
  assertNoSecret(again);
});

test('usage: no declaration reads no normal login; unsafe and duplicate declarations fail', async t => {
  const { home, accounts, env } = workspace(t, 'http://127.0.0.1:9');
  fs.mkdirSync(path.join(home, '.claude'));
  fs.copyFileSync(path.join(home, 'logins/main/.credentials.json'), path.join(home, '.claude/.credentials.json'));
  const empty = await run(['--json'], env);
  assert.equal(empty.status, 1);
  assert.match(empty.stderr, /ask the owner in chat/);
  for (const rows of [
    [{ provider:'gemini', email:'a@example.com' }],
    [{ provider:'claude', email:'a@example.com', login:'~/.claude' }],
    [{ provider:'codex', email:'a@example.com' }],
    Array(2).fill({ provider:'codex', email:'a@example.com', home:path.join(home,'login') }),
  ]) {
    fs.writeFileSync(accounts, JSON.stringify({ accounts:rows }));
    const result = await run(['--accounts', accounts, '--json'], env);
    assert.equal(result.status, 1, result.stderr);
  }
});

test('usage: add, remove, list by provider and email, privately and without sign-in', async t => {
  const { home, env } = workspace(t, 'http://127.0.0.1:9');
  const added = await run(['--add','claude:Person@Example.com','--add','codex:person@example.com','--add','claude:person@example.com'], env);
  assert.equal(added.status, 0, added.stderr);
  const data = JSON.parse(added.stdout);
  assert.equal(data.accounts.length, 2);
  assert.deepEqual(data.accounts.map(a => [a.provider,a.email]), [['claude','person@example.com'],['codex','person@example.com']]);
  assert.ok(data.accounts.every(a => !a.label));
  assert.notEqual(data.accounts[0].login, data.accounts[1].home);
  assert.ok(!fs.existsSync(data.accounts[0].login));
  assert.equal(fs.statSync(path.join(home,'.devdroid/usage/accounts.json')).mode & 0o777, 0o600);
  assert.deepEqual(JSON.parse((await run(['--list'],env)).stdout), data);
  const removed = await run(['--remove','claude:PERSON@example.com'],env);
  assert.deepEqual(JSON.parse(removed.stdout).accounts.map(a=>a.provider), ['codex']);
  const bad = await run(['--add','codex:label:person@example.com'],env);
  assert.equal(bad.status, 1);
  assert.deepEqual(JSON.parse((await run(['--list'],env)).stdout), JSON.parse(removed.stdout));
});

test('usage: image alone by default, captions and renderer settings can vary by chat', { skip }, async t => {
  const { server, base } = await claudeServer(); t.after(()=>server.close());
  const { home, accounts, env } = workspace(t, base);
  const args = ['--accounts',accounts,'--out',path.join(home,'images')];
  const image = await run(args,env);
  assert.equal(image.status,0,image.stderr);
  assert.equal(image.stdout.trim().split('\n').length,1);
  assert.deepEqual([...fs.readFileSync(image.stdout.trim()).subarray(0,8)], [137,80,78,71,13,10,26,10]);
  const renderers = path.join(home,'.devdroid/usage/renderers'); fs.mkdirSync(renderers,{recursive:true});
  fs.writeFileSync(path.join(renderers,'custom.py'), `import json\nfrom PIL import Image\ndef render(data, output_path):\n output_path.with_suffix(".json").write_text(json.dumps(data))\n Image.new("RGB", (10,10)).save(output_path)\n`);
  assert.equal((await run(['--chat','test-chat','--set-renderer','custom','--set-caption','on'],env)).status,0);
  const custom = await run([...args,'--chat','test-chat'],env);
  assert.equal(custom.status,0,custom.stderr);
  const [file,...caption] = custom.stdout.trim().split('\n');
  assert.equal(JSON.parse(fs.readFileSync(file.replace(/\.png$/,'.json'))).accounts[0].email,'main@example.com');
  assert.match(caption.join('\n'), /weekly Fable 91%/);
  assert.equal((await run([...args,'--chat','another-chat'],env)).stdout.trim().split('\n').length,1);
  const missing = await run([...args,'--renderer','missing'],env);
  assert.equal(missing.status,1);
  assert.match(missing.stderr,/renderer 'missing' is missing/);
  const unsafe = await run([...args,'--renderer','../custom'],env);
  assert.equal(unsafe.status,1);
  for (const [name, body] of [['no_function','value = 1'], ['broken','def render(data, path):\n raise RuntimeError("fixture failure")'], ['empty','def render(data, path):\n pass']]) {
    fs.writeFileSync(path.join(renderers,name+'.py'),body);
    const before=fs.readdirSync(path.join(home,'images')).filter(n=>n.endsWith('.png')).sort();
    const refused=await run([...args,'--renderer',name],env);
    assert.equal(refused.status,1,refused.stderr);
    assert.match(refused.stderr,/renderer/);
    assert.deepEqual(fs.readdirSync(path.join(home,'images')).filter(n=>n.endsWith('.png')).sort(),before);
  }
});

test('usage: reading refuses an email mismatch for either provider', { skip }, async t => {
  const {server,seen,base}=await claudeServer();t.after(()=>server.close());
  const {home,accounts,env}=workspace(t,base);
  const data=JSON.parse(fs.readFileSync(accounts));
  data.accounts=[data.accounts[0],data.accounts[5]];
  data.accounts.forEach(a=>{a.email='different@example.com';});
  fs.writeFileSync(accounts,JSON.stringify(data));
  const result=await run(['--accounts',accounts,'--json'],env);
  assert.equal(result.status,0,result.stderr);
  assert.ok(JSON.parse(result.stdout).accounts.every(a=>a.state==='unreadable'&&a.reason.includes('email')&&a.email==='different@example.com'&&a.limits.length===0));
  assert.equal(seen.length,0);
});

test('grouped renderer: highest used limit first per provider, unreadable last, no lost text', { skip }, t => {
  const home = fs.mkdtempSync(path.join(os.tmpdir(),'usage-render-')); t.after(()=>fs.rmSync(home,{recursive:true,force:true}));
  const result = spawnSync(PYTHON, ['-c', `
import sys, json
from pathlib import Path
sys.path.insert(0, ${JSON.stringify(path.dirname(script))})
from usage_renderers import grouped as g
from PIL import ImageDraw
rows = [dict(provider=p,email=e,plan='plus',state=s,reason='sign in for /usage' if s!='read' else None,limits=[dict(name='weekly Fable',percent=n,resets_at=None,note=None)] if s=='read' else []) for p,e,s,n in [
 ('codex','low@example.com','read',1),('claude','broken@example.com','unreadable',0),('claude','low@example.com','read',5),('codex','high@example.com','read',99),('claude','high@example.com','read',100)]]
texts=[]
real=ImageDraw.ImageDraw.text
def record(self,xy,text,*a,**kw):
 texts.append(text);return real(self,xy,text,*a,**kw)
ImageDraw.ImageDraw.text=record
g.render(dict(version=1,measured_at=1,timezone='UTC',accounts=rows),Path(${JSON.stringify(path.join(home,'test.png'))}))
print(json.dumps(dict(order=[a['email'] for a in g.ordered(rows)],texts=texts)))
`],{encoding:'utf8',env:{...process.env,HOME:home}});
  assert.equal(result.status,0,result.stderr);
  const out = JSON.parse(result.stdout);
  assert.deepEqual(out.order,['high@example.com','low@example.com','broken@example.com','high@example.com','low@example.com']);
  assert.ok(out.texts.includes('Claude') && out.texts.includes('Codex') && out.texts.includes('weekly Fable'));
  assert.ok(out.texts.some(s=>s.includes('Sign-in required')&&s.includes('--sign-in')));
});
