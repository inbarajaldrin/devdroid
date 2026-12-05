#!/usr/bin/env node
import extension from '../extensions.mjs';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {spawnSync} from 'node:child_process';
import {ROOT} from '../lib/core.mjs';
await extension.mutationCheck();
if(process.exitCode)process.exit(process.exitCode);
const scratch=fs.mkdtempSync(path.join(os.tmpdir(),'sign-in-skill-mutations-'));
fs.cpSync(path.resolve(ROOT,'../../test-support'),path.join(scratch,'test-support'),{recursive:true});
const guards=[
  ['site-task-threshold','if(state.sessions.length<3)return result;','if(false)return result;','three separate successful drive'],
  ['site-saved-refusal',"['yes','no'].includes(load(file).rulings[skillRuling(key)]?.value)",'false','a no is saved'],
  ['site-human-approval',/const answer=await approve\('Sign-in: your own site skill',[^\n]+;/,"const answer='allow';",'a no is saved|unanswered and unavailable|a ruling changed'],
];
try{
  for(const [name,match,replacement,pattern]of guards){
    const dir=path.join(scratch,name),copy=path.join(dir,'sign-in');
    fs.cpSync(ROOT,copy,{recursive:true,filter:p=>!p.includes('node_modules')});
    const target=path.join(copy,'lib/site-skills.mjs'),source=fs.readFileSync(target,'utf8'),next=source.replace(match,replacement);
    if(source===next)throw Error('Mutation guard not found: '+name);
    const run=()=>spawnSync(process.execPath,['--test','--test-name-pattern',pattern,path.join(copy,'tests/site-skills.test.mjs')],{encoding:'utf8',env:{PATH:process.env.PATH,LANG:'en_US.UTF-8',SIGN_IN_TEST_DIR:dir}});
    const control=run();
    if(control.status!==0){console.log(`${name}: INCONCLUSIVE (unmodified control failed)\n${control.stdout}\n${control.stderr}`);process.exitCode=1;continue;}
    fs.writeFileSync(target,next);const mutant=run(),killed=mutant.status!==0&&mutant.stdout.includes('AssertionError');
    console.log(`${name}: ${killed?'KILLED':mutant.status===0?'SURVIVED':'INCONCLUSIVE'} (unmodified control passed)`);
    if(!killed){console.log(mutant.stdout,mutant.stderr);process.exitCode=1;}
  }
}finally{fs.rmSync(scratch,{recursive:true,force:true});}
