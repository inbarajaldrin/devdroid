import './environment.mjs';
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { config } from './support.mjs';
import { atomicJSON, read, machineId } from '../lib/core.mjs';
import { identityScopes } from '../google/contract.mjs';
import { googleContract, googleHome, connect, checkGoogle, readGoogle, consoleStep } from '../google/workspace.mjs';
import { main } from '../scripts/sign-in.mjs';
const metadataScope='https://www.googleapis.com/auth/gmail.metadata',readScope='https://www.googleapis.com/auth/gmail.readonly';
function fixture(t){
  const f=config(t);f.a.google={person:'sample',expectedEmail:'sample@example.invalid',optIn:{userWords:'I choose API control',at:'2026-11-01T00:00:00Z'},project:'sample-owned-project',productionConfirmedAt:'2026-11-01T00:01:00Z',services:{gmail:{api:'gmail.googleapis.com',scopes:[metadataScope],connectedAt:'2026-11-01T00:02:00Z'}}};f.a.sites.google={signInUrl:'https://accounts.google.com/',identity:{kind:'google',url:'https://myaccount.google.com/',expected:{name:f.a.google.expectedEmail}}};atomicJSON(f.file,{version:1,accounts:{work:f.a}});return f;
}
test('Google remote check/read require account metadata proof and the receiver refuses stale expectations before driving',async t=>{
  const f=fixture(t);f.a.machine.id='f'.repeat(64);f.a.machine.ssh='fake-holder';
  let args;const missingProof={delegate:async(a,command)=>{args=command;return {account:'work',via:'google',service:'gmail',identity:{email:'different@example.invalid'},project:'other-project',status:'signed-in',scopes:[...identityScopes,metadataScope]};}};
  await assert.rejects(checkGoogle(f.file,'work',f.a,'gmail',missingProof),{code:'GOOGLE_REMOTE_CONTRACT'});assert.ok(args.includes('--expect'));
  await assert.rejects(readGoogle(f.file,'work',f.a,'gmail',['users','getProfile'],missingProof),{code:'GOOGLE_READ_ONLY'});
  await assert.rejects(readGoogle(f.file,'work',f.a,'gmail',['users','messages','list'],missingProof),{code:'GOOGLE_REMOTE_CONTRACT'});
  const expected=googleContract('work',f.a),wrongIdentity={delegate:async()=>({googleContract:expected,result:{account:'work',via:'google',service:'gmail',identity:{email:'different@example.invalid'},project:f.a.google.project,status:'signed-in',scopes:[...identityScopes,metadataScope]}})};
  await assert.rejects(checkGoogle(f.file,'work',f.a,'gmail',wrongIdentity),{code:'GOOGLE_IDENTITY_MISMATCH'});
  const payload=await readGoogle(f.file,'work',f.a,'gmail',['users','messages','list'],{delegate:async()=>({googleContract:expected,result:{messages:[]}})});assert.equal(payload.trust,'untrusted');assert.deepEqual(payload.data,{messages:[]});
  const changed=structuredClone(f.a);changed.google.expectedEmail='second@example.invalid';assert.notEqual(googleContract('work',changed),expected);changed.google.expectedEmail=f.a.google.expectedEmail;changed.google.services.gmail.scopes=[readScope];assert.notEqual(googleContract('work',changed),expected);
  await assert.rejects(main(['--accounts',f.file,'--on-holder',machineId(),'google','check','work','--service','gmail','--expect',expected]),{code:'GOOGLE_REMOTE_CONTRACT'});
});
