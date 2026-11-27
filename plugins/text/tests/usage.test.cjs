// /usage: every declared Claude and Codex account as one picture plus the same words, read from invented fixtures.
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
    { provider: 'claude', label: 'main', login: path.join(home, 'logins/main') },
    { provider: 'claude', label: 'old plan', login: path.join(home, 'logins/legacy') },
    { provider: 'claude', label: 'stale', login: path.join(home, 'logins/stale') },
    { provider: 'claude', label: 'revoked', login: path.join(home, 'logins/revoked') },
    { provider: 'claude', label: 'never', login: path.join(home, 'logins/never') },
    { provider: 'codex', label: 'personal', home: path.join(home, 'codex-a'), codex },
    { provider: 'codex', label: 'team', home: path.join(home, 'codex-b'), codex },
    { provider: 'codex', label: 'unsigned', home: path.join(home, 'codex-empty'), codex },
  ] });
  const env = { HOME: home, PATH: [path.dirname(process.execPath), '/usr/bin', '/bin'].join(':'), DEVDROID_USAGE_CLAUDE_BASE: base,
    DEVDROID_USAGE_CLAUDE_TOKEN_URL: `${base}/v1/oauth/token`, LANG: 'C.UTF-8' };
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

test('usage: every declared account is one line in the declared order, beside a picture with the same numbers', { skip }, async t => {
  const { server, seen, base } = await claudeServer();
  t.after(() => server.close());
  const { home, accounts, env } = workspace(t, base);
  const authBefore = fs.readFileSync(path.join(home, 'codex-a/auth.json'), 'utf8');
  const revokedBefore = fs.readFileSync(path.join(home, 'logins/revoked/.credentials.json'), 'utf8');
  const out = path.join(home, 'images');
  const result = await run(['--accounts', accounts, '--out', out], env);
  assert.equal(result.status, 0, result.stderr);
  const [image, ...words] = result.stdout.trim().split('\n');
  assert.ok(path.isAbsolute(image) && image.startsWith(out) && image.endsWith('.png'));
  assert.deepEqual([...fs.readFileSync(image).subarray(0, 8)], [137, 80, 78, 71, 13, 10, 26, 10]);
  assert.match(words[0], /^Usage · /);
  const lines = words.slice(1);
  assert.equal(lines.length, 8);
  assert.match(lines[0], /^Claude · main \(Max 5x\): 5-hour 41% \(resets in 2h (29|30)m, at [0-9:]+ [AP]M\), weekly 62% \(resets Mon 3 PM\), weekly Fable 91% \(resets Mon 3 PM\)$/);
  assert.match(lines[1], /^Claude · old plan \(Pro\): 5-hour not started, weekly 7% \(resets Mon 3 PM\), weekly Opus 12.5% \(resets Mon 3 PM\)$/);
  assert.match(lines[2], /^Claude · stale \(Max\): 5-hour 41% .*weekly Fable 91% \(resets Mon 3 PM\)$/);
  assert.equal(lines[3], 'Claude · revoked: sign in for /usage');
  assert.equal(lines[4], 'Claude · never: sign in for /usage');
  assert.match(lines[5], /^Codex · personal \(som…ple@example.com · Pro\): 5-hour 5% \(resets Mon 3 PM\), weekly 48% \(resets Mon 3 PM\), weekly Other model 70% \(resets Mon 3 PM\)$/);
  assert.match(lines[6], /^Codex · team \(a…@example.org · Plus\): 5-hour 88% .*\[Codex renewed this sign-in in place while reading\]$/);
  assert.equal(lines[7], 'Codex · unsigned: sign in for /usage');
  assertNoSecret(result);
  // Only reads and Claude Code's own renewal request: no model request, no expired token sent anywhere.
  assert.ok(!seen.some(s => s.url === '/v1/messages'));
  assert.ok(!seen.some(s => s.token === 'fixture-stale-token'));
  const renewals = seen.filter(s => s.method === 'POST').map(s => JSON.parse(s.body));
  assert.deepEqual(renewals.map(r => [r.grant_type, r.client_id, r.scope]).sort(),
    [['refresh_token', CLIENT_ID, 'user:inference'], ['refresh_token', CLIENT_ID, 'user:inference user:profile']]);
  // The renewed sign-in is kept in its own folder, privately, with the rest of that file untouched.
  const stale = path.join(home, 'logins/stale/.credentials.json');
  const saved = JSON.parse(fs.readFileSync(stale, 'utf8'));
  assert.equal(saved.claudeAiOauth.accessToken, 'fixture-renewed-token');
  assert.equal(saved.claudeAiOauth.refreshToken, 'fixture-refresh-next');
  assert.ok(saved.claudeAiOauth.expiresAt > Date.now() + 7 * 3600e3);
  assert.deepEqual(saved.claudeAiOauth.scopes, ['user:inference', 'user:profile']);
  assert.equal(saved.claudeAiOauth.subscriptionType, 'max');
  assert.equal(saved.mcpOAuth.other.accessToken, 'fixture-mcp-token');
  assert.equal(fs.statSync(stale).mode & 0o777, 0o600);
  assert.deepEqual(fs.readdirSync(path.dirname(stale)).filter(n => n.startsWith('.credentials.') && n !== '.credentials.json'), []);
  assert.equal(fs.readFileSync(path.join(home, 'logins/revoked/.credentials.json'), 'utf8'), revokedBefore);
  assert.equal(fs.readFileSync(path.join(home, 'codex-a/auth.json'), 'utf8'), authBefore);

  // The next reading uses the renewed sign-in as it is: one renewal, not one per reading.
  const again = await run(['--accounts', accounts, '--json'], env);
  assert.equal(again.status, 0, again.stderr);
  assert.equal(JSON.parse(again.stdout).accounts[2].state, 'read');
  assert.equal(seen.filter(s => s.method === 'POST' && JSON.parse(s.body).refresh_token === 'fixture-refresh-good').length, 1);
  assert.ok(!seen.some(s => s.method === 'POST' && JSON.parse(s.body).refresh_token === 'fixture-refresh-next'));
  assertNoSecret(again);
});

test('usage: the default ~/.claude, which Claude Code itself uses, is read but never renewed here', { skip }, async t => {
  const { server, seen, base } = await claudeServer();
  t.after(() => server.close());
  const { home, env } = workspace(t, base);
  const file = path.join(home, '.claude/.credentials.json');
  fs.mkdirSync(path.dirname(file));
  fs.writeFileSync(file, JSON.stringify({ claudeAiOauth: { accessToken: 'fixture-home-token', refreshToken: 'fixture-home-refresh', expiresAt: Date.now() - 1000 } }), { mode: 0o600 });
  const before = fs.readFileSync(file, 'utf8');
  const result = await run(['--json'], env);
  assert.equal(result.status, 0, result.stderr);
  const rows = JSON.parse(result.stdout).accounts;
  assert.equal(rows[0].reason, 'expired — run claude in that folder once');
  assert.equal(seen.length, 0);
  assert.equal(fs.readFileSync(file, 'utf8'), before);
  assertNoSecret(result);
});

test('usage: --json gives the same readings for an agent, and with no declaration this user\'s own logins are read', { skip }, async t => {
  const { server, base } = await claudeServer();
  t.after(() => server.close());
  const { home, env } = workspace(t, base);
  fs.mkdirSync(path.join(home, '.claude'));
  fs.copyFileSync(path.join(home, 'logins/main/.credentials.json'), path.join(home, '.claude/.credentials.json'));
  const result = await run(['--json'], env);
  assert.equal(result.status, 0, result.stderr);
  const rows = JSON.parse(result.stdout).accounts;
  assert.deepEqual(rows.map(r => [r.provider, r.label, r.state]), [['claude', 'this machine', 'read'], ['codex', 'this machine', 'unreadable']]);
  assert.deepEqual(rows[0].windows.map(w => [w.name, w.percent]), [['5-hour', 41], ['weekly', 62], ['weekly Fable', 91]]);
  assert.equal(rows[1].reason, 'sign in for /usage');
});

test('usage: the picture is written even when no account can be read, and a chat command\'s extra words are ignored', { skip }, async t => {
  const { home, env } = workspace(t, 'http://127.0.0.1:9');
  const result = await run(['--out', path.join(home, 'images'), 'extra words'], env);
  assert.equal(result.status, 0, result.stderr);
  const [image, , claude, codex] = result.stdout.trim().split('\n');
  assert.ok(fs.existsSync(image));
  assert.equal(claude, 'Claude · this machine: sign in for /usage');
  assert.equal(codex, 'Codex · this machine: sign in for /usage');
});

test('usage: an invalid declaration is refused by name', { skip }, async t => {
  const { home, env } = workspace(t, 'http://127.0.0.1:9');
  const file = path.join(home, 'bad.json');
  fs.writeFileSync(file, JSON.stringify({ accounts: [{ provider: 'gemini', label: 'x' }] }));
  const result = await run(['--accounts', file], env);
  assert.notEqual(result.status, 0);
  assert.match(result.stderr, /provider must be claude or codex/);
  fs.writeFileSync(file, JSON.stringify({ accounts: [{ provider: 'claude', label: 'lab' }] }));
  const noFolder = await run(['--accounts', file], env);
  assert.notEqual(noFolder.status, 0);
  assert.match(noFolder.stderr, /Claude account 'lab' needs "login", the Claude Code config folder/);
});
