import './environment.mjs';
import test from 'node:test';import assert from 'node:assert/strict';import fs from 'node:fs';import path from 'node:path';
import { staleCopy } from '../lib/stale-copy.mjs';
import { temp } from './support.mjs';
test('an outdated cached copy hands commands to the installed runtime; the installed copy, the runtime and a checkout run themselves',t=>{
  const home=temp(t),cache=v=>path.join(home,'.claude','plugins','cache','devdroid','sign-in',v),runtime=path.join(home,'.devdroid','browser','runtime');
  for(const d of [cache('old'),cache('new'),path.join(runtime,'scripts')])fs.mkdirSync(d,{recursive:true});
  fs.writeFileSync(path.join(runtime,'scripts','sign-in.mjs'),'');
  fs.mkdirSync(path.join(home,'.claude','plugins'),{recursive:true});
  fs.writeFileSync(path.join(home,'.claude','plugins','installed_plugins.json'),JSON.stringify({plugins:{'sign-in@devdroid':[{installPath:cache('new')}]}}));
  assert.equal(staleCopy(cache('old'),{home,runtime}),path.join(runtime,'scripts','sign-in.mjs'));
  assert.equal(staleCopy(cache('new'),{home,runtime}),null,'the installed version runs itself');
  assert.equal(staleCopy(runtime,{home,runtime}),null);assert.equal(staleCopy(path.join(home,'src','sign-in'),{home,runtime}),null,'a source checkout runs itself');
});
