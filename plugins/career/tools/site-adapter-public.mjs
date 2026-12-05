// Execute an effective OpenCLI public read command without opening a login.
import path from 'node:path';
import {pathToFileURL} from 'node:url';
const [entry,root,site,name,...args]=process.argv.slice(2);
const lib=file=>import(pathToFileURL(path.resolve(path.dirname(entry),'../lib',file)).href);
try{
  const {discover,opencliModule}=await lib('adapters.mjs');
  const {parseAdapter}=await import(pathToFileURL(path.resolve(path.dirname(entry),'../browser/adapter-runner.mjs')).href);
  await(await opencliModule('discovery')).ensureUserCliCompatShims(path.dirname(root));
  const registry=await discover({user:root});
  const command=registry.get(site+'/'+name);
  if(!command||command.browser!==false||command.access!=='read')throw Object.assign(Error('Only an effective public read adapter can use this entrance'),{code:'ADAPTER_PUBLIC_READ_REQUIRED'});
  const prepared=await parseAdapter(command,args);
  const result=await(await opencliModule('execution')).executeCommand(command,prepared,false,{prepared:true,trace:'off'});
  process.stdout.write(JSON.stringify({ok:true,data:result}));
}catch(error){
  process.stderr.write(JSON.stringify({ok:false,code:error.code||'ADAPTER_PUBLIC_FAILED',error:'The public adapter refused; inspect its declared input and mapping'}));process.exitCode=1;
}
