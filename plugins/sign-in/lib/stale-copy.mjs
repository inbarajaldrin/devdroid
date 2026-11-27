// Claude Code keeps earlier plugin versions in its cache, and a session can still call one by its path. Such a
// copy must not run its own (older) code against the shared logins: it hands the command to the installed runtime,
// the one setup keeps current. Only the copy Claude Code has installed, the runtime itself, or a source checkout
// runs its own code.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

export function staleCopy(root, { home = os.homedir(), runtime = path.join(home, '.devdroid', 'browser', 'runtime') } = {}) {
  const real = p => { try { return fs.realpathSync(p); } catch { return path.resolve(p); } };
  const here = real(root);
  if (!here.includes(`${path.sep}.claude${path.sep}plugins${path.sep}cache${path.sep}`)) return null;
  const script = path.join(runtime, 'scripts', 'sign-in.mjs');
  if (!fs.existsSync(script) || here === real(runtime)) return null;
  let installed = [];
  try {
    const plugins = JSON.parse(fs.readFileSync(path.join(home, '.claude', 'plugins', 'installed_plugins.json'), 'utf8')).plugins || {};
    installed = Object.entries(plugins).filter(([k]) => k.split('@')[0] === 'sign-in').flatMap(([, v]) => v).map(v => v?.installPath).filter(Boolean).map(real);
  } catch { /* no record: treat a cache copy as stale */ }
  return installed.includes(here) ? null : script;
}
