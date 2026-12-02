// KDE Plasma and GNOME. Chrome raises and focuses its window whenever DevTools presses the pointer in a page, so
// there login windows carry their own window class. On Plasma one KWin rule keeps every window of that class
// from taking focus, and when the person must act KWin itself brings that login's window forward. On GNOME a
// small GNOME Shell extension does both (gnome-focus-guard.js). Other desktops and macOS are left exactly as
// they are.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { run } from '../lib/core.mjs';

export const WINDOW_CLASS = 'devdroid-signin';
export const RULE_GROUP = 'devdroid-signin-focus';
// fsplevel 4 is "extreme" focus stealing prevention; fsplevelrule 2 forces it.
export const RULE = { Description: 'devdroid sign-in windows never take focus', fsplevel: '4', fsplevelrule: '2', wmclass: WINDOW_CLASS, wmclasscomplete: 'false', wmclassmatch: '1' };

const busEnv = env => env.DBUS_SESSION_BUS_ADDRESS || !process.getuid ? env : { ...env, DBUS_SESSION_BUS_ADDRESS: `unix:path=/run/user/${process.getuid()}/bus` };
// The desktop session names itself in XDG_CURRENT_DESKTOP; a process started outside it (an agent's shell, a
// service) may not carry that, so a running KWin of this user also counts.
export async function kdePlasma({ platform = process.platform, env = process.env, execute = run } = {}) {
  if (platform !== 'linux') return false;
  if (/(^|:)KDE(:|$)/i.test(env.XDG_CURRENT_DESKTOP || '')) return true;
  if (!env.DISPLAY && !env.WAYLAND_DISPLAY) return false;
  try { return (await execute('pgrep', ['-u', String(process.getuid?.() ?? ''), '-x', 'kwin_x11|kwin_wayland'])).stdout.trim().length > 0; } catch { return false; }
}
// GNOME names itself in XDG_CURRENT_DESKTOP too (alone, or as ubuntu:GNOME and the like); otherwise a running
// gnome-shell of this user with a display counts.
export async function gnome({ platform = process.platform, env = process.env, execute = run } = {}) {
  if (platform !== 'linux') return false;
  if (/(^|:)GNOME(-[A-Za-z]+)?(:|$)/i.test(env.XDG_CURRENT_DESKTOP || '')) return true;
  if (!env.DISPLAY && !env.WAYLAND_DISPLAY) return false;
  try { return (await execute('pgrep', ['-u', String(process.getuid?.() ?? ''), '-x', 'gnome-shell'])).stdout.trim().length > 0; } catch { return false; }
}
// The desktop whose focus handling sign-in knows: 'macos', 'kde-plasma', 'gnome' or 'other'.
export async function desktop(options = {}) {
  if ((options.platform || process.platform) === 'darwin') return 'macos';
  if (await kdePlasma(options)) return 'kde-plasma';
  if (await gnome(options)) return 'gnome';
  return 'other';
}

// kwinrulesrc is a KConfig file: [group] headers and key=value lines. Groups are kept as written.
export function parseRules(text) {
  const groups = [], byName = new Map();
  let current = { name: null, lines: [] }; groups.push(current);
  for (const line of String(text).split('\n')) {
    const header = line.match(/^\[(.+)\]\s*$/);
    if (header) { current = { name: header[1], lines: [] }; groups.push(current); byName.set(header[1], current); continue; }
    current.lines.push(line);
  }
  return { groups, byName };
}
const value = (group, key) => group?.lines.map(l => l.match(/^([^=]+)=(.*)$/)).find(m => m && m[1].trim() === key)?.[2];
// The rules KWin applies: the General group's rules list, or before that list existed, groups 1..count.
function ruleNames(general) {
  const listed = value(general, 'rules');
  if (listed !== undefined) return listed.split(',').map(s => s.trim()).filter(Boolean);
  const count = Number(value(general, 'count') || 0);
  return Array.from({ length: count }, (_, i) => String(i + 1));
}
export function ruleInstalled(text) {
  const { byName } = parseRules(text), group = byName.get(RULE_GROUP);
  return !!group && ruleNames(byName.get('General')).includes(RULE_GROUP) && Object.entries(RULE).every(([k, v]) => value(group, k) === v);
}
// Adds the one rule, keeping every rule the person already has.
export function withRule(text) {
  const { groups, byName } = parseRules(text);
  const ours = Object.entries(RULE).map(([k, v]) => `${k}=${v}`);
  if (byName.has(RULE_GROUP)) byName.get(RULE_GROUP).lines = [...ours, ''];
  else { const last = groups.at(-1); if (last.lines.length && last.lines.at(-1) !== '') last.lines.push(''); groups.push({ name: RULE_GROUP, lines: [...ours, ''] }); }
  let general = byName.get('General');
  const names = [...new Set([...ruleNames(general), RULE_GROUP])];
  const set = { count: String(names.length), rules: names.join(',') };
  if (!general) { general = { name: 'General', lines: [] }; const at = groups.findIndex(g => g.name === RULE_GROUP); groups.splice(at, 0, general); }
  for (const [k, v] of Object.entries(set)) {
    const i = general.lines.findIndex(l => l.match(/^([^=]+)=/)?.[1].trim() === k);
    if (i >= 0) general.lines[i] = `${k}=${v}`; else { const end = general.lines.findLastIndex(l => l.trim() !== ''); general.lines.splice(end + 1, 0, `${k}=${v}`); }
  }
  if (general.lines.at(-1) !== '') general.lines.push('');
  return groups.filter(g => g.name !== null || g.lines.length).map(g => [...(g.name === null ? [] : [`[${g.name}]`]), ...g.lines].join('\n')).join('\n').replace(/^\n+/, '').replace(/\n*$/, '\n');
}
async function qdbus(args, { env = process.env, execute = run } = {}) {
  let last;
  for (const bin of ['qdbus', 'qdbus6', 'qdbus-qt6', 'qdbus-qt5']) {
    try { return (await execute(bin, args, { env: busEnv(env), timeout: 10000 })).stdout.trim(); }
    catch (e) { last = e; if (e.code !== 'ENOENT') throw e; }
  }
  throw last;
}
// Setup adds the rule once, with the person's yes, keeping a copy of their rules file as it was.
export async function focusRule({ ask, home = os.homedir(), execute = run, env = process.env, platform = process.platform } = {}) {
  if (!await kdePlasma({ platform, env, execute })) return { desktop: 'other', changed: false };
  const file = path.join(home, '.config', 'kwinrulesrc'), before = fs.existsSync(file) ? fs.readFileSync(file, 'utf8') : '';
  if (ruleInstalled(before)) return { desktop: 'kde-plasma', rule: 'present', changed: false };
  const answer = await ask();
  if (answer !== 'allow') return { desktop: 'kde-plasma', rule: 'absent', changed: false, answer, note: 'Without the rule, agent clicks in a sign-in window may bring it in front of your work; run setup again to add it' };
  const backup = path.join(home, '.config', 'kwinrulesrc.before-signin-rule');
  fs.mkdirSync(path.dirname(file), { recursive: true });
  if (fs.existsSync(file) && !fs.existsSync(backup)) fs.copyFileSync(file, backup);
  const tmp = `${file}.${process.pid}.tmp`; fs.writeFileSync(tmp, withRule(before)); fs.renameSync(tmp, file);
  let reloaded = true;
  try { await qdbus(['org.kde.KWin', '/KWin', 'reconfigure'], { env, execute }); } catch { reloaded = false; }
  return { desktop: 'kde-plasma', rule: 'added', changed: true, file, backup: fs.existsSync(backup) ? backup : null, reloaded };
}
export const focusRuleQuestion = () => ['On this KDE Plasma desktop, Chrome brings a sign-in window in front of your work whenever an agent clicks in it.', '', `Add one KWin window rule so windows of sign-in's own browsers (window class ${WINDOW_CLASS}) never take focus? Your everyday Chrome and every other window are unaffected. When you need to act, sign-in still brings its window forward. Your current rules file is copied first.`].join('\n');

// A KWin script that activates one window: this login's browser process, preferring the window whose caption
// starts with the person's tab title and whose frame matches where Chrome placed it.
export function activationScript({ pid, title, bounds }) {
  return `(function () {
  var want = ${JSON.stringify({ pid, title: title || '', bounds: bounds || null, cls: WINDOW_CLASS })};
  var all = workspace.windowList ? workspace.windowList() : workspace.clientList();
  var best = null, score = -1;
  for (var i = 0; i < all.length; i++) {
    var w = all[i];
    if (w.pid !== want.pid || String(w.resourceClass) !== want.cls || !w.normalWindow) continue;
    var s = 0, g = w.frameGeometry || w.geometry;
    if (want.title && String(w.caption).indexOf(want.title) === 0) s += 2;
    if (want.bounds && g && Math.abs(g.x - want.bounds.left) <= 40 && Math.abs(g.y - want.bounds.top) <= 60 && Math.abs(g.width - want.bounds.width) <= 40) s += 1;
    if (s > score) { best = w; score = s; }
  }
  if (!best) return;
  if (best.minimized) best.minimized = false;
  if (workspace.activeWindow !== undefined) workspace.activeWindow = best; else workspace.activeClient = best;
})();
`;
}
// Loads the script over DBus, runs it and unloads it. Plasma 5 serves the loaded script at /<id>, Plasma 6 at
// /Scripting/Script<id>.
export async function raiseWindow(target, { execute = run, env = process.env, dir = os.tmpdir() } = {}) {
  const tmp = fs.mkdtempSync(path.join(dir, 'sign-in-kwin-')), file = path.join(tmp, 'raise.js'), name = `devdroid-signin-raise-${process.pid}-${Date.now()}`;
  fs.writeFileSync(file, activationScript(target), { mode: 0o600 });
  try {
    const id = await qdbus(['org.kde.KWin', '/Scripting', 'org.kde.kwin.Scripting.loadScript', file, name], { env, execute });
    if (!/^\d+$/.test(id) || Number(id) < 0) return { raised: false, why: 'KWin did not load the script' };
    try {
      let ran = false;
      for (const object of [`/${id}`, `/Scripting/Script${id}`]) {
        try { await qdbus(['org.kde.KWin', object, 'org.kde.kwin.Script.run'], { env, execute }); ran = true; break; } catch { /* the other Plasma version's path */ }
      }
      return ran ? { raised: true, by: 'kwin' } : { raised: false, why: 'KWin did not run the script' };
    } finally {
      await new Promise(r => setTimeout(r, 300));
      try { await qdbus(['org.kde.KWin', '/Scripting', 'org.kde.kwin.Scripting.unloadScript', name], { env, execute }); } catch { /* KWin drops it when it ends */ }
    }
  } catch { return { raised: false, why: 'KWin scripting is not reachable' }; }
  finally { fs.rmSync(tmp, { recursive: true, force: true }); }
}

// GNOME: the shell extension. Its body is gnome-focus-guard.js; the wrapper matches the running shell's
// extension format, the legacy imports of GNOME 40-44 or the ES modules of GNOME 45 and newer.
export const GUARD_UUID = 'devdroid-signin-focus@devdroid.org';
export const GUARD_BUS = { name: 'org.devdroid.FocusGuard', path: '/org/devdroid/FocusGuard', iface: 'org.devdroid.FocusGuard' };
const GUARD_BODY = path.join(path.dirname(fileURLToPath(import.meta.url)), 'gnome-focus-guard.js');
export async function shellVersion({ execute = run, env = process.env } = {}) {
  const m = String((await execute('gnome-shell', ['--version'], { env, timeout: 10000 })).stdout).match(/GNOME Shell (\d+)/);
  if (!m) throw new Error('gnome-shell did not report its version');
  return Number(m[1]);
}
export function guardFiles(major) {
  const modules = major >= 45, body = fs.readFileSync(GUARD_BODY, 'utf8');
  const versions = [...new Set([...(modules ? ['45', '46', '47', '48', '49', '50'] : ['40', '41', '42', '43', '44']), String(major)])];
  const metadata = { uuid: GUARD_UUID, name: 'devdroid sign-in focus guard', description: `Keeps windows of sign-in's own browsers (window class ${WINDOW_CLASS}) from taking focus while agents work in them. Installed by devdroid sign-in setup.`, 'shell-version': versions, version: 1 };
  const extension = modules
    ? `import Clutter from 'gi://Clutter';
import GLib from 'gi://GLib';
import Gio from 'gi://Gio';
import Meta from 'gi://Meta';
import Shell from 'gi://Shell';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import { Extension } from 'resource:///org/gnome/shell/extensions/extension.js';

${body}
export default class DevdroidFocusGuard extends Extension {
  enable() { this._guard = new FocusGuard({ Clutter, GLib, Gio, Meta, Shell, Main, shell: global }); this._guard.enable(); }
  disable() { if (this._guard) this._guard.disable(); this._guard = null; }
}
`
    : `'use strict';
const { Clutter, GLib, Gio, Meta, Shell } = imports.gi;
const Main = imports.ui.main;

${body}
let guard = null;
function init() {}
function enable() { guard = new FocusGuard({ Clutter, GLib, Gio, Meta, Shell, Main, shell: global }); guard.enable(); }
function disable() { if (guard) guard.disable(); guard = null; }
`;
  return { 'metadata.json': JSON.stringify(metadata, null, 2) + '\n', 'extension.js': extension };
}
// gsettings prints a string array as ['a', 'b'], or @as [] when empty.
export function parseStrv(text) {
  return [...String(text).replace(/^@as\s*/, '').matchAll(/'((?:[^'\\]|\\.)*)'/g)].map(m => m[1].replace(/\\(.)/g, '$1'));
}
export const strv = list => `[${list.map(s => `'${s.replace(/[\\']/g, '\\$&')}'`).join(', ')}]`;
const gsettings = async (args, { execute, env }) => (await execute('gsettings', args, { env: busEnv(env), timeout: 10000 })).stdout.trim();
const guardCall = (method, args, { execute, env }) => execute('gdbus', ['call', '--session', '--dest', GUARD_BUS.name, '--object-path', GUARD_BUS.path, '--method', method, ...args], { env: busEnv(env), timeout: 5000 });
// Whether the running shell has the extension loaded: its D-Bus object answers.
export async function guardLoaded({ execute = run, env = process.env } = {}) {
  try { return /uint32 \d+/.test((await guardCall('org.freedesktop.DBus.Properties.Get', [GUARD_BUS.iface, 'Version'], { execute, env })).stdout); }
  catch { return false; }
}
const restartHint = env => (env.XDG_SESSION_TYPE === 'wayland' || env.WAYLAND_DISPLAY && env.XDG_SESSION_TYPE !== 'x11')
  ? 'GNOME Shell loads the extension at your next sign-in: log out and back in once'
  : 'GNOME Shell loads the extension when it restarts: press Alt+F2, type r and press Enter (your windows stay open), or log out and back in';
// Setup installs the extension once, with the person's yes, into their GNOME Shell extensions folder and adds it
// to the enabled list, keeping a copy of that list as it was. A later run refreshes the extension's own files
// if they changed and asks nothing.
export async function focusGuard({ ask, home = os.homedir(), execute = run, env = process.env, platform = process.platform } = {}) {
  if (!await gnome({ platform, env, execute })) return { desktop: 'other', changed: false };
  const major = await shellVersion({ execute, env }), files = guardFiles(major);
  const data = env.XDG_DATA_HOME || path.join(home, '.local', 'share');
  const dir = path.join(data, 'gnome-shell', 'extensions', GUARD_UUID);
  const enabled = parseStrv(await gsettings(['get', 'org.gnome.shell', 'enabled-extensions'], { execute, env }));
  const disabled = parseStrv(await gsettings(['get', 'org.gnome.shell', 'disabled-extensions'], { execute, env }));
  const current = Object.entries(files).every(([name, text]) => { try { return fs.readFileSync(path.join(dir, name), 'utf8') === text; } catch { return false; } });
  const on = enabled.includes(GUARD_UUID) && !disabled.includes(GUARD_UUID);
  const report = { desktop: 'gnome', shell: major, extension: GUARD_UUID };
  if (current && on) {
    const loaded = await guardLoaded({ execute, env });
    return { ...report, state: 'present', changed: false, loaded, ...(loaded ? {} : { restart: restartHint(env) }) };
  }
  if (!on) {
    const answer = await ask();
    if (answer !== 'allow') return { ...report, state: 'absent', changed: false, answer, note: 'Without the extension, agent clicks in a sign-in window may bring it in front of your work; run setup again to add it' };
  }
  const backup = path.join(data, 'gnome-shell', 'enabled-extensions.before-signin');
  if (!fs.existsSync(backup)) { fs.mkdirSync(path.dirname(backup), { recursive: true }); fs.writeFileSync(backup, JSON.stringify({ 'enabled-extensions': enabled, 'disabled-extensions': disabled }, null, 2) + '\n'); }
  // Written beside the folder and swapped in, so the shell never reads a half-written extension.
  const stage = `${dir}.${process.pid}.tmp`;
  fs.rmSync(stage, { recursive: true, force: true }); fs.mkdirSync(stage, { recursive: true });
  for (const [name, text] of Object.entries(files)) fs.writeFileSync(path.join(stage, name), text);
  fs.rmSync(dir, { recursive: true, force: true }); fs.renameSync(stage, dir);
  if (!enabled.includes(GUARD_UUID)) await gsettings(['set', 'org.gnome.shell', 'enabled-extensions', strv([...enabled, GUARD_UUID])], { execute, env });
  if (disabled.includes(GUARD_UUID)) await gsettings(['set', 'org.gnome.shell', 'disabled-extensions', strv(disabled.filter(u => u !== GUARD_UUID))], { execute, env });
  const extensionsOff = await gsettings(['get', 'org.gnome.shell', 'disable-user-extensions'], { execute, env }).catch(() => 'false') === 'true';
  return { ...report, state: on ? 'updated' : 'added', changed: true, dir, backup, loaded: false, restart: restartHint(env),
    ...(extensionsOff ? { note: 'User extensions are switched off in GNOME (the Extensions app); switch them on for the extension to work' } : {}) };
}
export const focusGuardQuestion = () => ['On this GNOME desktop, Chrome brings a sign-in window in front of your work whenever an agent clicks in it.', '', `Install a small GNOME Shell extension (${GUARD_UUID}) so windows of sign-in's own browsers (window class ${WINDOW_CLASS}) never take focus? Your everyday Chrome and every other window are unaffected; your own clicks, Alt+Tab and the overview still bring a sign-in window forward, and so does sign-in when you need to act. GNOME Shell loads it after one restart. Your list of enabled extensions is copied first.`].join('\n');

// Brings that login's window forward through the extension. Not loaded, or no such window: not presented.
// On macOS Chrome does not come forward when a page asks; System Events does it for this login's browser
// process (pid): shown, frontmost, and the window with the task's title raised above Chrome's other windows.
// It needs the Accessibility permission for whatever runs sign-in; without it the window stays where it is.
const MAC_RAISE = `on run argv
  tell application "System Events" to tell (first process whose unix id is (item 1 of argv as integer))
    set visible to true
    set frontmost to true
    try
      perform action "AXRaise" of (first window whose name contains (item 2 of argv))
    end try
  end tell
end run`;
export async function macRaise({ pid, title }, { execute = run } = {}) {
  try {
    await execute('osascript', ['-e', MAC_RAISE, String(pid), String(title || '').slice(0, 60)], { timeout: 10000 });
    return { raised: true, by: 'system-events' };
  } catch (e) { return { raised: false, why: 'macOS did not let sign-in bring the window forward (System Events needs the Accessibility permission)' }; }
}
export async function presentWindow({ pid, title }, { execute = run, env = process.env } = {}) {
  try {
    const out = await guardCall(`${GUARD_BUS.iface}.PresentWindow`, [String(pid), JSON.stringify(title || '')], { execute, env });
    return /\(true,?\)/.test(out.stdout) ? { raised: true, by: 'gnome-shell' } : { raised: false, why: 'GNOME Shell found no window of this login' };
  } catch { return { raised: false, why: 'The sign-in GNOME Shell extension is not loaded' }; }
}
