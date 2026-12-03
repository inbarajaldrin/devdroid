import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {fileURLToPath} from 'node:url';

const quote = value => "'" + value.replaceAll("'", "'\\''") + "'";
const helper = fs.readFileSync(fileURLToPath(new URL('./remote-plugins.py', import.meta.url)), 'utf8');
const checked = result => { if (!result.ok) throw new Error(result.out.trim()); return result.out.trim(); };

export function releaseSnapshot(root, run) {
  const git = args => checked(run('git', args, {cwd:root}));
  const clean = () => { if (git(['status','--porcelain=v1','--untracked-files=all'])) throw new Error('Deployment requires a clean local tree at HEAD; commit or remove local changes first'); };
  clean();
  const commit = git(['rev-parse','HEAD']);
  const directory = fs.mkdtempSync(path.join(os.tmpdir(),'devdroid-release-'));
  try {
    const source = path.join(directory,'source'), bundle = path.join(directory,'deploy.bundle'), archive = path.join(directory,'source.tar');
    fs.mkdirSync(source);
    git(['bundle','create',bundle,'HEAD']);
    git(['archive','--format=tar','--output='+archive,commit]);
    checked(run('tar',['-xf',archive,'-C',source]));
    clean();
    if(git(['rev-parse','HEAD'])!==commit)throw new Error('Local HEAD changed during deployment preparation');
    return {commit,source,bundle,directory};
  } catch(error) { fs.rmSync(directory,{recursive:true,force:true}); throw error; }
}

function invokeRemote(host,run,request) {
    const r = run('ssh',['-o','BatchMode=yes',host,'python3 -c '+quote(helper)],{input:JSON.stringify(request)});
    let info;try{info=JSON.parse(r.out.trim());}catch{throw new Error(r.out.trim() || 'No plugin deployment receipt');}
    if(!r.ok || !info.ok)throw Object.assign(new Error(`${host}: ${info.before || 'unknown'} -> ${info.after || 'unknown'}; ${info.error || r.out}; completed plugins: ${info.completed?.join(', ') || 'none'}; working tree: ${info.status === '' ? 'clean' : info.status ?? 'unknown'}${info.stateError?'; state inspection failed: '+info.stateError:''}`),{receipt:info});
    return info;
}

export function verifyRemoteAsk({host,release,run}) {
  return invokeRemote(host,run,{action:'verify',commit:release.commit});
}

export function localPlugins({release,source,run}) {
  const r=run('python3',['-c',helper],{input:JSON.stringify({action:'local-update',commit:release.commit,bundle:release.bundle,source})});
  let info;try{info=JSON.parse(r.out.trim());}catch{throw new Error(r.out.trim()||'No local plugin deployment receipt');}
  if(!r.ok||!info.ok)throw new Error(info.error||r.out);
  return {ok:true,out:'',detail:`${info.after}; ${info.completed.length} plugins reinstalled and verified by content`};
}

export function remotePlugins({host,release,run}) {
  const ssh = (command,options={}) => run('ssh',['-o','BatchMode=yes',host,command],options);
  const invoke = request => invokeRemote(host,run,request);
  const before = invoke({action:'inspect'});
  const stage = checked(ssh('mktemp -d /tmp/devdroid-deploy.XXXXXXXX'));
  // SCP's destination is also interpreted by the remote shell.
  if(!/^\/tmp\/devdroid-deploy\.[A-Za-z0-9]+$/.test(stage))throw new Error('Invalid remote deployment staging path');
  let result, failure;
  try {
    checked(run('scp',['-q',release.bundle,`${host}:${stage}/deploy.bundle`]));
    const after = invoke({action:'update',commit:release.commit,bundle:stage+'/deploy.bundle'});
    result={ok:true,out:'',detail:`${host}: ${before.before} -> ${after.after}; ${after.plugins.length} plugins updated; verified ask: ${after.ask.map(a=>a.script).join(', ') || 'no engine or provider installed'}`};
  } catch(error) { failure=error; }
  try { checked(ssh('rm -rf -- '+quote(stage))); }
  catch(error) {
    if(failure)failure.message+='; cleanup failed: '+error.message;
    else failure=new Error(result.detail+'; cleanup failed: '+error.message);
  }
  if(failure)throw failure;
  return result;
}
