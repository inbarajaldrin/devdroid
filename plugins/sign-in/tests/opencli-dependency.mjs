import './environment.mjs';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import assert from 'node:assert/strict';
import {packageRoot} from '../lib/adapters.mjs';
import {discoverOpencli} from './browser-dependencies.mjs';

let dependency;
export function opencliDependency(t){
  dependency||=discoverOpencli(path.join(os.homedir(),'test-opencli'),process.env.SIGN_IN_TEST_OPENCLI);
  if(dependency.reason){t.skip(dependency.reason);return false;}
  for(const [from,to] of [[dependency.opencli,packageRoot()],[dependency.commander,path.resolve(packageRoot(),'../../commander')]]){
    fs.mkdirSync(path.dirname(to),{recursive:true});
    if(!fs.existsSync(to))fs.symlinkSync(from,to,process.platform==='win32'?'junction':'dir');
    assert.equal(fs.realpathSync(to),fs.realpathSync(from),'test dependencies must come from the declared install');
  }
  return true;
}
