// One saved choice for every login Chrome on this machine. No credential values are inspected here.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {HOME, insist, read, atomicJSON, privateDir, locked, run, machineId, Refusal} from '../lib/core.mjs';
import {desktopSession, keyringReady} from './linux-session.mjs';

export const PROTECTION_QUESTION = `Should your computer password protect your saved sign-ins?
This laptop's disk isn't encrypted, so someone who takes it could read its files without logging in.
- A. Yes: your saved sign-ins are locked with your computer password, so nobody can use them without it, even by reading the disk. After a restart, your agents can't use those websites until you log in on this computer's own login screen. Connecting from another computer, like over ssh, doesn't count.
- B. No: your agents can always use the websites you've signed in to, even right after a restart. But someone who takes this laptop could read your saved sign-ins straight off its disk and get into your accounts, without your password.`;
export const SERVER_NOTICE = 'This computer has no login screen, so your saved sign-ins are kept unlocked, in a folder only your account can open.';
const POLICY = 'saved-sign-ins.json';
export const PROFILE_PROTECTION = 'sign-in-protection.json';
export const protectionFile = (root = HOME) => path.join(root, POLICY);
export function protection(root = HOME, id = machineId()) {
  insist(fs.existsSync(protectionFile(root)),'PROTECTION_SETUP_REQUIRED','Run sign-in setup on this computer to choose how saved sign-ins are protected; no Chrome was opened');
  const value = read(protectionFile(root));
  insist(value.version === 1 && value.machine === id && ['basic','gnome-libsecret','kwallet5','kwallet6'].includes(value.store),
    'PROTECTION_CHOICE_INVALID', 'Saved sign-in protection belongs to this machine and must name a supported store; run setup on this computer');
  return value;
}

export async function machineFacts({execute = run, home = os.homedir(), readText = f => fs.readFileSync(f,'utf8').trim(), list = f => fs.readdirSync(f)} = {}) {
  const facts = {chassis:null, battery:false, disk:'unknown', loginScreen:null};
  try { facts.chassis = readText('/sys/class/dmi/id/chassis_type'); } catch {}
  try { facts.battery = list('/sys/class/power_supply').some(n => readText(`/sys/class/power_supply/${n}/type`) === 'Battery'); } catch {}
  facts.laptop = facts.battery || ['8','9','10','14','30','31','32'].includes(facts.chassis) ? true : ['3','4','5','6','7','11','13','15','16','17','23','28','29'].includes(facts.chassis) ? false : null;
  try {
    const mount = JSON.parse((await execute('findmnt',['--json','-o','SOURCE,FSTYPE,OPTIONS','-T',home])).stdout).filesystems[0];
    facts.mount = mount;
    if (mount.fstype === 'ecryptfs' || /(?:^|,)fscrypt(?:,|$)/.test(mount.options||'')) facts.disk = 'encrypted';
    else if (mount.source?.startsWith('/dev/')) {
      const devices = JSON.parse((await execute('lsblk',['--json','--inverse','-o','NAME,TYPE,FSTYPE',mount.source.replace(/\[.*\]$/,'')])).stdout).blockdevices;
      facts.devices = devices;
      const flatten = nodes => nodes.flatMap(n => [n,...flatten(n.children||[])]);
      const all = flatten(devices);
      if (all.some(n => n.type === 'crypt' || n.fstype === 'crypto_LUKS')) facts.disk = 'encrypted';
      // Block ancestry must reach a physical disk. ZFS and network homes remain unknown.
      else if (all.some(n => n.type === 'disk') && ['ext4','xfs','btrfs'].includes(mount.fstype)) {
        // fscrypt is directory-level encryption and need not appear in mount options.
        const ancestors=[];for(let p=home;;p=path.dirname(p)){ancestors.push(p);if(p==='/')break;}
        const attrs=(await execute('lsattr',['-d',...ancestors])).stdout;
        facts.directoryAttributes=attrs;
        facts.disk=attrs.split('\n').some(s=>/^[^ ]*E[^ ]*\s/.test(s))?'encrypted':'unencrypted';
      }
    }
  } catch { /* Unknown is not evidence of an unencrypted disk. */ }
  try {
    const props = Object.fromEntries((await execute('systemctl',['show','display-manager.service','-p','LoadState','-p','FragmentPath','-p','ActiveState','-p','UnitFileState'])).stdout.trim().split('\n').map(s => s.split(/=(.*)/s).slice(0,2)));
    facts.displayManager = props;
    if (props.LoadState === 'loaded' && props.FragmentPath && (props.ActiveState === 'active' || ['enabled','enabled-runtime','alias'].includes(props.UnitFileState))) facts.loginScreen = true;
    if (props.LoadState === 'loaded' && props.ActiveState === 'inactive' && ['disabled','masked'].includes(props.UnitFileState)) facts.loginScreen = false;
    if (props.LoadState === 'not-found') facts.loginScreen = false;
    if(facts.loginScreen===null&&props.LoadState==='loaded'&&props.FragmentPath){
      const target=(await execute('systemctl',['get-default'])).stdout.trim();facts.defaultTarget=target;
      if(target==='graphical.target')facts.loginScreen=true;
      if(['multi-user.target','rescue.target','emergency.target'].includes(target))facts.loginScreen=false;
    }
  } catch {}
  return facts;
}
async function askProtection(message) {
  const env = await desktopSession();
  const {promptOnScreen} = await import('../lib/approval.mjs');
  const reply = await promptOnScreen('Sign-in setup',message,{value:'',accept:'Save',env,
    execute:(bin,args,opts)=>run(bin,args,{...opts,env})});
  insist(reply.allowed,'PROTECTION_CHOICE_REQUIRED','Choose A or B to finish saved sign-in protection setup');
  return reply.value;
}
export async function setupProtection({root = HOME, system = process.platform, id = machineId(), facts = () => machineFacts({home:root}), ask = askProtection, session = desktopSession, ready = keyringReady} = {}) {
  if (system !== 'linux') return {store:'keychain',system};
  privateDir(root);
  return locked(protectionFile(root),async()=>{
    if (fs.existsSync(protectionFile(root))) return protection(root,id);
    const detected = await facts();
    insist(detected.loginScreen !== null,'PROTECTION_FACTS_UNKNOWN','Could not determine whether this computer has a login screen; check display-manager.service and run setup again');
    insist(!(detected.loginScreen && detected.disk !== 'encrypted' && detected.laptop === null),'PROTECTION_FACTS_UNKNOWN','Could not determine whether this computer is a laptop; check its battery and chassis facts before setup',detected);
    let store = 'basic';
    if (detected.loginScreen && detected.laptop && detected.disk === 'unknown')
      throw new Refusal('PROTECTION_FACTS_UNKNOWN','Could not determine whether this laptop’s login data disk is encrypted; check findmnt, lsblk and filesystem encryption before setup',detected);
    if (detected.loginScreen && detected.laptop && detected.disk === 'unencrypted') {
      const answer = String(await ask(PROTECTION_QUESTION)).trim().toUpperCase();
      insist(['A','B'].includes(answer),'PROTECTION_CHOICE_REQUIRED','Choose A or B to finish saved sign-in protection setup');
      if (answer === 'A') store = await ready(await session());
    }
    const value = {version:1,machine:id,store,facts:detected,at:new Date().toISOString()};
    atomicJSON(protectionFile(root),value);
    return {...value,...(!detected.loginScreen?{notice:SERVER_NOTICE}:{})};
  });
}

// Only the three-byte encryption tag and row counts leave SQLite, never a cookie or token value.
export function cookieProtection(profile) {
  const counts = {basic:0,keyring:0,unknown:0,total:0};
  for (const rel of ['Default/Cookies','Default/Network/Cookies']) {
    const file = path.join(profile,rel);
    if (!fs.existsSync(file)) continue;
    const {DatabaseSync} = process.getBuiltinModule('node:sqlite');
    let db;
    try {
      db = new DatabaseSync(file,{readOnly:true});
      const hasExpiry=db.prepare('PRAGMA table_info(cookies)').all().some(c=>c.name==='expires_utc');
      const active=hasExpiry?' WHERE expires_utc = 0 OR expires_utc > ?':'';
      const now=(BigInt(Date.now())+11644473600000n)*1000n;
      // Chrome drops expired rows on open; their bytes still remain in the preserved original backup.
      for (const row of db.prepare('SELECT hex(substr(encrypted_value,1,3)) AS tag, count(*) AS n FROM cookies'+active+' GROUP BY tag').all(...(hasExpiry?[now]:[]))) {
        const n = Number(row.n); counts.total += n;
        counts[row.tag === '763130' ? 'basic' : row.tag === '763131' ? 'keyring' : 'unknown'] += n;
      }
    } catch { throw new Refusal('SIGN_INS_PROTECTED','Saved sign-in protection could not be read; close Chrome and retry. Nothing was changed'); }
    finally { db?.close(); }
  }
  return counts;
}
export function profileProtection(profile) { try { return read(path.join(profile,PROFILE_PROTECTION)); } catch(e) { if(e.code==='ENOENT')return null;throw e; } }
export function markProtection(profile,store,id=machineId()) { privateDir(profile);atomicJSON(path.join(profile,PROFILE_PROTECTION),{version:1,machine:id,store}); }
export function checkProtection(profile,store,{id=machineId()}={}) {
  const saved = profileProtection(profile), counts = cookieProtection(profile);
  insist(!saved || saved.machine === id,'SIGN_INS_PROTECTED','This login came from another machine; use carry to bring its saved sign-ins here');
  const expected = store === 'basic' ? 'basic' : 'keyring';
  insist(!counts.unknown && (!saved ? store === 'basic' || counts.total === 0 : saved.store === store) && counts.total === counts[expected],
    'SIGN_INS_PROTECTED', 'This login uses different saved sign-in protection. Close its Chrome, log in on this computer\'s own login screen and unlock the desktop key store, then run carry LOGIN and setup again. The original profile is unchanged');
  return counts;
}
