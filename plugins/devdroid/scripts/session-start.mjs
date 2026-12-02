import path from 'node:path';
import {spawn} from 'node:child_process';
import {ROOT} from './common.mjs';

// The host runs this hook asynchronously. The detached worker makes bounded requests
// and returns only a terminal notice; no conversation content is sent.
try {
  const child=spawn('node',[path.join(ROOT,'scripts/check.mjs'),'--notice'],{detached:true,stdio:['ignore','pipe','ignore'],windowsHide:true});
  child.stdout.pipe(process.stdout);
  child.on('error',()=>{});child.unref();
}catch{/* Update hints never prevent a session from opening. */}
