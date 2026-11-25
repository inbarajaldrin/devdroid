// A file a page offers (a client secret, a key, an export) goes from the browser straight to where it belongs,
// never through an agent: the click is an ordinary drive click with its identity and grant checks, Chrome saves
// into a private folder set for that one click, and the result is written owner-only (mode 600), here or on
// another of the owner's machines. Only field names and a byte count come back.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawn } from 'node:child_process';
import { HOME, insist, privateDir, Refusal } from './core.mjs';

// Runs a command with the content on its standard input; nothing it prints is returned.
function feed(bin, args, { input, timeout = 60000 }) {
  return new Promise((resolve, reject) => {
    const child = spawn(bin, args, { stdio: ['pipe', 'ignore', 'pipe'] });let err = '';
    const timer = setTimeout(() => child.kill(), timeout);
    child.stderr.on('data', c => { err += c; });
    child.on('error', e => { clearTimeout(timer); reject(e); });
    child.on('close', code => { clearTimeout(timer); code === 0 ? resolve() : reject(new Refusal('DOWNLOAD_PLACE_FAILED', `Could not write on the other machine: ${err.slice(-200)}`)); });
    child.stdin.end(input);
  });
}

const pairs = (text, what) => !text ? [] : String(text).split(',').map(p => {
  const at = p.indexOf('=');
  insist(at > 0 && at < p.length - 1, 'USAGE', `${what} takes NAME=VALUE pairs separated by commas`);
  return [p.slice(0, at).trim(), p.slice(at + 1).trim()];
});
const dig = (value, dotted) => dotted.split('.').reduce((v, k) => (v && typeof v === 'object' ? v[k] : undefined), value);

// The saved content: the file itself, or, with --pick/--set, a JSON object of chosen fields.
export function shape(bytes, { pick, set } = {}) {
  const picks = pairs(pick, '--pick'), sets = pairs(set, '--set');
  if (!picks.length && !sets.length) return { content: bytes, keys: null };
  let source; try { source = JSON.parse(bytes.toString('utf8')); } catch { insist(false, 'DOWNLOAD_NOT_JSON', 'The downloaded file is not JSON, so fields cannot be picked'); }
  const out = {};
  for (const [from, to] of picks) { const v = dig(source, from); insist(v !== undefined, 'DOWNLOAD_FIELD_MISSING', `The downloaded file has no ${from}`); out[to] = v; }
  for (const [key, value] of sets) out[key] = value;
  return { content: Buffer.from(JSON.stringify(out, null, 2) + '\n'), keys: Object.keys(out) };
}

// HOST:PATH goes over ssh to one of the owner's machines; anything else is a local path.
export async function place(to, content, { execute = feed } = {}) {
  const remote = /^([A-Za-z0-9][\w.-]*):(.+)$/.exec(to);
  if (remote) {
    const [, host, file] = remote, q = s => `'${s.replace(/'/g, `'\\''`)}'`;
    const target = file.startsWith('~/') ? `"$HOME"/${q(file.slice(2))}` : q(file);
    await execute('ssh', [host, `umask 077 && cat > ${target}.part && chmod 600 ${target}.part && mv ${target}.part ${target}`], { input: content, timeout: 60000 });
    return { host, path: file };
  }
  const file = to.startsWith('~/') ? path.join(os.homedir(), to.slice(2)) : path.resolve(to);
  const part = `${file}.part`;
  fs.writeFileSync(part, content, { mode: 0o600 }); fs.chmodSync(part, 0o600); fs.renameSync(part, file);
  return { path: file };
}

// Waits for one finished file in dir (Chrome writes .crdownload until done).
async function arrival(dir, timeout = 60000, sleep = ms => new Promise(r => setTimeout(r, ms))) {
  for (const end = Date.now() + timeout; Date.now() < end; await sleep(500)) {
    const done = fs.readdirSync(dir).filter(n => !n.endsWith('.crdownload') && !n.startsWith('.'));
    if (done.length) return path.join(dir, done[0]);
  }
  insist(false, 'DOWNLOAD_TIMEOUT', 'The page offered no download within a minute of the click');
}

export async function privateDownload(file, name, a, o, d = {}) {
  insist(o.session && o.click && o.to, 'USAGE', 'download needs --session TASK --click TARGET --to PATH|HOST:PATH');
  const deps = { cdp: (await import('../browser/opencli-bridge.mjs')).browserCDP, drive: (await import('./sign-in.mjs')).drive, root: HOME, ...d };
  const base = path.join(deps.root, 'private-downloads'); privateDir(base);
  const dir = fs.mkdtempSync(path.join(base, 'take-')); fs.chmodSync(dir, 0o700);
  try {
    const saved = await deps.cdp(a.bridge.port, async send => {
      await send('Browser.setDownloadBehavior', { behavior: 'allow', downloadPath: dir });
      try {
        await deps.drive(file, name, a, o.site, ['browser', '--session', o.session, 'click', o.click]);
        return await arrival(dir, deps.timeout, deps.sleep);
      } finally { await send('Browser.setDownloadBehavior', { behavior: 'default' }).catch(() => {}); }
    }, { timeout: 120000 });
    const { content, keys } = shape(fs.readFileSync(saved), o);
    const where = await place(o.to, content, deps);
    return { account: name, saved: where, bytes: content.length, mode: '600', ...(keys ? { keys } : { file: path.basename(saved) }) };
  } finally { fs.rmSync(dir, { recursive: true, force: true }); }
}
