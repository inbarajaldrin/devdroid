// Reap only our X server, after every Chrome it served has exited. Never adopt somebody else's display.
import fs from 'node:fs';
import path from 'node:path';
import {read,processStart,locked} from '../lib/core.mjs';
const file=process.argv[2];
let done=false;
while(!done){
  await new Promise(r=>setTimeout(r,1000));
  try{await locked(path.join(path.dirname(file),'owner'),()=>{
    const state=read(file);
    if(!state.start||processStart(state.pid)!==state.start){done=true;return;}
    state.clients=state.clients.filter(c=>c.start&&processStart(c.pid)===c.start);
    if(state.clients.length||Date.now()-state.created<30000)return;
    process.kill(state.pid,'SIGTERM');fs.rmSync(file,{force:true});done=true;
  });}catch(e){if(e.code==='ENOENT')done=true;else if(e.code!=='BUSY')throw e;}
}
