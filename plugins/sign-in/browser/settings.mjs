import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { ROOT, read, insist } from '../lib/core.mjs';

export const pins = read(path.join(ROOT, 'browser/versions.json'));
export function platform(system = process.platform, arch = process.arch) {
  const value = system === 'darwin' && ['arm64', 'x64'].includes(arch) ? `mac-${arch}` : system === 'linux' && arch === 'x64' ? 'linux64' : null;
  insist(value, 'PLATFORM_UNSUPPORTED', 'Sign-in supports macOS arm64/x64 and Linux x64'); return value;
}
// Every login runs in the installed Google Chrome, which updates itself; each login keeps its own profile.
export function chromeCandidates({ system = process.platform, env = process.env, home = os.homedir() } = {}) {
  if (env.SIGN_IN_CHROME) return [env.SIGN_IN_CHROME];
  if (system === 'darwin') return ['/Applications/Google Chrome.app', path.join(home, 'Applications/Google Chrome.app')].map(app => path.join(app, 'Contents/MacOS/Google Chrome'));
  return (env.PATH || '').split(path.delimiter).filter(Boolean).flatMap(dir => ['google-chrome-stable', 'google-chrome'].map(name => path.join(dir, name)));
}
export function findChrome(options = {}) {
  for (const file of chromeCandidates(options)) { try { fs.accessSync(file, fs.constants.X_OK); if (fs.statSync(file).isFile()) return file; } catch { /* next candidate */ } }
  return null;
}
export function binary(options = {}) {
  const found = findChrome(options);
  insist(found, 'CHROME_MISSING', (options.system || process.platform) === 'darwin'
    ? 'Google Chrome is not installed. Install Google Chrome into Applications, then run setup again'
    : 'Google Chrome is not installed. Install the google-chrome-stable package from Google for your distribution (it provides google-chrome-stable), then run setup again');
  return found;
}
