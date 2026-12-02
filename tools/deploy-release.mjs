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

export function remotePlugins({host,release,run}) {
  const ssh = (command,options={}) => run('ssh',['-o','BatchMode=yes',host,command],options);
  const invoke = request => {
    const r = ssh('python3 -c '+quote(helper),{input:JSON.stringify(request)});
    let info;try{info=JSON.parse(r.out.trim());}catch{throw new Error(r.out.trim() || 'No plugin deployment receipt');}
    if(!r.ok || !info.ok)throw new Error(`${host}: ${info.before || 'unknown'} -> ${info.after || 'unknown'}; ${info.error || r.out}`);
    return info;
  };
  const before = invoke({action:'inspect'});
  const stage = checked(ssh('mktemp -d /tmp/devdroid-deploy.XXXXXXXX'));
  // SCP's destination is also interpreted by the remote shell.
  if(!/^\/tmp\/devdroid-deploy\.[A-Za-z0-9]+$/.test(stage))throw new Error('Invalid remote deployment staging path');
  try {
    checked(run('scp',['-q',release.bundle,`${host}:${stage}/deploy.bundle`]));
    const after = invoke({action:'update',commit:release.commit,bundle:stage+'/deploy.bundle'});
    return {ok:true,out:'',detail:`${host}: ${before.before} -> ${after.after}; ${after.plugins.length} plugins updated`};
  } finally { checked(ssh('rm -rf -- '+quote(stage))); }
}
