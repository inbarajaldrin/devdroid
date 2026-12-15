import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {execFileSync} from 'node:child_process';

export const ROOT = fileURLToPath(new URL('../',import.meta.url));
export const semver = /^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-((?:0|[1-9]\d*|\d*[a-zA-Z-][0-9a-zA-Z-]*)(?:\.(?:0|[1-9]\d*|\d*[a-zA-Z-][0-9a-zA-Z-]*))*))?(?:\+([0-9a-zA-Z-]+(?:\.[0-9a-zA-Z-]+)*))?$/;
export function version(value) {
  if(typeof value!=='string'||!semver.test(value))throw Error('Invalid semver: '+value);
  return value;
}
export function compare(a,b) {
  // A plugin without a version comes from the unnumbered release; it sorts below every numbered version so the notes cover them all.
  if(a==='unnumbered'||b==='unnumbered')return a===b?0:a==='unnumbered'?-1:1;
  const x=version(a).match(semver),y=version(b).match(semver);
  for(let i=1;i<=3;i++){const d=BigInt(x[i])-BigInt(y[i]);if(d)return d>0n?1:-1;}
  if(!x[4]||!y[4])return x[4]===y[4]?0:x[4]?-1:1;
  const left=x[4].split('.'),right=y[4].split('.');
  for(let i=0;i<Math.max(left.length,right.length);i++){
    if(left[i]===right[i])continue;
    if(left[i]===undefined)return -1;if(right[i]===undefined)return 1;
    const numeric=s=>/^\d+$/.test(s);
    if(numeric(left[i])&&numeric(right[i]))return BigInt(left[i])>BigInt(right[i])?1:-1;
    if(numeric(left[i])!==numeric(right[i]))return numeric(left[i])?-1:1;
    return left[i]>right[i]?1:-1;
  }
  return 0;
}
export function read(file,fallback) {
  try{return JSON.parse(fs.readFileSync(file,'utf8'));}catch(e){if(e.code==='ENOENT'&&arguments.length>1)return fallback;throw e;}
}
export function write(file,data) {
  fs.mkdirSync(path.dirname(file),{recursive:true,mode:0o700});
  const temporary=file+'.'+process.pid+'.tmp';
  try{fs.writeFileSync(temporary,JSON.stringify(data,null,2)+'\n',{mode:0o600,flag:'wx'});fs.renameSync(temporary,file);}finally{fs.rmSync(temporary,{force:true});}
}
export function locations(env=process.env) {
  const home=env.HOME||os.homedir();
  return {home,cache:path.join(env.XDG_CACHE_HOME||path.join(home,'.cache'),'devdroid'),settings:path.join(env.XDG_CONFIG_HOME||path.join(home,'.config'),'devdroid/settings.json'),claude:env.CLAUDE_CONFIG_DIR||path.join(home,'.claude'),codex:env.CODEX_HOME||path.join(home,'.codex'),text:env.TEXT_HOME||path.join(home,'.devdroid/text'),browser:env.SIGN_IN_HOME||path.join(home,'.devdroid/browser'),career:env.CAREER_HOME||path.join(home,'.devdroid/career')};
}
export function settings(env=process.env) {
  const saved=read(locations(env).settings,{});
  const result={checkUpdates:true,channel:'stable',...saved};
  if(env.DEVDROID_UPDATE_CHANNEL)result.channel=env.DEVDROID_UPDATE_CHANNEL;
  if(env.DEVDROID_UPDATE_REF)result.ref=env.DEVDROID_UPDATE_REF;
  if(env.DEVDROID_UPDATE_SOURCE)result.source=env.DEVDROID_UPDATE_SOURCE;
  if(!['stable','prerelease'].includes(result.channel))throw Error('DEVDROID_UPDATE_CHANNEL must be stable or prerelease');
  if(result.ref&&(typeof result.ref!=='string'||/[\r\n\0]/.test(result.ref)||result.ref.startsWith('-')))throw Error('Invalid devdroid update ref');
  if(result.source&&!/^[\w.-]+\/[\w.-]+$/.test(result.source))throw Error('DEVDROID_UPDATE_SOURCE must be a GitHub owner/repo');
  return result;
}
export const installedVersion=()=>version(read(path.join(ROOT,'.claude-plugin/plugin.json')).version);
export function githubRepo(source) {
  const value=source?.repo||source?.url||source?.source;
  if(typeof value!=='string')throw Error('devdroid marketplace has no GitHub source');
  const match=value.match(/^(?:(?:https:\/\/github\.com\/|git@github\.com:))?([\w.-]+\/[\w.-]+?)(?:\.git)?(?:[#@].*)?$/);
  if(!match||match[1].split('/').some(s=>s==='.'||s==='..'))throw Error('devdroid marketplace must have a GitHub source');
  return match[1];
}
// Reads one table of a TOML file: its string, boolean and integer keys. Enough for Codex's
// [marketplaces.devdroid] and [plugins."NAME@devdroid"] tables in config.toml.
export function tomlTable(text,table) {
  const result={};let inside=false;
  for(const raw of text.split(/\r?\n/)){
    const line=raw.trim();
    if(!line||line.startsWith('#'))continue;
    const header=line.match(/^\[([^\]]+)\]\s*(?:#.*)?$/);
    if(header){inside=header[1].split('.').map(s=>s.trim().replace(/^"(.*)"$/,'$1').replace(/^'(.*)'$/,'$1')).join('.')===table;continue;}
    if(!inside)continue;
    const pair=line.match(/^("[^"]+"|'[^']+'|[\w-]+)\s*=\s*(.+?)\s*$/);
    if(!pair)continue;
    const key=pair[1].replace(/^["']|["']$/g,''),value=pair[2];
    let parsed;
    if(/^"(?:[^"\\]|\\.)*"\s*(?:#.*)?$/.test(value))parsed=JSON.parse(value.match(/^"(?:[^"\\]|\\.)*"/)[0]);
    else if(/^'[^']*'\s*(?:#.*)?$/.test(value))parsed=value.match(/^'([^']*)'/)[1];
    else if(/^(true|false)\s*(?:#.*)?$/.test(value))parsed=value.startsWith('true');
    else if(/^[+-]?\d+\s*(?:#.*)?$/.test(value))parsed=Number(value.match(/^[+-]?\d+/)[0]);
    else continue;
    result[key]=parsed;
  }
  return result;
}
export function marketplaceSource(env=process.env) {
  const dirs=locations(env),known=read(path.join(dirs.claude,'plugins/known_marketplaces.json'),{}).devdroid;
  if(known?.source)return {repo:githubRepo(known.source),ref:known.source.ref};
  // This reads only the marketplace's own source; it never runs a plugin CLI.
  const file=path.join(dirs.codex,'config.toml');
  if(fs.existsSync(file)){
    const source=tomlTable(fs.readFileSync(file,'utf8'),'marketplaces.devdroid');
    return {repo:githubRepo(source),ref:source.ref};
  }
  throw Error('No registered devdroid marketplace source. Add its GitHub marketplace first.');
}
export function redact(text,env=process.env) {
  for(const token of [env.GH_TOKEN,env.GITHUB_TOKEN])if(token)text=String(text).replaceAll(token,'[redacted]');
  return text;
}
export async function github(repo,endpoint,fetcher=fetch,env=process.env) {
  const token=env.GH_TOKEN||env.GITHUB_TOKEN;
  const response=await fetcher(`https://api.github.com/repos/${repo}/${endpoint}`,{headers:{Accept:'application/vnd.github+json',...(token?{Authorization:`Bearer ${token}`}:{})},signal:AbortSignal.timeout(5000),redirect:'error'});
  if(!response.ok){
    if([401,403,404].includes(response.status)){
      try{
        // Let gh use its saved login. Secrets are never passed as command arguments.
        const ghEnv={...env,GH_PROMPT_DISABLED:'1'};delete ghEnv.GH_TOKEN;delete ghEnv.GITHUB_TOKEN;
        return JSON.parse(execFileSync('gh',['api','--hostname','github.com',`repos/${repo}/${endpoint}`],{env:ghEnv,encoding:'utf8',timeout:7000,stdio:['ignore','pipe','pipe'],maxBuffer:4*1024*1024}));
      }catch{throw Error(`Cannot read GitHub repository ${repo}. For a private repository, run gh auth login or set GH_TOKEN (or GITHUB_TOKEN) with repository read access; check that the repository and release exist.`);}
    }
    throw Error('GitHub request failed ('+response.status+')');
  }
  return response.json();
}
export async function contents(repo,file,ref,fetcher,env) {
  const data=await github(repo,`contents/${file}?ref=${encodeURIComponent(ref)}`,fetcher,env);
  if(data.encoding&&data.encoding!=='base64'||typeof data.content!=='string')throw Error('GitHub returned no file: '+file);
  return Buffer.from(data.content,'base64').toString('utf8');
}
export function notesBetween(changelog,installed,latest) {
  const sections=changelog.split(/(?=^## \[?v?\d+\.\d+\.\d+)/m).filter(section=>/^## \[?v?\d/.test(section));
  return sections.filter(section=>{const v=section.match(/^## \[?v?([^\]\s]+)/)?.[1];return v&&compare(v,installed)>0&&compare(v,latest)<=0;}).join('\n').trim();
}
export async function latestRelease({repo,settings:config,fetcher=fetch,env=process.env}) {
  if(config.ref){
    const manifest=JSON.parse(await contents(repo,'plugins/devdroid/.claude-plugin/plugin.json',config.ref,fetcher,env));
    const latest=version(manifest.version);
    if(config.channel==='stable'&&latest.match(semver)[4])return null;
    return {latest,ref:config.ref,notes:await contents(repo,'CHANGELOG.md',config.ref,fetcher,env),changelog:true};
  }
  const releases=config.channel==='prerelease'?await github(repo,'releases?per_page=100',fetcher,env):[await github(repo,'releases/latest',fetcher,env)];
  const eligible=releases.filter(r=>!r.draft&&(config.channel==='prerelease'||!r.prerelease)&&semver.test(r.tag_name?.replace(/^v/,''))&&(config.channel==='prerelease'||!r.tag_name.replace(/^v/,'').match(semver)[4])).sort((a,b)=>compare(b.tag_name.replace(/^v/,''),a.tag_name.replace(/^v/,'')));
  const release=eligible[0];return release?{latest:release.tag_name.replace(/^v/,''),ref:release.tag_name,notes:release.body||'',url:release.html_url}:null;
}
