import './environment.mjs';
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {execFileSync} from 'node:child_process';

test('vendored native alert compiles without displaying a window',{skip:process.platform!=='darwin'},t=>{
  const dir=fs.mkdtempSync(path.join(os.tmpdir(),'signin-alert-'));t.after(()=>fs.rmSync(dir,{recursive:true,force:true}));
  execFileSync('osacompile',['-o',path.join(dir,'alert.scpt'),fileURLToPath(new URL('../lib/mac-alert.applescript',import.meta.url))]);
});
