import {setupProtection} from '../browser/protection.mjs';
import extension,{runtimeFolders,runtimeFiles} from '../extensions.mjs';
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import {pathToFileURL} from 'node:url';
import { ROOT, HOME, insist, Refusal, run, json, read, privateDir, writeNew, locked,atomicJSON } from './core.mjs';
import { load,validate } from './accounts.mjs';
import {reviewedIdentity} from '../browser/identity.mjs';
import {installAdapters} from './adapters.mjs';
import { pins, platform, binary } from '../browser/settings.mjs';
import { daemonStatus } from './daemon.mjs';
import {patchOpenCLI,patchExtensionTransport,TRANSPORT_MARK} from '../browser/private-opencli.mjs';
import {assertPrivateMigration,installationDaemons,stopInstallationDaemon,retireLegacyExtensions,pendingExtensionMigrations,daemonFile} from './legacy-control.mjs';
import { patchExtension, readsPatched } from '../browser/extension-reads.mjs';
import { focusRule, focusRuleQuestion, focusGuard, focusGuardQuestion, kdePlasma, gnome } from '../browser/desktop.mjs';
// On KDE Plasma, setup offers the one window rule that keeps login windows from taking focus, and on GNOME the
// shell extension that does the same; the person answers in a window on their screen. Elsewhere nothing is
// asked or changed.
async function desktopFocus() {
  const ask = question => async () => {
    try { return await (await import('./approval.mjs')).approveOnScreen('Sign-in setup', question()); }
    catch { return 'no-window'; }
  };
  if (await kdePlasma()) return focusRule({ ask: ask(focusRuleQuestion) });
  if (await gnome()) return focusGuard({ ask: ask(focusGuardQuestion) });
  return { desktop: 'other', changed: false };
}
const focusReport = focus => focus.desktop === 'other' ? {} : { focusRule: focus };
export const digest = (bytes, algorithm = 'sha256', encoding = 'hex') => crypto.createHash(algorithm).update(bytes).digest(encoding);
export function checksum(bytes, expected, algorithm = 'sha256', encoding = 'hex') {
  insist(digest(bytes, algorithm, encoding) === expected, 'CHECKSUM_MISMATCH', `${algorithm} checksum mismatch`);
}
export function fileHashes(root, relative = '') {
  const result = {};
  for (const name of fs.readdirSync(path.join(root, relative))) {
    const key = path.join(relative, name), file = path.join(root, key);
    const s = fs.lstatSync(file);
    if (s.isSymbolicLink()) result[key] = `link:${fs.readlinkSync(file)}`;
    else if (s.isDirectory()) Object.assign(result, fileHashes(root, key));
    else if (s.isFile()) result[key] = digest(fs.readFileSync(file));
  }
  return result;
}
export function verifyFiles(root, expected) {
  const actual = fileHashes(root);
  insist(JSON.stringify(Object.keys(actual).sort()) === JSON.stringify(Object.keys(expected).sort()), 'INSTALL_CHANGED', `Installed file list changed: ${root}`);
  for (const [file, hash] of Object.entries(expected)) insist(actual[file] === hash, 'INSTALL_CHANGED', `Installed bytes changed: ${path.join(root, file)}`);
}
export function verifyRuntime(root = ROOT) {
  const expected = read(path.join(root, 'browser/runtime.sha256.json'));
  for (const [file, hash] of Object.entries(expected)) {
    insist(!path.isAbsolute(file) && !file.split('/').includes('..'), 'CHECKSUM_MANIFEST', 'Runtime paths must be relative');
    checksum(fs.readFileSync(path.join(root, file)), hash);
  }
  return expected;
}
const components = () => ['opencli', `opencli-extension/${pins.extension.version}`, 'runtime'];
// Exclude Chrome for Testing pins and receipt entries from active installation verification.
// Keep its folder available for reading legacy login state during carry.
export function currentReceipt(receipt) {
  if (!receipt?.pins?.chrome) return receipt;
  const { chrome, ...rest } = receipt.pins;
  return { ...receipt, pins: rest, files: Object.fromEntries(Object.entries(receipt.files || {}).filter(([item]) => !item.startsWith('chrome/'))) };
}
// Google Chrome updates itself, so its version is reported, never pinned.
export async function chromeVersion(execute = run, chrome = binary()) {
  const version = (await execute(chrome, ['--version'])).stdout.trim();
  insist(/Google Chrome \d+\./.test(version), 'CHROME_VERSION', `${chrome} is not Google Chrome (${version || 'no version'})`);
  return version;
}
export async function download(url, dest, hash, algorithm = 'sha256', encoding = 'hex', fetcher = fetch) {
  const response = await fetcher(url, { signal: AbortSignal.timeout(300000) });
  insist(response.ok, 'DOWNLOAD_FAILED', `Download failed (${response.status}): ${url}`);
  const bytes = Buffer.from(await response.arrayBuffer());
  checksum(bytes, hash, algorithm, encoding);
  fs.writeFileSync(dest, bytes, { mode: 0o600, flag: 'wx' });
}
async function extract(archive, dest) {
  privateDir(dest);
  if (process.platform === 'darwin') await run('ditto', ['-x', '-k', archive, dest]);
  else await run('unzip', ['-q', archive, '-d', dest]);
}
function dependencyLock() {
  const lock = read(path.join(ROOT, 'browser/package-lock.json'));
  const cli = lock.packages['node_modules/@jackwener/opencli'];
  insist(cli?.version === pins.opencli.version && cli?.integrity === pins.opencli.integrity, 'LOCK_MISMATCH', 'OpenCLI package lock does not match its pin');
  for (const [name, entry] of Object.entries(lock.packages)) if (name) insist(entry.integrity && entry.resolved?.startsWith('https://registry.npmjs.org/'), 'LOCK_MISMATCH', 'Every npm dependency must have registry URL and integrity');
}
// Login data is private to its owner. Earlier installs created the folder readable by
// others; setup makes an owned, real folder private instead of refusing every command.
export function privateRoot(root) {
  if (!fs.existsSync(root)) return;
  const stat = fs.lstatSync(root);
  insist(stat.isDirectory() && !stat.isSymbolicLink() && stat.uid === process.getuid(), 'CONTROL_PERMISSIONS', 'Login data directory must be a folder that belongs to this user');
  if (stat.mode & 0o077) fs.chmodSync(root, 0o700);
}

export async function migrateLegacyLabels(file) {
  if(!fs.existsSync(file))return;
  return locked(file,()=>{
    const data=load(file);let changed=false;
    for(const a of Object.values(data.accounts))for(const s of Object.values(a.sites)){
      const i=s.identity;
      if(i?.kind!=='generic'||!i.expected?.marker||reviewedIdentity(i))continue;
      i.expectedLegacy ||= {...i.expected};i.expectedLegacySource='pre-agent-review';i.expected={};changed=true;
    }
    if(changed){validate(data);atomicJSON(file,data);}
  });
}

export async function setup(accountsFile, accountsFrom, dependencies = {}) {
  const d = { execute: run, download, extract, root: HOME, target: platform(), chrome: null, focusRule: desktopFocus, setupDeadline: Date.now()+600000, ...dependencies };
  insist(Number(process.versions.node.split('.')[0]) >= 22, 'NODE_VERSION', 'Node 22 or newer is required');
  verifyRuntime(); dependencyLock();
  privateRoot(d.root);
  const chrome = d.chrome || binary(d.chromeSearch);
  // Validate every supplied input before staging or installing anything.
  const imported = accountsFrom ? validate(read(path.resolve(accountsFrom))) : null;
  insist(!imported||!Object.keys(imported.rulings||{}).length&&Object.values(imported.accounts).every(a=>!extension.hasAuthorization(a)&&!a.permissions.length),'SETUP_AUTHORIZATION_IMPORT','Setup cannot import authorization, grants, Production attestations or rulings; use human steps');
  const before=fs.existsSync(accountsFile)?read(accountsFile):null;
  const interviewOnly=before&&Object.keys(before.accounts||{}).length===0&&Object.keys(before.rulings||{}).length>0;
  const destinationReady=()=>!fs.existsSync(accountsFile)||interviewOnly&&JSON.stringify(read(accountsFile))===JSON.stringify(before);
  insist(!imported || destinationReady(), 'ACCOUNTS_EXISTS', 'Accounts file exists; setup never overwrites accounts');
  if (fs.existsSync(accountsFile)) load(accountsFile);
  const savedSignIns = await setupProtection({root:d.root,...d.protection});
  const receiptFile = path.join(d.root, 'install.json');
  if (fs.existsSync(receiptFile)) {
    insist(!imported, 'ALREADY_INSTALLED', 'Use create for a new account on an installed browser layer');
    await assertPrivateMigration(accountsFile,d.root,d.execute);
    const moved = await movePins(d, receiptFile, accountsFile);
    const upgraded = await upgradeRuntime(d, receiptFile, accountsFile);
    await migrateLegacyLabels(accountsFile);
    const report = await doctor(accountsFile, { ...d, connectivity: false });
    const focus = await d.focusRule().catch(e => ({ desktop: 'unknown', rule: 'unknown', changed: false, error: e.message }));
    return { ...report, savedSignIns, adapters:installAdapters({user:d.adapterDir}), ...(moved ? { pinsMoved: moved } : {}), ...(upgraded ? { runtimeUpgraded: upgraded } : {}), ...focusReport(focus) };
  }
  return locked(path.join(d.root, 'setup'), async () => {
    const relative = components();
    const extensionComponent=`opencli-extension/${pins.extension.version}`;
    for (const item of relative) insist(item===extensionComponent||!fs.existsSync(path.join(d.root, item)), 'INSTALL_EXISTS', `Refusing to replace ${path.join(d.root, item)}; inspect with doctor`);
    const stage = fs.mkdtempSync(path.join(d.root, '.setup-'));
    fs.chmodSync(stage, 0o700);
    try {
      const cliDir = path.join(stage, 'opencli'); privateDir(cliDir);
      for (const name of ['package.json', 'package-lock.json']) fs.copyFileSync(path.join(ROOT, 'browser', name), path.join(cliDir, name));
      await d.execute('npm', ['ci', '--prefix', cliDir, '--ignore-scripts', '--no-audit', '--no-fund'], { timeout: 300000 });
      const extZip = path.join(stage, 'extension.zip'), extDir = path.join(stage, 'opencli-extension', pins.extension.version);
      await d.download(pins.extension.url, extZip, pins.extension.sha256);
      await d.extract(extZip, extDir); fs.unlinkSync(extZip);
      insist(read(path.join(extDir, 'manifest.json')).version === pins.extension.version, 'EXTENSION_VERSION', 'Wrong extension manifest version');
      patchExtension(extDir);
      const version = (await d.execute(path.join(cliDir, 'node_modules/.bin/opencli'), ['--version'])).stdout.trim();
      insist(version === pins.opencli.version, 'OPENCLI_VERSION', 'Wrong installed OpenCLI version');
      (d.privateTransport||((cli,ext)=>{patchOpenCLI(cli,d.root);patchExtensionTransport(ext); }))(cliDir,extDir);
      const existingExtension=path.join(d.root,extensionComponent);
      if(fs.existsSync(existingExtension))verifyFiles(existingExtension,fileHashes(extDir));
      const browser = await chromeVersion(d.execute, chrome);
      const runtime = path.join(stage, 'runtime'); privateDir(runtime);
      for (const dir of ['lib', 'scripts', 'browser', 'skills', 'adapters', '.claude-plugin', ...runtimeFolders]) fs.cpSync(path.join(ROOT, dir), path.join(runtime, dir), { recursive: true });
      for (const name of ['README.md', 'accounts.example.json','LICENSE','NOTICE',...runtimeFiles]) fs.copyFileSync(path.join(ROOT, name), path.join(runtime, name));
      verifyRuntime(runtime);
      const receipt = { version: 1, platform: d.target, pins, files: {} };
      for (const item of relative) receipt.files[item] = fileHashes(path.join(stage, item));
      const publish = () => {
        // Recheck after downloads; an account created in the meantime must never
        // be overwritten or strand an otherwise successful installation.
        insist(!imported || destinationReady(), 'ACCOUNTS_EXISTS', 'Accounts file appeared or changed during setup; no component was published');
        for (const item of relative) {
          if(item===extensionComponent&&fs.existsSync(path.join(d.root,item)))verifyFiles(path.join(d.root,item),receipt.files[item]);
          else insist(!fs.existsSync(path.join(d.root, item)), 'INSTALL_EXISTS', `Component appeared during setup: ${item}`);
        }
        // Publish only completed, validated components. Existing profiles are
        // never modified, copied or opened by setup.
        for (const item of relative) {
          if(item===extensionComponent&&fs.existsSync(path.join(d.root,item)))continue;
          privateDir(path.dirname(path.join(d.root, item)));
          fs.renameSync(path.join(stage, item), path.join(d.root, item));
        }
        if (imported){if(interviewOnly)atomicJSON(accountsFile,{...imported,rulings:before.rulings});else writeNew(accountsFile, imported);}
        writeNew(receiptFile, receipt);
      };
      if (imported) await locked(accountsFile, publish); else publish();
      await migrateLegacyLabels(accountsFile);
      const focus = await d.focusRule().catch(e => ({ desktop: 'unknown', rule: 'unknown', changed: false, error: e.message }));
      return { ...focusReport(focus), savedSignIns, adapters:installAdapters({user:d.adapterDir}), installed: true, root: d.root, accountsFile, accountsImported: !!imported, bridgesStarted: false, pins, chrome: { path: chrome, version: browser, updates: 'Google Chrome updates itself; doctor reports the version in use' } };
    } finally { fs.rmSync(stage, { recursive: true, force: true }); }
  });
}
// Runtime and transport changes are verified against their receipts before updating.
// The previous runtime is kept beside it; accounts and profiles retain their data.
// New pins (a newer OpenCLI and extension) move an installation forward in one locked step: both are fetched and
// verified to the side first; the login browsers close (refused while any is busy) and sign-in's own OpenCLI daemon
// stops, since the extension and daemon must match; then the new folders take their places, the old OpenCLI is kept
// as a backup and the receipt records the new pins and hashes. Browsers and the daemon start again on their next use.
const ownDaemon = root => path.join(root, 'opencli', 'node_modules', '@jackwener', 'opencli', 'dist', 'src', 'daemon.js');
// Only this installation's private daemon may stop during a pin update.
async function stopStaleDaemon(root, execute = run) {
  const current = await daemonStatus();
  if (!current || current.daemonVersion === pins.opencli.version) return;
  let command = ''; try { command = (await execute('ps', ['-ww', '-o', 'command=', '-p', String(current.pid)])).stdout.trim(); } catch { /* gone */ }
  insist(command.includes(ownDaemon(root)), 'DAEMON_RUNNING', 'The private socket is served by an unrecognized daemon; inspect it before updating');
  try { process.kill(current.pid, 'SIGTERM'); } catch { /* already gone */ }
  for (let i = 0; i < 40; i++) { const now = await daemonStatus(); if (!now || now.daemonVersion === pins.opencli.version) return; await new Promise(r => setTimeout(r, 250)); }
  insist(false, 'DAEMON_RUNNING', 'The old OpenCLI daemon did not stop; stop it, then run setup again');
}
async function closeLogins(accountsFile, root) {
  const { command, profilePid } = await import('../browser/ext-bridge.mjs');
  const { local } = await import('./core.mjs');
  if (!fs.existsSync(accountsFile)) return;
  for (const [name, a] of Object.entries(load(accountsFile).accounts)) {
    if (!local(a.machine) || !await profilePid(a.bridge.profileDir)) continue;
    await command(accountsFile, 'bridge-down', name);
    for (let i = 0; i < 60 && await profilePid(a.bridge.profileDir); i++) await new Promise(r => setTimeout(r, 250));
    insist(!await profilePid(a.bridge.profileDir), 'BRIDGE_RUNNING', `The ${name} login browser is busy; finish its work and run setup again`);
  }
}
// Used by an explicit runtime update: busy or unowned browsers retain their leases.
// Only this installation's stock daemon may be stopped; login profiles stay in place.
export async function controlRuntime(action,accountsFile,dependencies={}) {
  const d={root:HOME,execute:run,status:daemonStatus,closeLogins,...dependencies};
  insist(fs.existsSync(path.join(d.root,'install.json')),'NOT_INSTALLED','Browser runtime is not installed; nothing was started');
  if(action==='runtime-start'){
    // A restored runtime must start with its own pins, even while the newer
    // plugin remains installed. This also supports runtimes predating this CLI.
    const compatible=d.compatible||(await import(pathToFileURL(path.join(d.root,'runtime/lib/daemon.mjs')).href)).compatible;
    const daemon=await compatible({start:true,execute:d.execute,status:d.status});
    return {ready:true,daemonVersion:daemon.daemonVersion};
  }
  insist(action==='runtime-stop','USAGE','Use runtime-start or runtime-stop');
  await d.closeLogins(accountsFile,d.root);
  const current=await d.status();
  if(!current){for(const daemon of await installationDaemons(d.root,d.execute))await stopInstallationDaemon(d.root,daemon,d.execute);return {stopped:true};}
  insist(Number.isSafeInteger(current.pid)&&current.pid>1,'DAEMON_NOT_OWNED','Daemon has no verifiable process id; no process was stopped');
  const command=(await d.execute('ps',['-ww','-o','command=','-p',String(current.pid)])).stdout.trim();
  insist(command.includes(ownDaemon(d.root)),'DAEMON_NOT_OWNED','Another OpenCLI owns the daemon. Stop its work and daemon before updating sign-in.');
  await d.execute('kill',['-TERM',String(current.pid)]);
  const end=Date.now()+10000;
  while(await d.status()){
    insist(Date.now()<end,'DAEMON_RUNNING','The browser daemon did not stop; inspect its process before retrying');
    await new Promise(resolve=>setTimeout(resolve,100));
  }
  return {stopped:true};
}
async function movePins(d, receiptFile, accountsFile) {
  const recorded = currentReceipt(read(receiptFile));
  if (recorded.version !== 1 || JSON.stringify(recorded.pins) === JSON.stringify(pins)) return null;
  return locked(path.join(d.root, 'setup'), async () => {
    const stage = fs.mkdtempSync(path.join(d.root, '.pins-'));
    fs.chmodSync(stage, 0o700);
    try {
      const cliDir = path.join(stage, 'opencli'); privateDir(cliDir);
      for (const name of ['package.json', 'package-lock.json']) fs.copyFileSync(path.join(ROOT, 'browser', name), path.join(cliDir, name));
      await d.execute('npm', ['ci', '--prefix', cliDir, '--ignore-scripts', '--no-audit', '--no-fund'], { timeout: 300000 });
      insist((await d.execute(path.join(cliDir, 'node_modules/.bin/opencli'), ['--version'])).stdout.trim() === pins.opencli.version, 'OPENCLI_VERSION', 'Wrong downloaded OpenCLI version');
      const extComponent = `opencli-extension/${pins.extension.version}`, extDir = path.join(stage, extComponent), zip = path.join(stage, 'extension.zip');
      await d.download(pins.extension.url, zip, pins.extension.sha256);
      await d.extract(zip, extDir); fs.unlinkSync(zip);
      insist(read(path.join(extDir, 'manifest.json')).version === pins.extension.version, 'EXTENSION_VERSION', 'Wrong extension manifest version');
      patchExtension(extDir);
      (d.privateTransport||((cli,ext)=>{patchOpenCLI(cli,d.root);patchExtensionTransport(ext); }))(cliDir,extDir);
      await (d.closeLogins || closeLogins)(accountsFile, d.root);
      await (d.stopDaemon || stopStaleDaemon)(d.root, d.execute);
      const backup = path.join(d.root, `opencli-backup-${recorded.pins.opencli.version}-${Date.now()}`);
      if (fs.existsSync(path.join(d.root, 'opencli'))) fs.renameSync(path.join(d.root, 'opencli'), backup);
      fs.renameSync(cliDir, path.join(d.root, 'opencli'));
      const target = path.join(d.root, extComponent);
      if (fs.existsSync(target)) verifyFiles(target, fileHashes(extDir)); else { privateDir(path.dirname(target)); fs.renameSync(extDir, target); }
      const files = Object.fromEntries(Object.entries(recorded.files).filter(([k]) => !k.startsWith('opencli-extension/')));
      files.opencli = fileHashes(path.join(d.root, 'opencli')); files[extComponent] = fileHashes(target);
      atomicJSON(receiptFile, { ...recorded, pins, files });
      return { from: { opencli: recorded.pins.opencli.version, extension: recorded.pins.extension.version }, to: { opencli: pins.opencli.version, extension: pins.extension.version }, backup };
    } finally { fs.rmSync(stage, { recursive: true, force: true }); }
  });
}
async function upgradeRuntime(d, receiptFile, accountsFile) {
  const recorded = read(receiptFile), receipt = currentReceipt(recorded);
  insist(receipt.version === 1 && JSON.stringify(receipt.pins) === JSON.stringify(pins), 'INSTALL_PIN_MISMATCH', 'Installation pins differ; no upgrade was attempted');
  if (receipt !== recorded) atomicJSON(receiptFile, receipt);
  const cliDir=path.join(d.root,'opencli'),extDir=path.join(d.root,'opencli-extension',pins.extension.version);
  verifyFiles(cliDir,receipt.files.opencli);verifyFiles(extDir,receipt.files['opencli-extension/'+pins.extension.version]);
  const legacy=fs.existsSync(daemonFile(d.root))&&!fs.readFileSync(daemonFile(d.root),'utf8').startsWith(TRANSPORT_MARK);
  let pending=await retireLegacyExtensions(accountsFile,d.root,d.chrome||binary(),{launch:d.maintenanceLaunch,pendingOnly:!legacy});
  (d.privateTransport||((cli,ext)=>{patchOpenCLI(cli,d.root);patchExtensionTransport(ext); }))(cliDir,extDir);
  receipt.files.opencli=fileHashes(cliDir);receipt.files['opencli-extension/'+pins.extension.version]=fileHashes(extDir);
  atomicJSON(receiptFile,receipt);
  // Retry only protected, pending copies after publishing the private transport.
  // A completed Chrome launch can leave its key store warm. Share two minutes across retries,
  // reserving a minute of the updater's ten-minute setup budget for completion.
  const deadline=Math.min(d.setupDeadline-60000,Date.now()+120000);
  for(let retry=0;pending.length&&retry<2&&Date.now()+40000<deadline;retry++){
    pending=await retireLegacyExtensions(accountsFile,d.root,d.chrome||binary(),{launch:d.maintenanceLaunch,pendingOnly:true,deadline});
  }
  // Verify an extension against its receipt before applying a missing page-script wrapper,
  // then record the patched hashes. Running browsers load it on their next start.
  const extensionKey = `opencli-extension/${pins.extension.version}`, extensionDir = path.join(d.root, extensionKey);
  let extension = null;
  if (receipt.files?.[extensionKey] && fs.existsSync(extensionDir) && !readsPatched(extensionDir)) {
    extension = await locked(path.join(d.root, 'setup'), async () => {
      verifyFiles(extensionDir, receipt.files[extensionKey]);
      patchExtension(extensionDir);
      atomicJSON(receiptFile, { ...read(receiptFile), files: { ...read(receiptFile).files, [extensionKey]: fileHashes(extensionDir) } });
      return { extension: 'page scripts read attributes safely; takes effect when the login browser next starts' };
    });
  }
  const installed = path.join(d.root, 'runtime');
  const source = JSON.stringify(read(path.join(ROOT, 'browser/runtime.sha256.json')));
  let current = null;
  try { current = JSON.stringify(read(path.join(installed, 'browser/runtime.sha256.json'))); } catch { /* absent runtime is repaired by doctor's report */ }
  if (current === source) return extension;
  return locked(path.join(d.root, 'setup'), async () => {
    const stage = fs.mkdtempSync(path.join(d.root, '.upgrade-'));
    fs.chmodSync(stage, 0o700);
    try {
      const runtime = path.join(stage, 'runtime'); privateDir(runtime);
      for (const dir of ['lib', 'scripts', 'browser', 'skills', 'adapters', '.claude-plugin', ...runtimeFolders]) fs.cpSync(path.join(ROOT, dir), path.join(runtime, dir), { recursive: true });
      for (const name of ['README.md', 'accounts.example.json','LICENSE','NOTICE',...runtimeFiles]) fs.copyFileSync(path.join(ROOT, name), path.join(runtime, name));
      verifyRuntime(runtime);
      const backup = path.join(d.root, 'runtime-backup-' + Date.now());
      if (fs.existsSync(installed)) fs.renameSync(installed, backup);
      fs.renameSync(runtime, installed);
      const now = read(receiptFile);
      atomicJSON(receiptFile, { ...now, files: { ...now.files, runtime: fileHashes(installed) } });
      return { from: current ? 'older runtime' : 'missing runtime', backup: fs.existsSync(backup) ? backup : null, ...(extension || {}) };
    } finally { fs.rmSync(stage, { recursive: true, force: true }); }
  });
}
export async function doctor(accountsFile, dependencies = {}) {
  const d = { root: HOME, execute: run, connectivity: true, status:daemonStatus, chrome: null, ...dependencies }, checks = [];
  const examine = async (name, work) => {
    try { checks.push({ name, ok: true, detail: await work() }); return true; }
    catch (e) { checks.push({ name, ok: false, code: e.code || 'CHECK_FAILED', error: e.message }); return false; }
  };
  const sourceOK = await examine('runtime-source', () => { verifyRuntime(); dependencyLock(); return 'checksums and dependency integrity match'; });
  await examine('accounts', () => ({ accounts: Object.keys(load(accountsFile).accounts) }));
  await extension.doctor(examine,d.root);
  const installedOK = await examine('installed-files', () => {
    const receipt = currentReceipt(read(path.join(d.root, 'install.json')));
    insist(receipt.version === 1 && JSON.stringify(receipt.pins) === JSON.stringify(pins), 'INSTALL_PIN_MISMATCH', 'Installation pins differ; no repair was attempted');
    insist(receipt.files && JSON.stringify(Object.keys(receipt.files).sort()) === JSON.stringify(components().sort()) && components().every(item => Object.keys(receipt.files[item]).length > 0), 'INSTALL_RECEIPT', 'Installation receipt must cover all three components');
    for (const [item, hashes] of Object.entries(receipt.files)) verifyFiles(path.join(d.root, item), hashes);
    for (const [file, hash] of Object.entries(verifyRuntime())) checksum(fs.readFileSync(path.join(d.root, 'runtime', file)), hash);
    return { platform: receipt.platform, components: Object.keys(receipt.files) };
  });
  if (!sourceOK || !installedOK) {
    for (const name of ['opencli-version', 'extension-version', 'chrome-version', ...(d.connectivity ? ['daemon-status'] : [])]) checks.push({ name, ok: false, skipped: true, reason: 'integrity-not-proven' });
    throw new Refusal('DOCTOR_FAILED', 'Installed integrity is not proven; no binary was executed', { healthy: false, checks, repaired: false });
  }
  await examine('private-control-migration',()=>assertPrivateMigration(accountsFile,d.root,d.execute));
  const cli = path.join(d.root, 'opencli/node_modules/.bin/opencli');
  await examine('opencli-version', async () => {
    const version = (await d.execute(cli, ['--version'])).stdout.trim();
    insist(version === pins.opencli.version, 'OPENCLI_VERSION', `Found ${version}`); return version;
  });
  await examine('extension-version', () => {
    const version = read(path.join(d.root, 'opencli-extension', pins.extension.version, 'manifest.json')).version;
    insist(version === pins.extension.version, 'EXTENSION_VERSION', `Found ${version}`); return version;
  });
  await examine('chrome-version', async () => chromeVersion(d.execute, d.chrome || binary()));
  if (d.connectivity) await examine('daemon-status', async () => {
    const report=await d.status();
    insist(report?.daemonVersion===pins.opencli.version,'DAEMON_CONFLICT','Matching daemon is not running; doctor does not start or replace it');
    return {daemonVersion:report.daemonVersion,profiles:report.profiles?.length||0,probe:'status-only',spawned:false};
  });
  if(d.connectivity)await examine('bridge-work',()=>d.bridgeStatus?d.bridgeStatus(accountsFile):(import('../browser/ext-bridge.mjs').then(layer=>layer.command(accountsFile,'state'))));
  const extensionMigrations=pendingExtensionMigrations(accountsFile,d.root);
  const report = { healthy: checks.every(c => c.ok), checks, repaired: false, ...(extensionMigrations.length?{extensionMigrations}:{}) };
  insist(report.healthy, 'DOCTOR_FAILED', 'Browser layer needs attention; no repair was attempted', report);
  return report;
}
