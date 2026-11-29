// A login's Chrome must never start without its saved sign-ins. On macOS Chrome keeps the key to its cookie store in
// the Keychain; when macOS will not hand it over (it needed to ask the person, and the process that started Chrome
// cannot show a question), Chrome starts with an empty store and the login is signed out of everything. So before a
// login's Chrome starts, its cookie store is copied aside; once Chrome is up, if Chrome reports the Keychain failed or
// the store went from some cookies to none, that Chrome is stopped and the copy put back.
import fs from 'node:fs';
import path from 'node:path';

const STORES = ['Default/Cookies', 'Default/Cookies-journal', 'Default/Network/Cookies', 'Default/Network/Cookies-journal'];
const SNAPSHOT = '.sign-in-cookies-before-start';
// Chrome's own log lines when it could not get its storage key.
const KEY_FAILED = /Keychain lookup failed|Encryption is not available/;

export function cookieCount(profileDir) {
  for (const rel of ['Default/Network/Cookies', 'Default/Cookies']) {
    const db = path.join(profileDir, rel);
    if (!fs.existsSync(db)) continue;
    const dir = fs.mkdtempSync(path.join(profileDir, '.count-')), copy = path.join(dir, 'c');
    try {
      fs.copyFileSync(db, copy);
      const { DatabaseSync } = process.getBuiltinModule('node:sqlite');
      const sql = new DatabaseSync(copy, { readOnly: true });
      try { return Number(sql.prepare('select count(*) as n from cookies').get().n); } finally { sql.close(); }
    } catch { return null; } finally { fs.rmSync(dir, { recursive: true, force: true }); }
  }
  return 0;
}
export function snapshot(profileDir) {
  const dir = path.join(profileDir, SNAPSHOT);
  fs.rmSync(dir, { recursive: true, force: true });
  const files = STORES.filter(rel => fs.existsSync(path.join(profileDir, rel)));
  for (const rel of files) { fs.mkdirSync(path.dirname(path.join(dir, rel)), { recursive: true, mode: 0o700 }); fs.copyFileSync(path.join(profileDir, rel), path.join(dir, rel)); fs.chmodSync(path.join(dir, rel), 0o600); }
  return { dir, files, count: files.length ? cookieCount(profileDir) : 0 };
}
// Why this start lost the saved sign-ins, or null when it did not.
export function lost(profileDir, snap, logText = '') {
  if (KEY_FAILED.test(logText)) return 'Chrome could not get its storage key from the macOS Keychain';
  if (snap?.count > 0 && cookieCount(profileDir) === 0) return 'Chrome started with none of the saved cookies';
  return null;
}
export function restore(profileDir, snap) {
  for (const rel of STORES) if (!snap.files.includes(rel)) fs.rmSync(path.join(profileDir, rel), { force: true });
  for (const rel of snap.files) { fs.copyFileSync(path.join(snap.dir, rel), path.join(profileDir, rel)); fs.chmodSync(path.join(profileDir, rel), 0o600); }
  discard(snap);
}
export function discard(snap) { if (snap?.dir) fs.rmSync(snap.dir, { recursive: true, force: true }); }
export const STORE_LOST_HELP = 'The saved sign-ins were put back and that Chrome was stopped. macOS lets a program ask for the Keychain only when it runs as part of the desktop session: a background service (for example a launchd agent without ProcessType Interactive) cannot. Start the login from a terminal or app on this Mac, or mark the service that runs your agents interactive. If macOS then asks whether Google Chrome may use "Chrome Safe Storage", choose Always Allow';
