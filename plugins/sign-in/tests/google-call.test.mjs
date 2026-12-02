import './environment.mjs';
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {config} from './support.mjs';
import {atomicJSON,read,run} from '../lib/core.mjs';
import {grant} from '../lib/accounts.mjs';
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
    return {stdout:JSON.stringify(args[0]==='auth'?report:args[0]==='schema'?{httpMethod:args[1].endsWith('.observe')?'GET':'POST',scopes:[scope]}:{done:true})};
  }};
  return {...f,calls,d,report};
}
async function allow(f){
  await grant(f.file,'work',{via:'google',site:'invented',action:'edit',resource:'mine',ask:async()=> 'I allow edits to mine',prove:async()=>f.report});
  f.a=read(f.file).accounts.work;
}
const options={action:'edit',resource:'mine'};

test('generic Google calls use discovery GET and the existing scoped human grant for changes and helpers',async t=>{
  const f=fixture(t);
  const result=await google.callGoogle(f.file,'work',f.a,'invented',['widgets','observe'],{},f.d);
  assert.equal(result.trust,'untrusted');assert.deepEqual(result.data,{done:true});
  await assert.rejects(google.callGoogle(f.file,'work',f.a,'invented',['widgets','transform'],options,f.d),{code:'GRANT_REQUIRED'});
  await assert.rejects(google.callGoogle(f.file,'work',f.a,'invented',['+unheard-of'],options,f.d),{code:'GRANT_REQUIRED'});
  assert.equal(f.calls.filter(a=>a[0]==='invented').length,1);
  await allow(f);
  await google.callGoogle(f.file,'work',f.a,'invented',['widgets','transform'],options,f.d);
  await google.callGoogle(f.file,'work',f.a,'invented',['+unheard-of'],options,f.d);
  await assert.rejects(google.callGoogle(f.file,'work',f.a,'invented',['widgets','transform'],{...options,resource:'theirs'},f.d),{code:'GRANT_REQUIRED'});
  await assert.rejects(google.callGoogle(f.file,'work',f.a,'invented',['widgets','transform'],{action:'read'},f.d),{code:'GRANT_REQUIRED'});
  assert.equal(f.calls.filter(a=>a[0]==='invented').length,3);
  assert.equal(parse(['google','call','work','--service','invented','--action','edit','--resource','mine','--','+unheard-of']).route,'call');
});

test('scope and identity proof still bound changing calls; uncertain outcomes are never retried',async t=>{
  const f=fixture(t);await allow(f);f.report.scopes=[...identityScopes];
  await assert.rejects(google.callGoogle(f.file,'work',f.a,'invented',['widgets','transform'],options,f.d),{code:'GOOGLE_SCOPE_MISSING'});
  assert.equal(f.calls.some(a=>a[0]==='invented'),false);
  f.report.scopes.push(scope);const execute=f.d.execute;let attempted=0;
  f.d.execute=async(bin,args)=>{if(args[0]==='invented'){attempted++;throw Error('invalid_grant PRIVATE-SECRET');}return execute(bin,args);};
  await assert.rejects(google.callGoogle(f.file,'work',f.a,'invented',['widgets','transform'],options,f.d),e=>e.code==='GOOGLE_OUTCOME_UNCERTAIN'&&/check/i.test(e.message)&&!e.message.includes('PRIVATE-SECRET'));
  assert.equal(attempted,1);
});

test('remote Google changes delegate the exact scoped call with contract proof and untrusted output',async t=>{
  const f=fixture(t);f.a.machine.id='f'.repeat(64);f.a.machine.ssh='fake-holder';
  let delegated;
  const d={delegate:async(a,args)=>{delegated=args;return {googleContract:google.googleContract('work',a),result:{trust:'untrusted',data:{done:true}}};}};
  const result=await google.callGoogle(f.file,'work',f.a,'invented',['+unheard-of'],options,d);
  assert.equal(result.trust,'untrusted');
  assert.deepEqual(delegated.slice(0,3),['google','call','work']);
  for(const value of ['--expect','--action','edit','--resource','mine','+unheard-of'])assert.ok(delegated.includes(value));
  await assert.rejects(google.callGoogle(f.file,'work',f.a,'invented',['+unheard-of'],options,{delegate:async()=>({result:{}})}),{code:'GOOGLE_OUTCOME_UNCERTAIN'});
  const privateArgs=['+unheard-of','--body','private message'];
  await google.callGoogle(f.file,'work',f.a,'invented',privateArgs,{...options,privateInput:true},{delegate:async(a,args,transport)=>{
    assert.ok(args.includes('--input-file'));assert.equal(args.at(-1),'-');assert.equal(args.includes('private message'),false);
    assert.deepEqual(JSON.parse(transport.input),privateArgs);
    return {googleContract:google.googleContract('work',a),result:{done:true}};
  }});
  const echo=path.join(f.dir,'stdin.cjs');fs.writeFileSync(echo,"let b='';process.stdin.on('data',s=>b+=s);process.stdin.on('end',()=>process.stdout.write(b));");
  assert.equal((await run(process.execPath,[echo],{input:'private message'})).stdout,'private message');
});

test('private call input is bounded UTF-8 and never accepted through unsafe files or command-line body flags',async t=>{
  const f=fixture(t),file=path.join(f.dir,'call.json');
  fs.writeFileSync(file,JSON.stringify(['+unheard-of','--body','private message']),{mode:0o600});
  assert.deepEqual(google.callInput(file),['+unheard-of','--body','private message']);
  fs.chmodSync(file,0o644);assert.throws(()=>google.callInput(file),{code:'GOOGLE_PRIVATE_PATH'});
  fs.chmodSync(file,0o600);fs.writeFileSync(file,Buffer.from([0xff]));assert.throws(()=>google.callInput(file),{code:'GOOGLE_CALL_INPUT'});
  fs.writeFileSync(file,'x'.repeat(1024*1024+1));assert.throws(()=>google.callInput(file),{code:'GOOGLE_CALL_INPUT'});
  await assert.rejects(main(['--accounts',f.file,'google','call','work','--service','invented','--','widgets','transform','--json','{"body":"private"}']),{code:'GOOGLE_PRIVATE_INPUT_REQUIRED'});
  await allow(f);f.calls.length=0;
  await assert.rejects(google.callGoogle(f.file,'work',f.a,'invented',['widgets','transform','--json','{"body":"private"}'],{...options,privateInput:true},f.d),{code:'GOOGLE_PRIVATE_INPUT_UNSUPPORTED'});
  assert.equal(f.calls.some(args=>args.includes('{"body":"private"}')),false);
});
