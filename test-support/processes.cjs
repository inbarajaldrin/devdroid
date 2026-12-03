// Process receipts survive failed test workers. Never signal a PID on its own:
// match its uid, start time and command against a receipt made at spawn.
const fs = require('node:fs');
const path = require('node:path');
const {ChildProcess, spawnSync} = require('node:child_process');
const pause = ms => new Promise(resolve => setTimeout(resolve, ms));

function processes() {
  const result = spawnSync('ps', ['-axo', 'uid=,pid=,ppid=,pgid=,stat=,lstart=,command='], {encoding:'utf8'});
  if (result.status !== 0) throw Error('Cannot verify test process ownership: ' + result.stderr);
  return result.stdout.split('\n').flatMap(line => {
    const m = line.trim().match(/^(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s+(\S+)\s+(\S+\s+\S+\s+\d+\s+[\d:]+\s+\d+)\s+(.*)$/);
    return m ? [{uid:+m[1],pid:+m[2],parent:+m[3],group:+m[4],state:m[5],start:m[6],command:m[7]}] : [];
  });
}
const same = (a,b) => b && !b.state.startsWith('Z') && a.uid===b.uid && a.pid===b.pid && a.start===b.start && a.command===b.command;
const read = file => JSON.parse(fs.readFileSync(file,'utf8'));
function receipts(scope) {
  return fs.readdirSync(scope).filter(name => /^\d+\.json$/.test(name)).map(name => read(path.join(scope,name)));
}
function survivors(scope) {
  const table=processes(), records=receipts(scope), {roots,ancestors=[]}=read(path.join(scope,'scope.json'));
  const owned=new Map(records.filter(record=>same(record,table.find(p=>p.pid===record.pid))).map(p=>[p.pid,p]));
  // Audit the unique test homes independently of spawn interception, including
  // programs that cleared NODE_OPTIONS before starting detached descendants.
  for(const p of table)if(p.uid===process.getuid()&&!p.state.startsWith('Z')&&!ancestors.some(a=>same(a,p))&&roots.some(root=>p.command.includes(root+path.sep)))owned.set(p.pid,p);
  // Chrome helpers share the detached launch's group. If Chrome already exited,
  // require a surviving group member to name this scope's unique profile root.
  for(const record of records)if(record.group===record.pid){
    const members=table.filter(p=>p.uid===record.uid&&p.group===record.group&&!p.state.startsWith('Z'));
    if(owned.has(record.pid)||members.some(p=>roots.some(root=>p.command.includes(root+path.sep)))){
      for(const p of members)owned.set(p.pid,p);
    }
  }
  return [...owned.values()];
}
function signal(record, sig) {
  const current=processes().find(p=>p.pid===record.pid);
  if(!same(record,current))return;
  try{process.kill(record.pid,sig);}catch(error){if(error.code!=='ESRCH')throw error;}
}
async function cleanup(scope) {
  // Capture helpers before the leader exits and loses its process-tree evidence.
  const records=survivors(scope);
  for(const record of records)signal(record,'SIGTERM');
  const alive=()=>{const table=processes();return records.filter(record=>same(record,table.find(p=>p.pid===record.pid)));};
  let deadline=Date.now()+3000;
  while(alive().length&&Date.now()<deadline)await pause(50);
  for(const record of alive())signal(record,'SIGKILL');
  deadline=Date.now()+3000;
  while(alive().length&&Date.now()<deadline)await pause(50);
  const left=survivors(scope);
  if(left.length)throw Error('Test processes did not stop: '+left.map(p=>p.pid+' '+p.command).join('\n'));
}
function emergencyCleanup(scope) {
  // The synchronous exit fallback covers process.exit and uncaught exceptions;
  // the parent suite's independent audit covers a worker killed by a timeout.
  const records=survivors(scope);
  for(const record of records)signal(record,'SIGKILL');
  const deadline=Date.now()+3000;
  while(survivors(scope).length&&Date.now()<deadline)Atomics.wait(new Int32Array(new SharedArrayBuffer(4)),0,0,20);
  if(survivors(scope).length){process.stderr.write('Test processes survived emergency cleanup\n');process.exitCode=1;}
}
let installed=false;
function record(scope,pid){
  const proof=processes().find(p=>p.pid===pid);
  if(proof)fs.writeFileSync(path.join(scope,pid+'.json'),JSON.stringify(proof),{mode:0o600});
}
function install(scope) {
  process.env.DEVDROID_TEST_PROCESS_SCOPE=scope;
  if(installed)return;
  installed=true;
  const original=ChildProcess.prototype.spawn;
  ChildProcess.prototype.spawn=function(options){
    const result=Reflect.apply(original,this,[options]);
    if(this.pid)record(process.env.DEVDROID_TEST_PROCESS_SCOPE,this.pid);
    return result;
  };
}
function createScope(registry,roots) {
  fs.mkdirSync(registry,{recursive:true,mode:0o700});
  const scope=fs.mkdtempSync(path.join(registry,'scope-'));
  const table=processes(),ancestors=[];let pid=process.pid;
  while(pid){const record=table.find(p=>p.pid===pid);if(!record)break;ancestors.push(record);pid=record.parent;}
  roots=[...new Set(roots.flatMap(root=>[path.resolve(root),fs.realpathSync(root)]))];
  fs.writeFileSync(path.join(scope,'scope.json'),JSON.stringify({roots,ancestors}),{mode:0o600});
  return scope;
}
async function audit(registry) {
  const scopes=[];
  const visit=dir=>{for(const entry of fs.readdirSync(dir,{withFileTypes:true}))if(entry.isDirectory()){
    const file=path.join(dir,entry.name);if(entry.name.startsWith('scope-'))scopes.push(file);else visit(file);
  }};
  visit(registry);
  const left=scopes.flatMap(survivors);
  if(left.length){
    // Still fail after cleaning: the suite must expose missing fixture teardown.
    for(const scope of scopes)await cleanup(scope);
    throw Error('Test process leak: '+left.map(p=>p.pid+' '+p.command).join('\n'));
  }
}
module.exports={install,record,createScope,cleanup,emergencyCleanup,survivors,audit,processes,same};
