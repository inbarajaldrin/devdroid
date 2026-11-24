// KDE Plasma only. Chrome raises and focuses its window whenever DevTools presses the pointer in a page, so on
// Plasma login windows carry their own window class and one KWin rule keeps every window of that class from
// taking focus. When the person must act, KWin itself brings that login's window forward. Other desktops and
// macOS are left exactly as they are.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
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
