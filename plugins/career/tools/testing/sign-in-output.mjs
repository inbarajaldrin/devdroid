// Run the dependency's own CLI with its own process fakes. No live accounts or bridges.
import {pathToFileURL} from 'node:url';
import {execFile} from 'node:child_process';
import {promisify} from 'node:util';
const execute=promisify(execFile);
const base=process.argv[2];
const {fakeCLI}=await import(pathToFileURL(base+'/tests/support.mjs'));
const {pins}=await import(pathToFileURL(base+'/browser/settings.mjs'));
const cleanups=[];
try {
 const f=fakeCLI({after:fn=>cleanups.push(fn)},process.argv[4]==='conflict'?{daemonVersion:pins.opencli.version+'-fixture-conflict'}:{});
 if (process.argv[3]) {
   const runner=process.argv[3];
   const env={...f.env};
   let result;
   try{result={status:0,stdout:(await execute(process.execPath,[runner,base+'/scripts/sign-in.mjs'],{env})).stdout};}
   catch(error){result={status:error.code,stderr:error.stderr};}
   process.stdout.write(JSON.stringify({...result,calls:f.calls()}));
 } else {
   // Model a reviewed account with a confirmed check URL for the signed-in receipt.
   const {atomicJSON}=await import(pathToFileURL(base+'/lib/core.mjs'));
   const identity=f.a.sites[f.a.primary].identity;
   Object.assign(identity,{checkUrl:identity.url,recordedAt:new Date().toISOString()});
   atomicJSON(f.file,{version:1,accounts:{work:f.a}});
   process.stdout.write((await execute(process.execPath,[base+'/scripts/sign-in.mjs','--accounts',f.file,'check','work','--site',f.a.primary],{env:f.env})).stdout);
 }
} finally {for(const fn of cleanups.reverse())await fn();}
