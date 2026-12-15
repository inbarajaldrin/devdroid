import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { HOME, insist, local, locked, atomicJSON, quote, run } from './core.mjs';
import { load, accountAt, canonical, validate, releaseAlias } from './accounts.mjs';
import { approveOnScreen } from './approval.mjs';
import { lifecycleFile } from './bridge-lifecycle.mjs';
import { extensionMigrationFile } from './legacy-control.mjs';

export async function removeLogin(file, name, dependencies = {}) {
  const a = accountAt(load(file), name), expected = JSON.stringify(a);
  insist(local(a.machine), 'HUMAN_STEP_ON_HOLDER', 'Remove the login on the machine that holds it');
  const d = { root: HOME, home: os.homedir(), approve: approveOnScreen, execute: run,
    stop: async () => (await import('../browser/ext-bridge.mjs')).command(file, 'bridge-down', name, { leaseLocked: true }),
    pid: async () => (await import('../browser/ext-bridge.mjs')).profilePid(a.bridge.profileDir),
    sleep: ms => new Promise(r => setTimeout(r, ms)), ...dependencies };
  const answer = await d.approve('Sign-in: remove a login', `Permanently remove login ${name}?\nProfile: ${a.bridge.profileDir}\nIts browser will close and its saved sign-ins, Chrome profile and login tools will be deleted. Skills created for this login will be removed. This cannot be undone. Other logins stay in place.`);
  insist(answer === 'allow', 'REMOVE_NOT_CONFIRMED', 'The person must confirm removal in the on-screen window; nothing was removed');
  return locked(lifecycleFile(a, d.root), () => locked(file, async () => {
    const data = load(file);
    insist(JSON.stringify(accountAt(data, name)) === expected, 'ACCOUNT_CHANGED', 'The login changed while awaiting confirmation; nothing was removed');
    const profile = canonical(a.bridge.profileDir), contains = (parent, child) => child === parent || child.startsWith(parent + path.sep);
    insist(![file, d.root, d.home].some(p => contains(profile, canonical(p))), 'PROFILE_PATH', 'The profile contains other user data; nothing was removed');
    for (const [other, b] of Object.entries(data.accounts)) if (other !== name && local(b.machine)) {
      const second = canonical(b.bridge.profileDir);
      insist(!contains(profile, second) && !contains(second, profile), 'PROFILE_PATH', 'Login profiles overlap; nothing was removed');
    }
    await d.stop();
    for (let i = 0; i < 100 && await d.pid(); i++) await d.sleep(200);
    insist(!await d.pid(), 'BRIDGE_RUNNING', 'The login browser has not closed; nothing was removed');
    await releaseAlias(data,name,{execute:d.execute});
    const migration=extensionMigrationFile(d.root,a.bridge.profileDir);
    fs.rmSync(a.bridge.profileDir, { recursive: true, force: true });
    fs.rmSync(migration, { force: true });
    fs.rmSync(path.join(d.root, 'tools', name), { recursive: true, force: true });
    // Only generated skills for this exact account source and login belong to this removal.
    const source = `--accounts ${quote(path.resolve(file))}`, marker = `Use sign-in login \`${name}\``;
    for (const harness of ['.claude', '.codex', '.agents']) for (const site of Object.keys(a.sites)) {
      const directory = path.join(d.home, harness, 'skills', site), skill = path.join(directory, 'SKILL.md');
      if (!fs.existsSync(skill)) continue;
      const text = fs.readFileSync(skill, 'utf8');
      if (text.includes(marker) && text.includes(source)) fs.rmSync(directory, { recursive: true, force: true });
    }
    delete data.accounts[name];
    for (const site of Object.keys(a.sites)) if (!Object.values(data.accounts).some(b => Object.hasOwn(b.sites, site))) delete data.rulings[`site-skill.${site}`];
    for (const key of Object.keys(data.rulings || {})) if (new RegExp(`^(email|blocked|service|scope|instructions|console|grant|cookies)\\.${name}(\\.|$)`).test(key)) delete data.rulings[key];
    validate(data); atomicJSON(file, data);
    fs.rmSync(path.join(d.root, 'owned', name + '.json'), { force: true });
    return { login: name, removed: true };
  }));
}
