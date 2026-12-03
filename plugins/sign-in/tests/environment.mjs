// Direct `node --test tests/*.test.mjs` is as isolated as scripts/test.mjs.
import '../../../test-support/home.cjs';
import fs from 'node:fs';import os from 'node:os';import path from 'node:path';import {fileURLToPath} from 'node:url';
import {after} from 'node:test';
import processSupport from '../../../test-support/processes.cjs';
const repo=fs.realpathSync(path.resolve(path.dirname(fileURLToPath(import.meta.url)),'../..')),base=path.join(process.env.SIGN_IN_TEST_DIR||os.tmpdir(),'sign-in-tests');
fs.mkdirSync(base,{recursive:true,mode:0o700});
const scratch=fs.mkdtempSync(path.join(base,'process-'));
const inside=file=>{if(!file)return false;let parent=path.resolve(file);const tail=[];if(!parent.startsWith(repo+path.sep))return false;while(true){try{return path.join(fs.realpathSync(parent),...tail).startsWith(repo+path.sep);}catch(e){if(e.code!=='ENOENT')return false;tail.unshift(path.basename(parent));const next=path.dirname(parent);if(next===parent)return false;parent=next;}}};
const home=inside(process.env.HOME)?process.env.HOME:path.join(scratch,'home'),tmp=inside(os.tmpdir())?os.tmpdir():path.join(scratch,'tmp');
for(const dir of [home,tmp])fs.mkdirSync(dir,{recursive:true,mode:0o700});
process.env.HOME=home;process.env.TMPDIR=tmp;if(!inside(process.env.SIGN_IN_HOME))process.env.SIGN_IN_HOME=path.join(home,'browser');
// Fixtures never inherit a live agent address or executable notification override.
for(const key of ['CLAUDE_CODE_SESSION_ID','CODEX_THREAD_ID','ASK_SCRIPT'])delete process.env[key];
process.env.SIGN_IN_NO_WINDOW='1';
// Nor the desktop it was started from: no test window or desktop rule ever reaches the screen.
for(const key of ['DISPLAY','WAYLAND_DISPLAY','XDG_CURRENT_DESKTOP'])delete process.env[key];
const registry=process.env.DEVDROID_TEST_PROCESS_REGISTRY||path.join(scratch,'processes');
process.env.DEVDROID_TEST_PROCESS_REGISTRY=registry;
const inherited=process.env.DEVDROID_TEST_PROCESS_SCOPE;
const scope=inherited||processSupport.createScope(registry,[scratch]);
processSupport.install(scope);
// Register before any fixture can start a process. Per-test cleanup is also
// installed by real browser fixtures; this covers implicit and failed starts.
if(process.env.NODE_TEST_CONTEXT&&!inherited)after(()=>processSupport.cleanup(scope));
process.once('exit',()=>{
  if(!inherited)processSupport.emergencyCleanup(scope);
  fs.rmSync(scratch,{recursive:true,force:true});
});
export function testProcesses(t){
  const stop=()=>processSupport.cleanup(scope);
  t.after(stop);
  return stop;
}
