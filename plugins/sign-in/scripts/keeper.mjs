#!/usr/bin/env node
import { keepSignIn } from '../lib/sign-in.mjs';
const [mode,file,generation]=process.argv.slice(2);
const ready=()=>{if(process.connected)process.send?.({ready:true},()=>{});};
try { if(mode==='sign-in')await keepSignIn(file,{ready});else if(mode==='plain-sign-in')await (await import('../lib/plain.mjs')).keepPlain(file,generation,{ready});else if(mode==='sign-in-notice'){ready();await (await import('../lib/notifications.mjs')).notifyHandoff(file,generation);}else if(mode==='bridge-idle')await (await import('../lib/bridge-lifecycle.mjs')).keepBridges(file,{ready});else if(mode==='download-guard')await (await import('../lib/download.mjs')).keepDownloads(file,generation,{ready});else if(mode==='human')await (await import('../lib/human-lease.mjs')).keepHuman(file,{ready});else throw Error('Unknown keeper mode'); }
catch { process.exitCode=1; }
