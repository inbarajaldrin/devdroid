import './environment.mjs';
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {execFileSync} from 'node:child_process';
import {verifyAskLocationCopies} from '../../../scripts/vendor-ask-location.mjs';

test('ask discovery vendors match the canonical reader and Node adapter',verifyAskLocationCopies);

test('native alert vendors match the canonical renderer byte for byte',()=>{
  const canonical=fs.readFileSync(new URL('../../../shared/mac-alert.applescript',import.meta.url));
  for(const file of ['../lib/mac-alert.applescript','../../text/scripts/usage-alert.applescript'])
    assert.deepEqual(fs.readFileSync(new URL(file,import.meta.url)),canonical,'Run node scripts/vendor-mac-alert.mjs');
});
test('vendored native alert compiles without displaying a window',{skip:process.platform!=='darwin'},t=>{
  const dir=fs.mkdtempSync(path.join(os.tmpdir(),'signin-alert-'));t.after(()=>fs.rmSync(dir,{recursive:true,force:true}));
  execFileSync('osacompile',['-o',path.join(dir,'alert.scpt'),fileURLToPath(new URL('../lib/mac-alert.applescript',import.meta.url))]);
});
