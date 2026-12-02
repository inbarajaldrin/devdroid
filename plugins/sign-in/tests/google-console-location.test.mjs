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
test('Console refuses another project or authuser before mutations and never reports a fabricated intended URL',async t=>{
  const f=fixture(t);let current,calls=[];const deps={root:f.dir,guard:async()=>{},check:async()=>({contextId:'expected'}),navigate:async(a,args,url)=>{current=url;},oc:async(a,args)=>{calls.push(args);return args.includes('get')?current:'synthetic console';}};
  await consoleStep(f.file,'work',f.a,{step:'api',api:'gmail.googleapis.com'},deps);
  const good=current;
  for(const change of [{project:'another-persons-project'},{authuser:'1'}]){
    const wrong=new URL(good);for(const [k,v]of Object.entries(change))wrong.searchParams.set(k,v);current=wrong.href;calls=[];
    await assert.rejects(consoleStep(f.file,'work',f.a,{step:'api',api:'gmail.googleapis.com',click:'Enable'},deps),{code:'GOOGLE_CONSOLE_LOCATION'});assert.ok(!calls.some(a=>a.includes('click')));
  }
});
