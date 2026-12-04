import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { HOME, read, writeNew, machineId, insist, locked, atomicJSON } from './core.mjs';
import { load } from './accounts.mjs';
import { validate, genericIdentity } from './accounts.mjs';

export function convert(registry,base,{id=machineId(),cli=path.join(HOME,'runtime/scripts/sign-in.mjs'),aliases={},sites={}}={}) {
  const data={version:1,accounts:{}};
  for(const [name,b]of Object.entries(registry.bridges||{})) {
    if(name.startsWith('_'))continue;
    const details=sites[name]||{},accountSites={};
    for(const [key,s]of Object.entries({...b.sites,...details.sites})){
      const previous=b.sites?.[key],signInUrl=s.signInUrl||previous?.signInUrl,identity=Object.hasOwn(s,'identity')?s.identity:previous?.identity;
      accountSites[key]={signInUrl,identity:identity===null?null:genericIdentity({url:s.identityUrl||identity?.url||signInUrl})};
    }
    let primary=details.primary||b.primary||Object.keys(accountSites)[0];
    if(!Object.keys(accountSites).length){primary='unconfigured';accountSites.unconfigured={signInUrl:'https://example.invalid/',identity:genericIdentity({url:'https://example.invalid/'})};}
    data.accounts[name]={label:name,machine:{id,cli,ssh:null},bridge:{name,profileDir:path.resolve(base,b.profileDir),port:b.remoteDebuggingPort,driveBlocked:!!b.driveBlocked,contextIds:aliases[name]?[aliases[name]]:[],migrated:true},primary,sites:accountSites,permissions:[]};
  }
  return validate(data);
}
export async function migrate(output,registryFile,{sitesFile,login}={}) {
  insist(login||!fs.existsSync(output),'ACCOUNTS_EXISTS','Use --login NAME to import one login into an existing accounts file');
  const config=path.join(os.homedir(),'.opencli/browser-profiles.json');
  const aliases=fs.existsSync(config)?read(config).aliases||{}:{};
  const sites=sitesFile?read(path.resolve(sitesFile)):{};
  const registry=read(path.resolve(registryFile));
  if(login){insist(Object.hasOwn(registry.bridges||{},login),'ACCOUNT_UNKNOWN','No such bridge in the registry');registry.bridges={[login]:registry.bridges[login]};}
  const data=convert(registry,path.dirname(path.resolve(registryFile)),{aliases,sites});
  return locked(output,()=>{
    const merged=fs.existsSync(output)?load(output):{version:1,accounts:{}};
    for(const [name,a]of Object.entries(data.accounts)){
      insist(!Object.hasOwn(merged.accounts,name),'ACCOUNT_EXISTS','Imported login already exists; nothing was changed');
      merged.accounts[name]=a;
    }
    validate(merged);
    if(fs.existsSync(output))atomicJSON(output,merged);else writeNew(output,merged);
    return {file:output,accounts:Object.keys(data.accounts),profilesMoved:false,liveConfigurationChanged:false};
  });
}
