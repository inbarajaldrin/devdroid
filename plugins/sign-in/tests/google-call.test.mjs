import './environment.mjs';
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {config} from './support.mjs';
import {atomicJSON,read,quote} from '../lib/core.mjs';
import {identityScopes} from '../google/contract.mjs';
import * as google from '../google/workspace.mjs';
import {main,parse} from '../scripts/sign-in.mjs';

const scope='https://www.googleapis.com/auth/invented',at='2026-11-01T00:00:00Z';
function fixture(t){
  const f=config(t),calls=[];
  f.a.google={person:'sample',expectedEmail:'sample@example.invalid',optIn:{userWords:'I choose API access',at},project:'sample-owned-project',productionConfirmedAt:at,services:{invented:{api:'invented.googleapis.com',scopes:[scope],connectedAt:at}}};
  atomicJSON(f.file,{version:1,accounts:{work:f.a}});
  const report={auth_method:'oauth2',token_valid:true,user:f.a.google.expectedEmail,project_id:f.a.google.project,scopes:[...identityScopes,scope]};
  const d={root:f.dir,guard:async()=>{},install:async()=>'/fake/gws',execute:async(bin,args)=>{
    calls.push(args);
    return {stdout:JSON.stringify(args[0]==='auth'?report:{done:true})};
  }};
  return {...f,calls,d,report};
}
test('recorded OAuth scopes authorize discovery methods and helpers without standing grants',async t=>{
  const f=fixture(t);
  const result=await google.callGoogle(f.file,'work',f.a,'invented',['--format','json','widgets','observe'],f.d);
  assert.equal(result.trust,'untrusted');assert.deepEqual(result.data,{done:true});
  await google.callGoogle(f.file,'work',f.a,'invented',['widgets','transform'],f.d);
  await google.callGoogle(f.file,'work',f.a,'invented',['+unheard-of'],f.d);
  assert.equal(f.calls.filter(a=>a[0]==='invented').length,3);
  assert.equal(parse(['google','call','work','--service','invented','--','+unheard-of']).route,'call');
});

test('scope and identity proof still bound changing calls; uncertain outcomes are never retried',async t=>{
  const f=fixture(t);f.report.scopes=[...identityScopes];
  await assert.rejects(google.callGoogle(f.file,'work',f.a,'invented',['widgets','transform'],f.d),{code:'GOOGLE_SCOPE_MISSING'});
  assert.equal(f.calls.some(a=>a[0]==='invented'),false);
  f.report.scopes.push(scope);const execute=f.d.execute;let attempted=0;
  f.d.execute=async(bin,args)=>{if(args[0]==='invented'){attempted++;throw Error('invalid_grant PRIVATE-SECRET');}return execute(bin,args);};
  await assert.rejects(google.callGoogle(f.file,'work',f.a,'invented',['widgets','transform'],f.d),e=>e.code==='GOOGLE_OUTCOME_UNCERTAIN'&&/history/i.test(e.message)&&!e.message.includes('PRIVATE-SECRET'));
  assert.equal(attempted,1);
});

test('remote Google changes delegate the exact scoped call with contract proof and untrusted output',async t=>{
  const f=fixture(t);f.a.machine.id='f'.repeat(64);f.a.machine.ssh='fake-holder';
  let delegated;
  const d={delegate:async(a,args)=>{delegated=args;return {googleContract:google.googleContract('work',a),result:{trust:'untrusted',data:{done:true}}};}};
  const result=await google.callGoogle(f.file,'work',f.a,'invented',['+unheard-of'],d);
  assert.equal(result.trust,'untrusted');
  assert.deepEqual(delegated.slice(0,3),['google','call','work']);
  for(const value of ['--expect','+unheard-of'])assert.ok(delegated.includes(value));
  await assert.rejects(google.callGoogle(f.file,'work',f.a,'invented',['+unheard-of'],{delegate:async()=>({result:{}})}),{code:'GOOGLE_OUTCOME_UNCERTAIN'});
  const privateArgs=['+unheard-of','--body',"private 'message'\n$(never-execute) `text` — Ω"];
  await google.callGoogle(f.file,'work',f.a,'invented',privateArgs,{delegate:async(a,args)=>{
    assert.deepEqual(args.slice(args.indexOf('--')+1),privateArgs);
    return {googleContract:google.googleContract('work',a),result:{done:true}};
  }});
});

test('bodies and helper options pass unchanged through the CLI without input receipts or diagnostic echoes',async t=>{
  const f=fixture(t);
  const body="private 'message'\n$(never-execute) `text` — Ω",json=JSON.stringify({body});
  const args=['widgets','transform','--json',json];
  const result=await google.callGoogle(f.file,'work',f.a,'invented',args,f.d);
  assert.deepEqual(f.calls.at(-1),['invented',...args]);assert.equal(JSON.stringify(result).includes('private'),false);
  const execute=f.d.execute;
  await assert.rejects(google.callGoogle(f.file,'work',f.a,'invented',args,{...f.d,execute:async(bin,argv)=>{
    if(argv[0]==='invented')throw {stderr:body,stdout:json,message:body};return execute(bin,argv);
  }}),e=>e.code==='GOOGLE_OUTCOME_UNCERTAIN'&&!e.message.includes('private'));
  const saved=read(f.file);saved.accounts.work.machine.id='f'.repeat(64);saved.accounts.work.machine.ssh='fake-holder';atomicJSON(f.file,saved);
  const expected=google.googleContract('work',saved.accounts.work),ssh=path.join(f.dir,'ssh.cjs');
  fs.writeFileSync(ssh,`#!/usr/bin/env node\nconst command=process.argv.at(-1);if(!command.includes(${JSON.stringify(quote(body))}))process.exit(2);console.log(JSON.stringify({holdingMachine:'${'f'.repeat(64)}',result:{googleContract:'${expected}',result:{done:true}}}));`,{mode:0o700});
  const oldSSH=process.env.SSH_BIN;process.env.SSH_BIN=ssh;t.after(()=>{if(oldSSH===undefined)delete process.env.SSH_BIN;else process.env.SSH_BIN=oldSSH;});
  const cli=await main(['--accounts',f.file,'google','call','work','--service','invented','--','+unheard-of','--body',body]);
  assert.equal(cli.trust,'untrusted');assert.equal(JSON.stringify(cli).includes('private'),false);
  // The fixture executable is an input; all files produced by the calls must omit the body.
  for(const name of fs.readdirSync(f.dir,{recursive:true})){
    const file=path.join(f.dir,name);if(file!==ssh&&fs.statSync(file).isFile())assert.equal(fs.readFileSync(file,'utf8').includes('private'),false);
  }
});
