#!/usr/bin/env node
import fs from 'node:fs';
import path from 'node:path';import os from 'node:os';
import {spawnSync} from 'node:child_process';
import {ROOT} from '../lib/core.mjs';
// --baseline DIR runs the guards against an earlier copy of the plugin, to show they catch what they should.
const baseline=process.argv[2]==='--baseline',source=baseline?path.resolve(process.argv[3]||''):ROOT;
if(baseline&&!process.argv[3]){console.error('usage: mutation-check.mjs [--baseline DIR]');process.exit(2);}
const scratch=fs.mkdtempSync(path.join(os.tmpdir(),baseline?'sign-in-baseline-mutations-':'sign-in-mutations-'));fs.mkdirSync(scratch,{recursive:true});
fs.cpSync(path.resolve(ROOT,'../../test-support'),path.join(scratch,'test-support'),{recursive:true});
const guards=[
 ['endpoint','google/workspace.mjs',line=>line.includes("insist(url.origin==='https://accounts.google.com'"),'','endpoint, client, redirect'],
 ['scope','google/workspace.mjs',line=>line.includes('insist(JSON.stringify(actual)===JSON.stringify([...scopes].sort())'),'','endpoint, client, redirect'],
 ['admin-output','google/workspace.mjs',line=>line.includes('if(/admin_policy_enforced|org_internal/.test(buffer))'),'','admin output'],
 ['browser-identity','google/workspace.mjs',line=>line.includes('const proof=await d.check(file,name,a,gsite[0]),bin='),line=>line.replace('await d.check(file,name,a,gsite[0])',"{contextId:'mutant'}"),'signed-out browser identity'],
 ['environment','google/workspace.mjs',line=>line.includes('return {PATH:process.env.PATH'),line=>line.replace('return {PATH:','return {...process.env,PATH:'),'environment whitelist'],
 ['approval','google/workspace.mjs',line=>line.includes('insist(answer?.allowed===true'),'','no commit without'],
 ['concurrent-edit','google/workspace.mjs',line=>line.includes('insist(JSON.stringify(fresh.google)===baseline'),line=>line.replace("insist(JSON.stringify(fresh.google)===baseline,'GOOGLE_ACCOUNT_CHANGED','Google account changed during consent; check before recording');",''),'concurrent Google edits'],
];
let failed=false;
try{
for(const [name,relative,match,replace,pattern]of guards){
 const dir=fs.mkdtempSync(path.join(scratch,name+'-')),copy=path.join(dir,'sign-in');fs.cpSync(source,copy,{recursive:true,filter:p=>!p.includes('node_modules')});
 const moved=path.join(copy,relative),target=baseline&&!fs.existsSync(moved)?path.join(copy,'lib','google.mjs'):moved,lines=fs.readFileSync(target,'utf8').split('\n');let changed=0;
 const next=lines.map(line=>{if(!match(line))return line;changed++;return typeof replace==='function'?replace(line):replace;}).join('\n');
 if(changed!==1)throw Error(`Expected one guard for ${name}, found ${changed}`);
 const home=path.join(dir,'home'),tmp=path.join(dir,'tmp');for(const p of [home,tmp])fs.mkdirSync(p,{mode:0o700});
 const tests=baseline?fs.readdirSync(path.join(copy,'tests')).filter(name=>name.startsWith('google')&&name.endsWith('.test.mjs')).map(name=>path.join(copy,'tests',name)):['--test-name-pattern',pattern,path.join(copy,'tests/google-guards.test.mjs'),path.join(copy,'tests/google-popups.test.mjs'),path.join(copy,'tests/google-personal.test.mjs')];
 const run=()=>spawnSync(process.execPath,['--test',...tests],{encoding:'utf8',env:{PATH:process.env.PATH,LANG:'en_US.UTF-8',HOME:home,TMPDIR:tmp,SIGN_IN_HOME:path.join(home,'browser')}});
 const control=run();if(control.status!==0){console.log(`${name}: INCONCLUSIVE (unmodified control failed)`);console.log(control.stdout,control.stderr);failed=true;continue;}
 fs.writeFileSync(target,next);const result=run();
 const killed=result.status!==0&&result.stdout.includes('AssertionError');
 console.log(`${name}: ${killed?'KILLED':result.status===0?'SURVIVED':'INCONCLUSIVE'} (unmodified control passed; guard matches ${changed})`);
 if(baseline){if(result.status!==0){console.log(result.stdout,result.stderr);failed=true;}}
 else if(!killed){console.log(result.stdout,result.stderr);failed=true;}
}
}finally{fs.rmSync(scratch,{recursive:true,force:true});}
process.exitCode=failed?1:0;
