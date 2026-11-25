import './environment.mjs';
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import vm from 'node:vm';
import { execFileSync } from 'node:child_process';
import { gnome, desktop, guardFiles, focusGuard, presentWindow, parseStrv, strv, GUARD_UUID } from '../browser/desktop.mjs';
import { launchArgs, show, up } from '../browser/ext-bridge.mjs';
import { setup } from '../lib/setup.mjs';
import { layer } from './support.mjs';

const temp = t => { const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'gnome-')); t.after(() => fs.rmSync(dir, { recursive: true, force: true })); return dir; };
const none = async () => { throw Object.assign(new Error('no match'), { code: 1 }); };

test('GNOME is recognized from the session or a running gnome-shell; Plasma, macOS and other desktops are not GNOME', async () => {
  const shell = async (bin, args) => { assert.equal(bin, 'pgrep'); assert.ok(args.includes('gnome-shell')); return { stdout: '1326\n' }; };
  for (const name of ['GNOME', 'ubuntu:GNOME', 'GNOME-Classic:GNOME', 'pop:GNOME']) assert.equal(await gnome({ platform: 'linux', env: { XDG_CURRENT_DESKTOP: name }, execute: none }), true, name);
  assert.equal(await gnome({ platform: 'linux', env: { DISPLAY: ':0' }, execute: shell }), true);
  assert.equal(await gnome({ platform: 'linux', env: { WAYLAND_DISPLAY: 'wayland-0' }, execute: shell }), true);
  assert.equal(await gnome({ platform: 'linux', env: {}, execute: shell }), false, 'no display, no window to keep from focus');
  assert.equal(await gnome({ platform: 'linux', env: { DISPLAY: ':0' }, execute: none }), false);
  assert.equal(await gnome({ platform: 'linux', env: { XDG_CURRENT_DESKTOP: 'XFCE' }, execute: none }), false);
  assert.equal(await gnome({ platform: 'darwin', env: { XDG_CURRENT_DESKTOP: 'GNOME' }, execute: shell }), false);
  assert.equal(await desktop({ platform: 'linux', env: { XDG_CURRENT_DESKTOP: 'ubuntu:GNOME' }, execute: none }), 'gnome');
  assert.equal(await desktop({ platform: 'linux', env: { XDG_CURRENT_DESKTOP: 'KDE' }, execute: none }), 'kde-plasma');
  assert.equal(await desktop({ platform: 'darwin', env: {}, execute: none }), 'macos');
});

test('on GNOME login browsers carry the window class', async t => {
  assert.ok(launchArgs({ profileDir: '/tmp/demo', port: 19340, headless: false }, { ownClass: true }).includes('--class=devdroid-signin'));
  const dir = temp(t), ext = path.join(dir, 'ext'); fs.mkdirSync(ext); fs.writeFileSync(path.join(ext, 'manifest.json'), '{"version":"1.0.26"}');
  for (const [where, classed] of [['gnome', true], ['other', false]]) {
    let launched;
    const deps = {
      root: dir, desktop: async () => where, pid: async () => null, compatible: async () => {}, portFree: async () => {}, recover: async () => {},
      execute: async () => ({ stdout: JSON.stringify({ profiles: [] }) }), layer: { extension: ext, binary: () => '/bin/chrome' },
      pipe: () => ({ stdio: [], send: async () => {}, close() {} }), ownership: async () => 'start',
      spawn: (bin, args) => { launched = args; const child = { pid: 1, once: (e, f) => { if (e === 'spawn') f(); return child; }, unref() {} }; return child; },
      ready: async () => { throw new Error('stop after launch'); },
    };
    await assert.rejects(up('demo', { profileDir: path.join(dir, 'p'), port: 19999, headless: false }, deps), /stop after launch/);
    assert.equal(launched.includes('--class=devdroid-signin'), classed, where);
  }
});

test('the extension is written in the running shell\'s format: legacy imports before GNOME 45, ES modules after', t => {
  const old = guardFiles(42), modern = guardFiles(46);
  assert.equal(JSON.parse(old['metadata.json']).uuid, GUARD_UUID);
  assert.ok(JSON.parse(old['metadata.json'])['shell-version'].includes('42'));
  assert.ok(JSON.parse(modern['metadata.json'])['shell-version'].includes('46'));
  assert.ok(!JSON.parse(guardFiles(52)['metadata.json'])['shell-version'].includes('42'));
  assert.ok(JSON.parse(guardFiles(52)['metadata.json'])['shell-version'].includes('52'));
  assert.match(old['extension.js'], /imports\.gi/); assert.match(old['extension.js'], /function enable\(\)/); assert.doesNotMatch(old['extension.js'], /^import /m);
  assert.match(modern['extension.js'], /^import Meta from 'gi:\/\/Meta';$/m); assert.match(modern['extension.js'], /export default class \w+ extends Extension/);
  new vm.Script(old['extension.js']);
  const dir = temp(t), file = path.join(dir, 'extension.mjs'); fs.writeFileSync(file, modern['extension.js']);
  execFileSync(process.execPath, ['--check', file]);
});

// A small stand-in for GNOME Shell: windows, the focus, the pointer and the main loop.
function fakeShell() {
  const now = { t: 1_000_000 }, queue = [], dbus = {}, mods = { value: 0 }, list = [];
  const Meta = { WindowType: { NORMAL: 0, DIALOG: 3 }, Window: class {
    constructor(props) { Object.assign(this, { alive: true, minimized: false, lowered: 0, type: 0, user_time: 0, transientOf: null }, props); list.push(this); }
    get_wm_class() { return this.cls; } get_wm_class_instance() { return this.cls; } get_compositor_private() { return this.alive ? {} : null; }
    get_pid() { return this.pid; } get_title() { return this.title; } get_user_time() { return this.user_time; } get_window_type() { return this.type; }
    is_ancestor_of_transient(other) { return other.transientOf === this; }
    lower() { this.lowered++; } unminimize() { this.minimized = false; } minimize() { this.minimized = true; }
    activate() { focus(this); } activate_with_workspace() { focus(this); }
  } };
  const display = { focus_window: null, handlers: [], connect(name, f) { assert.equal(name, 'notify::focus-window'); this.handlers.push(f); return 11; }, disconnect(id) { assert.equal(id, 11); this.handlers = []; } };
  // A client (Chrome) taking focus on its own goes straight to the window manager, never through the shell's code.
  const focus = w => { display.focus_window = w; for (const f of display.handlers) f(); };
  const window_manager = { handlers: [], connect(name, f) { assert.equal(name, 'unminimize'); this.handlers.push(f); return 12; }, disconnect(id) { assert.equal(id, 12); this.handlers = []; } };
  // Chrome restoring its own minimized window as it takes focus.
  const restore = w => { w.minimized = false; for (const f of window_manager.handlers) f(window_manager, { get_meta_window: () => w }); focus(w); };
  const shell = { display, window_manager, get_pointer: () => [0, 0, mods.value], get_current_time: () => 42, get_window_actors: () => list.filter(w => w.alive).map(w => ({ get_meta_window: () => w })) };
  const GLib = { PRIORITY_HIGH: -100, SOURCE_REMOVE: false, get_monotonic_time: () => now.t, idle_add: (p, f) => { queue.push(f); return queue.length; }, source_remove: () => {} };
  const Gio = { DBus: { session: 'session-bus' }, BusNameOwnerFlags: { NONE: 0 }, bus_own_name_on_connection: (bus, name) => { dbus.name = name; return 5; }, bus_unown_name: id => { dbus.unowned = id; },
    DBusExportedObject: { wrapJSObject: (xml, object) => { dbus.xml = xml; dbus.object = object; return { export: (bus, p) => { dbus.path = p; }, unexport: () => { dbus.unexported = true; } }; } } };
  const Shell = { App: { prototype: { activate() {}, activate_window() {}, activate_full() {} } } };
  const Main = { activateWindow: w => w.activate(42) };
  const Clutter = { ModifierType: { BUTTON1_MASK: 256, BUTTON2_MASK: 512, BUTTON3_MASK: 1024 } };
  const context = { imports: { gi: { Clutter, GLib, Gio, Meta, Shell }, ui: { main: Main } }, global: shell };
  vm.runInNewContext(guardFiles(42)['extension.js'], context);
  const settle = () => { while (queue.length) queue.shift()(); };
  return { context, Meta, Main, focus, restore, window_manager, settle, now, mods, dbus, display, original: Meta.Window.prototype.activate };
}

test('the shell extension keeps a login window from taking focus unless the person or the shell brings it forward', () => {
  const s = fakeShell();
  const editor = new s.Meta.Window({ cls: 'code', pid: 3, title: 'notes.md' });
  const work = new s.Meta.Window({ cls: 'devdroid-signin', pid: 7, title: 'about:blank - Google Chrome' });
  const login = new s.Meta.Window({ cls: 'devdroid-signin', pid: 7, title: 'Sign in - Google Chrome', minimized: true, user_time: 5 });
  const everyday = new s.Meta.Window({ cls: 'Google-chrome', pid: 9, title: 'Mail - Google Chrome' });
  s.focus(editor); s.context.enable();
  assert.equal(s.dbus.name, 'org.devdroid.FocusGuard'); assert.equal(s.dbus.path, '/org/devdroid/FocusGuard'); assert.match(s.dbus.xml, /PresentWindow/);
  assert.equal(s.dbus.object.Version, 1);
  // An agent's click: Chrome takes focus; the guard lowers it and hands focus straight back.
  s.focus(work); s.settle();
  assert.equal(s.display.focus_window, editor); assert.equal(work.lowered, 1);
  // The person's everyday Chrome is not guarded.
  s.focus(everyday); s.settle(); assert.equal(s.display.focus_window, everyday); s.focus(editor);
  // The person clicks the login window: it keeps focus.
  s.mods.value = 256; s.focus(work); s.settle(); s.mods.value = 0;
  assert.equal(s.display.focus_window, work); assert.equal(work.lowered, 1);
  // A popup of the window the person is in may take focus from it.
  const bubble = new s.Meta.Window({ cls: 'devdroid-signin', pid: 7, title: '', type: 3, transientOf: work });
  s.focus(bubble); s.settle(); assert.equal(s.display.focus_window, bubble); s.focus(work);
  s.focus(editor); s.settle(); assert.equal(s.display.focus_window, editor);
  // Alt+Tab, the overview and the dash activate through the shell: let through.
  s.Main.activateWindow(work); s.settle(); assert.equal(s.display.focus_window, work);
  s.focus(editor); s.now.t += 5_000_000;
  // The allowance runs out: Chrome alone cannot take focus again, not even from one login window to another.
  s.focus(work); s.settle(); assert.equal(s.display.focus_window, editor);
  s.mods.value = 256; s.focus(login); s.settle(); s.mods.value = 0; s.now.t += 5_000_000;
  s.focus(work); s.settle(); assert.equal(s.display.focus_window, login);
  s.focus(editor); s.now.t += 5_000_000;
  // When the person must act, sign-in asks over D-Bus: that login's window by process and title, unminimized.
  login.minimized = true;
  assert.equal(s.dbus.object.PresentWindow(7, 'Sign in'), true);
  assert.equal(s.display.focus_window, login); assert.equal(login.minimized, false);
  assert.equal(s.dbus.object.PresentWindow(8, 'Sign in'), false, 'another process: nothing comes forward');
  // Present() brings forward the login window last kept from focus.
  s.focus(editor); s.now.t += 5_000_000; s.focus(work); s.settle(); assert.equal(s.display.focus_window, editor);
  assert.equal(s.dbus.object.Present(), true); assert.equal(s.display.focus_window, work);
  // Allow lets sign-in's own windows take focus for a while.
  s.focus(editor); s.now.t += 5_000_000; s.dbus.object.Allow(3000);
  s.focus(login); s.settle(); assert.equal(s.display.focus_window, login);
  s.focus(editor); s.now.t += 3_100_000; s.focus(login); s.settle(); assert.equal(s.display.focus_window, editor);
  // A minimized login window that Chrome restores as an agent clicks in it is minimized again.
  s.focus(editor); s.now.t += 5_000_000; login.minimized = true;
  s.restore(login); s.settle(); assert.equal(s.display.focus_window, editor); assert.equal(login.minimized, true);
  // A window that closed is never brought back.
  const gone = new s.Meta.Window({ cls: 'gedit', pid: 4, title: 'x' }); s.focus(gone); gone.alive = false; s.now.t += 5_000_000;
  s.focus(login); s.settle(); assert.equal(s.display.focus_window, login);
  // Disabling undoes every change to the shell.
  s.context.disable();
  assert.equal(s.Meta.Window.prototype.activate, s.original); assert.equal(s.display.handlers.length, 0); assert.equal(s.window_manager.handlers.length, 0); assert.equal(s.dbus.unexported, true); assert.equal(s.dbus.unowned, 5);
  s.focus(editor); s.focus(work); s.settle(); assert.equal(s.display.focus_window, work);
});

test('enabled-extensions values are read and written in gsettings\' own notation', () => {
  assert.deepEqual(parseStrv('@as []'), []);
  assert.deepEqual(parseStrv("['ding@rastersoft.com', 'ubuntu-dock@ubuntu.com']"), ['ding@rastersoft.com', 'ubuntu-dock@ubuntu.com']);
  assert.equal(strv(['a@b', "o'k"]), "['a@b', 'o\\'k']");
  assert.deepEqual(parseStrv(strv(['a@b', "o'k"])), ['a@b', "o'k"]);
});

// gnome-shell, gsettings and gdbus, played by a settings object.
function fakeGnome({ version = 'GNOME Shell 42.9', loaded = false } = {}) {
  const settings = { 'enabled-extensions': "['ding@rastersoft.com']", 'disabled-extensions': '@as []', 'disable-user-extensions': 'false' }, calls = [];
  const execute = async (bin, args) => {
    calls.push([bin, ...args]);
    if (bin === 'gnome-shell') return { stdout: version + '\n' };
    if (bin === 'gsettings' && args[0] === 'get') return { stdout: settings[args[2]] + '\n' };
    if (bin === 'gsettings' && args[0] === 'set') { settings[args[2]] = args[3]; return { stdout: '' }; }
    if (bin === 'gdbus') { if (!loaded) throw Object.assign(new Error('The name org.devdroid.FocusGuard was not provided'), { code: 1 }); return { stdout: '(<uint32 1>,)\n' }; }
    throw new Error(`unexpected ${bin}`);
  };
  return { settings, calls, execute };
}

test('setup installs the GNOME extension only with the person\'s yes, keeps the enabled list, and says how to load it', async t => {
  const home = temp(t), g = fakeGnome(), env = { XDG_CURRENT_DESKTOP: 'ubuntu:GNOME', DISPLAY: ':0', XDG_SESSION_TYPE: 'x11' };
  const dir = path.join(home, '.local/share/gnome-shell/extensions', GUARD_UUID), backup = path.join(home, '.local/share/gnome-shell/enabled-extensions.before-signin');
  const base = { platform: 'linux', env, execute: g.execute, home };
  const no = await focusGuard({ ...base, ask: async () => 'no' });
  assert.equal(no.state, 'absent'); assert.equal(no.changed, false); assert.match(no.note, /run setup again/);
  assert.ok(!fs.existsSync(dir)); assert.ok(!fs.existsSync(backup)); assert.ok(!g.calls.some(c => c[1] === 'set'));
  const added = await focusGuard({ ...base, ask: async () => 'allow' });
  assert.equal(added.state, 'added'); assert.equal(added.changed, true); assert.equal(added.shell, 42); assert.equal(added.loaded, false);
  assert.match(added.restart, /Alt\+F2.*r/);
  assert.deepEqual(fs.readdirSync(dir).sort(), ['extension.js', 'metadata.json']);
  assert.equal(fs.readFileSync(path.join(dir, 'extension.js'), 'utf8'), guardFiles(42)['extension.js']);
  assert.deepEqual(parseStrv(g.settings['enabled-extensions']), ['ding@rastersoft.com', GUARD_UUID]);
  assert.deepEqual(JSON.parse(fs.readFileSync(backup, 'utf8')), { 'enabled-extensions': ['ding@rastersoft.com'], 'disabled-extensions': [] });
  assert.deepEqual(fs.readdirSync(path.dirname(dir)), [GUARD_UUID], 'no staging folder is left behind');
  // Again: nothing asked or changed; the shell has not loaded it yet, so the restart is named again.
  let asked = false; const sets = g.calls.filter(c => c[1] === 'set').length;
  const again = await focusGuard({ ...base, ask: async () => { asked = true; return 'allow'; } });
  assert.equal(asked, false); assert.equal(again.state, 'present'); assert.equal(again.changed, false); assert.equal(again.loaded, false); assert.match(again.restart, /Alt\+F2/);
  assert.equal(g.calls.filter(c => c[1] === 'set').length, sets);
  const loaded = fakeGnome({ loaded: true }); Object.assign(loaded.settings, g.settings);
  const running = await focusGuard({ ...base, execute: loaded.execute, ask: async () => assert.fail('never asked') });
  assert.equal(running.loaded, true); assert.equal(running.restart, undefined);
  // A newer plugin's extension replaces its own files without asking; the first copy of the list is kept.
  fs.writeFileSync(path.join(dir, 'extension.js'), '// older');
  const updated = await focusGuard({ ...base, ask: async () => assert.fail('never asked') });
  assert.equal(updated.state, 'updated'); assert.equal(fs.readFileSync(path.join(dir, 'extension.js'), 'utf8'), guardFiles(42)['extension.js']);
  assert.deepEqual(JSON.parse(fs.readFileSync(backup, 'utf8'))['enabled-extensions'], ['ding@rastersoft.com']);
  // The person switched it off: asked again, and taken off the disabled list on yes.
  g.settings['disabled-extensions'] = `['${GUARD_UUID}', 'other@x']`;
  const back = await focusGuard({ ...base, ask: async () => 'allow' });
  assert.equal(back.state, 'added'); assert.deepEqual(parseStrv(g.settings['disabled-extensions']), ['other@x']);
  assert.deepEqual(parseStrv(g.settings['enabled-extensions']), ['ding@rastersoft.com', GUARD_UUID], 'listed once');
  // Other desktops: nothing asked, nothing run.
  const quiet = fakeGnome();
  assert.deepEqual(await focusGuard({ platform: 'darwin', env: {}, execute: quiet.execute, home, ask: async () => assert.fail('never asked') }), { desktop: 'other', changed: false });
  assert.deepEqual(await focusGuard({ platform: 'linux', env: { XDG_CURRENT_DESKTOP: 'KDE' }, execute: quiet.execute, home, ask: async () => assert.fail('never asked') }), { desktop: 'other', changed: false });
  assert.equal(quiet.calls.length, 0);
});

test('GNOME 45 and newer get the ES-module extension; Wayland is told to log out and in; XDG_DATA_HOME is honoured', async t => {
  const home = temp(t), data = path.join(home, 'data'), g = fakeGnome({ version: 'GNOME Shell 46.0' });
  const r = await focusGuard({ platform: 'linux', env: { XDG_CURRENT_DESKTOP: 'GNOME', WAYLAND_DISPLAY: 'wayland-0', XDG_SESSION_TYPE: 'wayland', XDG_DATA_HOME: data }, execute: g.execute, home, ask: async () => 'allow' });
  assert.equal(r.shell, 46); assert.match(r.restart, /log out and back in/);
  assert.match(fs.readFileSync(path.join(data, 'gnome-shell/extensions', GUARD_UUID, 'extension.js'), 'utf8'), /export default class/);
  assert.ok(!fs.existsSync(path.join(home, '.local')));
  g.settings['disable-user-extensions'] = 'true'; g.settings['enabled-extensions'] = '@as []';
  assert.match((await focusGuard({ platform: 'linux', env: { XDG_CURRENT_DESKTOP: 'GNOME', XDG_DATA_HOME: data }, execute: g.execute, home, ask: async () => 'allow' })).note, /switched off/);
});

test('when the person must act on GNOME, the extension brings the login forward; without it Chrome does', async () => {
  const calls = [];
  const gdbus = reply => async (bin, args) => { calls.push([bin, ...args]); if (reply instanceof Error) throw reply; return { stdout: reply }; };
  assert.deepEqual(await presentWindow({ pid: 7, title: 'Sign in "x"' }, { execute: gdbus('(true,)\n'), env: {} }), { raised: true, by: 'gnome-shell' });
  assert.deepEqual(calls[0], ['gdbus', 'call', '--session', '--dest', 'org.devdroid.FocusGuard', '--object-path', '/org/devdroid/FocusGuard', '--method', 'org.devdroid.FocusGuard.PresentWindow', '7', '"Sign in \\"x\\""']);
  assert.equal((await presentWindow({ pid: 7, title: '' }, { execute: gdbus('(false,)\n'), env: {} })).raised, false);
  assert.deepEqual(await presentWindow({ pid: 7 }, { execute: gdbus(new Error('ServiceUnknown')), env: {} }), { raised: false, why: 'The sign-in GNOME Shell extension is not loaded' });

  const sent = [];
  const cdp = async (port, work) => work(async (method, params, sessionId) => {
    sent.push([method, params, sessionId]);
    if (method === 'Extensions.getExtensions') return { extensions: [{ id: 'official', path: '/official', enabled: true }] };
    if (method === 'Target.getTargets') return { targetInfos: [{ type: 'service_worker', targetId: 'w', url: 'chrome-extension://official/dist/background.js' }, { type: 'page', targetId: 'agents', title: 'Sign in' }, { type: 'page', targetId: 'other', title: 'about:blank' }, { type: 'page', targetId: 'mine', title: 'Sign in' }] };
    if (method === 'Browser.getWindowForTarget') return { windowId: params.targetId === 'agents' ? 1 : 4 };
    if (method === 'Target.attachToTarget') return { sessionId: `s-${params.targetId}` };
    if (method === 'Target.detachFromTarget' || method === 'Page.bringToFront') return {};
    return { result: { value: { found: true, windowId: 4, ownWindow: true, moved: true, title: 'Sign in', bounds: { left: 1, top: 2, width: 3, height: 4 } } } };
  });
  const presented = [];
  const viaShell = await show(1, cdp, { session: 'login-work-1', extension: '/official', pid: 7, desktop: async () => 'gnome', present: async target => { presented.push(target); return { raised: true, by: 'gnome-shell' }; }, raise: async () => assert.fail('not KWin') });
  assert.deepEqual(viaShell, { found: true, windowId: 4, ownWindow: true, moved: true, raised: true, by: 'gnome-shell' });
  assert.deepEqual(presented, [{ pid: 7, title: 'Sign in' }]); assert.ok(!sent.some(([m]) => m === 'Page.bringToFront'));
  const viaChrome = await show(1, cdp, { session: 'login-work-1', extension: '/official', pid: 7, desktop: async () => 'gnome', present: async () => ({ raised: false, why: 'The sign-in GNOME Shell extension is not loaded' }) });
  assert.deepEqual(viaChrome, { found: true, windowId: 4, ownWindow: true, moved: true, raised: true, by: 'chrome' });
  assert.deepEqual(sent.filter(([m]) => m === 'Page.bringToFront'), [['Page.bringToFront', {}, 's-mine']], 'the person\'s tab, in the person\'s window');
  const elsewhere = await show(1, cdp, { session: 'login-work-1', extension: '/official', pid: 7, desktop: async () => 'other', present: async () => assert.fail('not GNOME') });
  assert.equal(elsewhere.raised, undefined); assert.equal(elsewhere.title, 'Sign in');
});

test('setup reports the GNOME extension; a failure there never fails setup', async t => {
  const f = layer(t);
  const r = await setup(f.file, f.source, { ...f.deps, focusRule: async () => ({ desktop: 'gnome', state: 'added', changed: true, restart: 'Alt+F2' }) });
  assert.equal(r.installed, true); assert.equal(r.focusRule.desktop, 'gnome');
  const g = layer(t);
  const failed = await setup(g.file, g.source, { ...g.deps, focusRule: async () => { throw new Error('gsettings gone'); } });
  assert.equal(failed.installed, true); assert.equal(failed.focusRule.rule, 'unknown');
  const h = layer(t);
  assert.equal((await setup(h.file, h.source, { ...h.deps, focusRule: async () => ({ desktop: 'other', changed: false }) })).focusRule, undefined);
});
