import './environment.mjs';
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {temp} from './support.mjs';
import {discoverChrome,discoverOpencli} from './browser-dependencies.mjs';
import {pins} from '../browser/settings.mjs';

test('isolated suites refuse browser and CLI dependency discovery even with executable overrides',t=>{
  const root=temp(t),chrome=path.join(root,'browser');
  fs.writeFileSync(chrome,'fixture browser',{mode:0o700});
  const cli=path.join(root,'node_modules',...pins.opencli.package.split('/'));
  const files={'package.json':JSON.stringify({name:pins.opencli.package,version:pins.opencli.version}),'node_modules/commander/esm.mjs':'','dist/src/discovery.js':'','dist/src/registry.js':'','dist/src/commands/browser.js':'','dist/src/browser/cdp.js':''};
  for(const [name,body]of Object.entries(files)){const file=path.join(cli,name);fs.mkdirSync(path.dirname(file),{recursive:true});fs.writeFileSync(file,body);}
  assert.ok(discoverChrome(chrome).reason,'no browser is made available to an isolated suite');
  assert.ok(discoverOpencli(root,cli).reason,'no CLI dependency is made available to an isolated suite');
});
