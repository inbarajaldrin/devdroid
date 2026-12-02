// Direct `node --test tests/*.test.mjs` is as isolated as scripts/test.mjs.
import '../../../test-support/home.cjs';
import fs from 'node:fs';import os from 'node:os';import path from 'node:path';import {fileURLToPath} from 'node:url';
const repo=fs.realpathSync(path.resolve(path.dirname(fileURLToPath(import.meta.url)),'../..')),base=path.join(process.env.SIGN_IN_TEST_DIR||os.tmpdir(),'sign-in-tests');
fs.mkdirSync(base,{recursive:true,mode:0o700});
const scratch=fs.mkdtempSync(path.join(base,'process-'));
process.once('exit',()=>fs.rmSync(scratch,{recursive:true,force:true}));
const inside=file=>{if(!file)return false;let parent=path.resolve(file);const tail=[];if(!parent.startsWith(repo+path.sep))return false;while(true){try{return path.join(fs.realpathSync(parent),...tail).startsWith(repo+path.sep);}catch(e){if(e.code!=='ENOENT')return false;tail.unshift(path.basename(parent));const next=path.dirname(parent);if(next===parent)return false;parent=next;}}};
const home=inside(process.env.HOME)?process.env.HOME:path.join(scratch,'home'),tmp=inside(os.tmpdir())?os.tmpdir():path.join(scratch,'tmp');
for(const dir of [home,tmp])fs.mkdirSync(dir,{recursive:true,mode:0o700});
process.env.HOME=home;process.env.TMPDIR=tmp;if(!inside(process.env.SIGN_IN_HOME))process.env.SIGN_IN_HOME=path.join(home,'browser');
// Fixtures never inherit a live agent address or executable notification override.
for(const key of ['CLAUDE_CODE_SESSION_ID','CODEX_THREAD_ID','ASK_SCRIPT'])delete process.env[key];
process.env.SIGN_IN_NO_WINDOW='1';
// Nor the desktop it was started from: no test window or desktop rule ever reaches the screen.
for(const key of ['DISPLAY','WAYLAND_DISPLAY','XDG_CURRENT_DESKTOP'])delete process.env[key];
