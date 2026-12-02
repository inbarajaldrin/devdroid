import './environment.mjs';
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import vm from 'node:vm';
import { kdePlasma, ruleInstalled, withRule, focusRule, activationScript, raiseWindow, RULE_GROUP } from '../browser/desktop.mjs';
import { launchArgs, show, up } from '../browser/ext-bridge.mjs';
import { setup } from '../lib/setup.mjs';
import { layer } from './support.mjs';

const RULE_TEXT = `[${RULE_GROUP}]\nDescription=devdroid sign-in windows never take focus\nfsplevel=4\nfsplevelrule=2\nwmclass=devdroid-signin\nwmclasscomplete=false\nwmclassmatch=1\n`;
const temp = t => { const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'desktop-')); t.after(() => fs.rmSync(dir, { recursive: true, force: true })); return dir; };

test('KDE Plasma is recognized from the session or a running KWin; macOS and other desktops never are', async () => {
  const none = async () => { throw Object.assign(new Error('no match'), { code: 1 }); }, kwin = async () => ({ stdout: '2320\n' });
  assert.equal(await kdePlasma({ platform: 'linux', env: { XDG_CURRENT_DESKTOP: 'KDE' }, execute: none }), true);
  assert.equal(await kdePlasma({ platform: 'linux', env: { DISPLAY: ':0' }, execute: kwin }), true);
  assert.equal(await kdePlasma({ platform: 'linux', env: { XDG_CURRENT_DESKTOP: 'GNOME', DISPLAY: ':0' }, execute: none }), false);
  assert.equal(await kdePlasma({ platform: 'linux', env: {}, execute: kwin }), false, 'no display, no window to keep from focus');
  assert.equal(await kdePlasma({ platform: 'darwin', env: { XDG_CURRENT_DESKTOP: 'KDE' }, execute: kwin }), false);
});

test('only on Plasma and GNOME do login browsers carry their own window class', () => {
  const b = { profileDir: '/tmp/demo', port: 19340, headless: false };
  assert.ok(launchArgs(b, { ownClass: true }).includes('--class=devdroid-signin'));
  assert.ok(!launchArgs(b).some(a => a.startsWith('--class')));
  assert.ok(!launchArgs({ ...b, headless: true }, { ownClass: true }).some(a => a.startsWith('--class')));
  // The class goes after the profile, so the profile is still read back exactly.
  assert.ok(launchArgs(b, { ownClass: true }).indexOf('--class=devdroid-signin') > launchArgs(b, { ownClass: true }).indexOf('--user-data-dir=/tmp/demo'));
});

test('the focus rule is added beside the person\'s own rules, once, and read back as installed', () => {
  const versioned = '[$Version]\nupdate_info=kwinrules.upd:replace-placement-string-to-enum\n';
  assert.equal(withRule(versioned), `${versioned}\n[General]\ncount=1\nrules=${RULE_GROUP}\n\n${RULE_TEXT}`);
  assert.equal(ruleInstalled(versioned), false); assert.equal(ruleInstalled(withRule(versioned)), true);
  assert.equal(withRule(withRule(versioned)), withRule(versioned), 'adding it again changes nothing');
  // Older files list rules by number only; those rules stay listed.
  const numbered = '[1]\nDescription=Mine\nwmclass=editor\n\n[General]\ncount=1\n';
  const added = withRule(numbered);
  assert.match(added, /\[General\]\ncount=2\nrules=1,devdroid-signin-focus\n/); assert.match(added, /\[1\]\nDescription=Mine\nwmclass=editor\n/);
  const named = `[General]\ncount=1\nrules=abc\n\n[abc]\nDescription=Theirs\n`;
  assert.match(withRule(named), /rules=abc,devdroid-signin-focus/);
  // A rule group present but not listed is not in force.
  assert.equal(ruleInstalled(`[General]\ncount=0\n\n${RULE_TEXT}`), false);
  assert.equal(ruleInstalled(`[General]\ncount=1\nrules=${RULE_GROUP}\n\n${RULE_TEXT.replace('fsplevel=4', 'fsplevel=1')}`), false);
});

test('setup adds the rule only with the person\'s yes, keeps their file, and leaves other desktops alone', async t => {
  const home = temp(t), file = path.join(home, '.config/kwinrulesrc'), calls = [];
  const execute = async (bin, args) => { calls.push([bin, ...args]); if (bin === 'pgrep') return { stdout: '99\n' }; return { stdout: '' }; };
  const plasma = { platform: 'linux', env: { XDG_CURRENT_DESKTOP: 'KDE', DISPLAY: ':0' }, execute, home };
  fs.mkdirSync(path.dirname(file), { recursive: true }); fs.writeFileSync(file, '[General]\ncount=1\nrules=abc\n\n[abc]\nDescription=Theirs\n');
  const before = fs.readFileSync(file, 'utf8');
  assert.deepEqual(await focusRule({ ...plasma, ask: async () => 'no' }), { desktop: 'kde-plasma', rule: 'absent', changed: false, answer: 'no', note: 'Without the rule, agent clicks in a sign-in window may bring it in front of your work; run setup again to add it' });
  assert.equal(fs.readFileSync(file, 'utf8'), before); assert.equal(calls.length, 0);
  const added = await focusRule({ ...plasma, ask: async () => 'allow' });
  assert.equal(added.rule, 'added'); assert.equal(added.reloaded, true);
  assert.equal(fs.readFileSync(path.join(home, '.config/kwinrulesrc.before-signin-rule'), 'utf8'), before);
  assert.ok(ruleInstalled(fs.readFileSync(file, 'utf8'))); assert.match(fs.readFileSync(file, 'utf8'), /\[abc\]\nDescription=Theirs/);
  assert.deepEqual(calls, [['qdbus', 'org.kde.KWin', '/KWin', 'reconfigure']]);
  let asked = false;
  assert.equal((await focusRule({ ...plasma, ask: async () => { asked = true; return 'allow'; } })).rule, 'present'); assert.equal(asked, false);
  assert.deepEqual(await focusRule({ platform: 'darwin', env: {}, execute, home, ask: async () => assert.fail('never asked') }), { desktop: 'other', changed: false });
  assert.deepEqual(await focusRule({ platform: 'linux', env: { XDG_CURRENT_DESKTOP: 'GNOME', DISPLAY: ':0' }, execute: async () => { throw new Error('none'); }, home, ask: async () => assert.fail('never asked') }), { desktop: 'other', changed: false });
  // Setup reports the rule on Plasma; a failure there never fails setup.
  const f = layer(t);
  const r = await setup(f.file, f.source, { ...f.deps, focusRule: async () => { throw new Error('KWin gone'); } });
  assert.equal(r.installed, true); assert.equal(r.focusRule.rule, 'unknown');
});

test('when the person must act, KWin brings forward that login\'s window: matched by process, caption and place', async () => {
  const windows = [
    { pid: 5, resourceClass: 'google-chrome', normalWindow: true, caption: 'Sign in - Google Chrome', frameGeometry: { x: 0, y: 0, width: 800, height: 600 } },
    { pid: 7, resourceClass: 'devdroid-signin', normalWindow: true, caption: 'about:blank - Google Chrome', frameGeometry: { x: 0, y: 0, width: 800, height: 600 } },
    { pid: 7, resourceClass: 'devdroid-signin', normalWindow: true, caption: 'Sign in - Google Chrome', minimized: true, frameGeometry: { x: 100, y: 50, width: 900, height: 700 } },
  ];
  const run = (list, plasma6) => { const workspace = plasma6 ? { windowList: () => list, activeWindow: null } : { clientList: () => list, activeClient: null }; vm.runInNewContext(activationScript({ pid: 7, title: 'Sign in', bounds: { left: 100, top: 50, width: 900, height: 700 } }), { workspace }); return workspace; };
  assert.equal(run(windows, false).activeClient, windows[2]); assert.equal(windows[2].minimized, false);
  assert.equal(run(windows, true).activeWindow, windows[2]);
  assert.equal(run(windows.slice(0, 1), true).activeWindow, null, 'the person\'s everyday Chrome is never chosen');
  // Over DBus: load, run (Plasma 5 path, else Plasma 6 path), unload.
  for (const plasma6 of [false, true]) {
    const calls = [];
    const execute = async (bin, args) => {
      calls.push(args.slice(1, 3).join(' '));
      if (args[2] === 'org.kde.kwin.Scripting.loadScript') { assert.ok(fs.readFileSync(args[3], 'utf8').includes('"pid":7')); return { stdout: '3\n' }; }
      if (args[2] === 'org.kde.kwin.Script.run' && (args[1] === '/3') === plasma6) throw new Error('No such object path');
      return { stdout: '' };
    };
    assert.deepEqual(await raiseWindow({ pid: 7, title: 'Sign in' }, { execute, env: {} }), { raised: true, by: 'kwin' });
    assert.equal(calls[0], '/Scripting org.kde.kwin.Scripting.loadScript'); assert.equal(calls.at(-1), '/Scripting org.kde.kwin.Scripting.unloadScript');
    assert.ok(calls.includes(plasma6 ? '/Scripting/Script3 org.kde.kwin.Script.run' : '/3 org.kde.kwin.Script.run'));
  }
  assert.deepEqual(await raiseWindow({ pid: 7 }, { execute: async () => { throw Object.assign(new Error('gone'), { code: 1 }); }, env: {} }), { raised: false, why: 'KWin scripting is not reachable' });
});

test('showing a sign-in on Plasma raises it through KWin; elsewhere Chrome brings it forward itself', async () => {
  const cdp = async (port, work) => work(async (method, params) => {
    if (method === 'Extensions.getExtensions') return { extensions: [{ id: 'official', path: '/official', enabled: true }] };
    if (method === 'Target.getTargets') return { targetInfos: [{ type: 'service_worker', targetId: 'w', url: 'chrome-extension://official/dist/background.js' }] };
    if (method === 'Target.attachToTarget') return { sessionId: 's' };
    if (method === 'Target.detachFromTarget') return {};
    return { result: { value: { found: true, windowId: 4, ownWindow: true, moved: true, title: 'Sign in', bounds: { left: 1, top: 2, width: 3, height: 4 } } } };
  });
  const raised = [];
  const raise = async target => { raised.push(target); return { raised: true, by: 'kwin' }; };
  assert.deepEqual(await show(1, cdp, { session: 'login-work-1', extension: '/official', pid: 7, desktop: async () => 'kde-plasma', raise }), { found: true, windowId: 4, ownWindow: true, moved: true, raised: true, by: 'kwin' });
  assert.deepEqual(raised, [{ pid: 7, title: 'Sign in', bounds: { left: 1, top: 2, width: 3, height: 4 } }]);
  const plain = await show(1, cdp, { session: 'login-work-1', extension: '/official', pid: 7, desktop: async () => 'other', raise });
  assert.equal(raised.length, 1); assert.equal(plain.raised, undefined);
});

test('a login browser launched on Plasma carries the class', async t => {
  const dir = temp(t), ext = path.join(dir, 'ext'); fs.mkdirSync(ext); fs.writeFileSync(path.join(ext, 'manifest.json'), '{"version":"1.0.26"}');
  let launched;
  const deps = {
    root: dir, desktop: async () => 'kde-plasma', pid: async () => null, compatible: async () => {}, portFree: async () => {}, recover: async () => {},
    execute: async () => ({ stdout: JSON.stringify({ profiles: [] }) }), layer: { extension: ext, binary: () => '/bin/chrome' },
    pipe: () => ({ stdio: [], send: async () => {}, close() {} }), ownership: async () => 'start',
    spawn: (bin, args) => { launched = args; const child = { pid: 1, once: (e, f) => { if (e === 'spawn') f(); return child; }, unref() {} }; return child; },
    ready: async () => { throw new Error('stop after launch'); },
  };
  await assert.rejects(up('demo', { profileDir: path.join(dir, 'p'), port: 19999, headless: false }, deps), /stop after launch/);
  assert.ok(launched.includes('--class=devdroid-signin'));
});
test('on macOS a shown task window is brought forward through System Events, by the login browser\'s pid', async () => {
  const { show } = await import('../browser/ext-bridge.mjs'), { macRaise, desktop } = await import('../browser/desktop.mjs');
  assert.equal(await desktop({ platform: 'darwin' }), 'macos');
  const calls = [];
  const raised = await macRaise({ pid: 42, title: 'Project configuration – Google Auth Platform' }, { execute: async (bin, args) => calls.push({ bin, args }) });
  assert.deepEqual(raised, { raised: true, by: 'system-events' });assert.equal(calls[0].bin, 'osascript');assert.deepEqual(calls[0].args.slice(2), ['42', 'Project configuration – Google Auth Platform']);
  assert.equal((await macRaise({ pid: 42, title: 'x' }, { execute: async () => { throw new Error('not allowed'); } })).raised, false);
  const cdp = async (port, work) => work(async method => method === 'Extensions.getExtensions' ? { extensions: [] } : {});
  const seen = [];
  const out = await show(1, async () => ({ found: true, windowId: 4, ownWindow: true, moved: true, title: 'Task page', bounds: {} }), { session: 'task', extension: '/x', pid: 7, desktop: async () => 'macos', mac: async target => { seen.push(target); return { raised: true, by: 'system-events' }; } });
  assert.deepEqual(seen, [{ pid: 7, title: 'Task page' }]);assert.equal(out.raised, true);assert.equal(out.title, undefined);
});
test('login browsers allow control connections only from Chrome\'s own inspector, and a running one is checked for it', async () => {
  const { launchArgs, liveViewReady, LIVE_VIEW_ORIGIN } = await import('../browser/ext-bridge.mjs');
  assert.equal(LIVE_VIEW_ORIGIN, 'devtools://devtools');
  const args = launchArgs({ profileDir: '/tmp/p', port: 9 });assert.deepEqual(args.filter(a => a.startsWith('--remote-allow-origins')), ['--remote-allow-origins=devtools://devtools']);
  const ps = lines => async () => ({ stdout: lines.join('\n') });
  assert.equal(await liveViewReady('/tmp/p', ps(['1 Chrome --user-data-dir=/tmp/p --remote-allow-origins=devtools://devtools'])), true);
  assert.equal(await liveViewReady('/tmp/p', ps(['1 Chrome --user-data-dir=/tmp/p --remote-debugging-port=9'])), false);
  assert.equal(await liveViewReady('/tmp/p', ps(['1 Chrome --user-data-dir=/tmp/other --remote-allow-origins=devtools://devtools'])), false);
});
test('a desktop keyring prompt is detected so a stuck start can name it', async () => {
  const { keyringPrompt } = await import('../browser/ext-bridge.mjs');
  if (process.platform !== 'linux') { assert.equal(await keyringPrompt(async () => ({ stdout: '123\n' })), false, 'only Linux desktops have it'); return; }
  assert.equal(await keyringPrompt(async (bin, args) => { assert.ok(args.includes('gcr-prompter')); return { stdout: '123\n' }; }), true);
  assert.equal(await keyringPrompt(async () => { throw new Error('none'); }), false);
});
