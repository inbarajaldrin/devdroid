import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { HOME, read, writeNew, machineId, insist } from './core.mjs';
import { validate, genericIdentity } from './accounts.mjs';

export function convert(registry,base,{id=machineId(),cli=path.join(HOME,'runtime/scripts/sign-in.mjs'),aliases={},exclusive=false,sites={}}={}) {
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
    data.accounts[name]={label:name,machine:{id,exclusive,cli,ssh:null},bridge:{name,profileDir:path.resolve(base,b.profileDir),port:b.remoteDebuggingPort,offscreen:!!b.offscreen,driveBlocked:!!b.driveBlocked,contextIds:aliases[name]?[aliases[name]]:[],migrated:true},primary,sites:accountSites,permissions:[]};
  }
  return validate(data);
}
export function migrate(output,registryFile,{sitesFile,exclusive=false}={}) {
  insist(!fs.existsSync(output),'ACCOUNTS_EXISTS','Migration never overwrites an accounts file');
  const config=path.join(os.homedir(),'.opencli/browser-profiles.json');
  const aliases=fs.existsSync(config)?read(config).aliases||{}:{};
  const sites=sitesFile?read(path.resolve(sitesFile)):{};
  const data=convert(read(path.resolve(registryFile)),path.dirname(path.resolve(registryFile)),{aliases,sites,exclusive});
  writeNew(output,data);return {file:output,accounts:Object.keys(data.accounts),profilesMoved:false,liveConfigurationChanged:false};
}
