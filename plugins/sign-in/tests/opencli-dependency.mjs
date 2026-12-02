import './environment.mjs';
import fs from 'node:fs';
import path from 'node:path';
import assert from 'node:assert/strict';
import {packageRoot} from '../lib/adapters.mjs';
import {pins} from '../browser/settings.mjs';

// Supply a disposable npm install, never a personal sign-in runtime.
export function opencliDependency(){
  const source=process.env.SIGN_IN_TEST_OPENCLI;
  assert.ok(source&&path.isAbsolute(source),'Set SIGN_IN_TEST_OPENCLI to a temporary install of '+pins.opencli.package+'@'+pins.opencli.version);
  assert.equal(JSON.parse(fs.readFileSync(path.join(source,'package.json'))).version,pins.opencli.version);
  for(const [from,to] of [[source,packageRoot()],[path.resolve(source,'../../commander'),path.resolve(packageRoot(),'../../commander')]]){
    fs.mkdirSync(path.dirname(to),{recursive:true});
    if(!fs.existsSync(to))fs.symlinkSync(from,to);
    assert.equal(fs.realpathSync(to),fs.realpathSync(from),'test dependencies must come from the declared install');
  }
}
