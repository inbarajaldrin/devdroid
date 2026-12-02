const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { createHash } = require('node:crypto');
const { execFile, spawn } = require('node:child_process');
const { promisify } = require('node:util');
const { insist, Refusal } = require('./errors.cjs');
const run = promisify(execFile);
// spawn preserves detached process-group ownership; execFile does not forward that option.
function inspectProcess(command,args,options) {
  const child=spawn(command,[path.join(__dirname,'inspection-leader.py'),...args],{...options,stdio:['pipe','pipe','pipe','pipe']});
  const output={stdout:[],stderr:[]};let size=0,overflow=false;
  const result=new Promise((resolve,reject)=>{
    for(const name of ['stdout','stderr'])child[name].on('data',chunk=>{
      size+=chunk.length;
      if(size>options.maxBuffer){overflow=true;output.stdout=[];output.stderr=[];}
      else if(!overflow)output[name].push(chunk);
    });
    child.once('error',reject);
    let status='';child.stdio[3].on('data',chunk=>{status+=chunk;});
    const ended=stream=>new Promise(done=>stream.once('end',done));
    Promise.all([ended(child.stdout),ended(child.stderr),ended(child.stdio[3])]).then(()=>{
      if(status!=='0' || overflow)reject(new Error('Inspection did not complete'));
      else resolve({stdout:Buffer.concat(output.stdout).toString('utf8'),stderr:Buffer.concat(output.stderr).toString('utf8')});
    });
    child.once('exit',()=>reject(new Error('Inspection leader exited')));
  });
  result.child=child;return result;
}
function locateAsk(env = process.env, skill = path.resolve(__dirname, '../..', 'skills/text')) {
  const home = env.HOME || os.homedir();
  const candidates = [env.ASK_SCRIPT, path.resolve(skill, '../ask/scripts/ask.py'), env.CLAUDE_PLUGIN_ROOT && path.join(env.CLAUDE_PLUGIN_ROOT, 'skills/ask/scripts/ask.py'), path.join(home, '.claude/skills/ask/scripts/ask.py')].filter(Boolean);
  const exists = file => { try { return path.isAbsolute(file) && fs.statSync(file).isFile(); } catch (e) { if (['ENOENT', 'ENOTDIR'].includes(e.code)) return false; throw e; } };
  if (env.ASK_SCRIPT) insist(exists(env.ASK_SCRIPT), 'ASK_MISSING', 'ASK_SCRIPT must point to an existing absolute ask.py');
  const standard = candidates.find(exists); if (standard) return standard;
  // Resolve the installed dependency's plugin root from its catalog, not a vendored copy.
  const installed = path.join(home, '.claude/plugins/installed_plugins.json');
  if (fs.existsSync(installed)) {
    const registry = JSON.parse(fs.readFileSync(installed, 'utf8'));
    for (const [name, entries] of Object.entries(registry.plugins || {})) if (name.split('@')[0] === 'session-tools') {
      for (const entry of Array.isArray(entries) ? entries : [entries]) if (entry.installPath) candidates.push(path.join(entry.installPath, 'skills/ask/scripts/ask.py'));
    }
  }
  const registered = candidates.find(exists); if (registered) return registered;
  for (let dir = path.resolve(skill); ; dir = path.dirname(dir)) {
    const catalog = path.join(dir, '.claude-plugin/marketplace.json');
    if (fs.existsSync(catalog)) {
      const manifest = JSON.parse(fs.readFileSync(catalog, 'utf8'));
      const declarations = (manifest.plugins || []).filter(entry => entry.name === 'session-tools');
      if (declarations.length) {
        const file = declarations.filter(entry => typeof entry.source === 'string' && entry.source.startsWith('.'))
          .map(entry => path.resolve(dir, entry.source, 'skills/ask/scripts/ask.py')).find(exists);
        insist(file, 'ASK_MISSING', 'The marketplace declares session-tools but its local ask.py is missing; install it or set ASK_SCRIPT');
        return file;
      }
    }
    if (dir === path.dirname(dir)) break;
  }
  const file = candidates.find(exists);
  insist(file, 'ASK_MISSING', 'Install the session-tools /ask dependency or set ASK_SCRIPT'); return file;
}
class Ask {
  constructor({ script = locateAsk(), directory, execute = run }) { Object.assign(this, { script, directory, execute }); }
  workers(){return require('./store.cjs').read(path.join(this.directory,'workers.json'),{});}
  saveWorkers(workers){require('./store.cjs').write(path.join(this.directory,'workers.json'),workers);}
  async observe(worker,target,homes){
    const receipt=require('./store.cjs').read(worker.receipt,null);
    if(!receipt || receipt.kind==='started'){
      if(receipt?.observerPid)try{process.kill(receipt.observerPid,0);}catch(e){if(e.code==='ESRCH'){const {Refusal}=require('./errors.cjs');throw new Refusal('ASK_ACCEPTANCE_UNKNOWN','The worker observer stopped before acknowledgement; inspect the worker before releasing the message');}throw e;}
      return {status:'observing',worker};
    }
    if(receipt.kind!=='accepted'){
      const {Refusal}=require('./errors.cjs');const e=new Refusal('ASK_FAILED',receipt.code+': '+(receipt.detail || 'Inspect the worker output before releasing this message'));
      e.notDelivered=receipt.kind==='not-delivered';const id=receipt.threadId || receipt.sessionId || worker.sessionId;if(id)e.assignment={agent:target.agent,id};throw e;
    }
    this.remember(target,receipt,homes);
    if(target.kind==='standing')homes[worker.key]=receipt.sessionId;
    const workers=this.workers();if(!worker.stream)delete workers[worker.key];this.saveWorkers(workers);
    return {...receipt,status:'completed'};
  }
  remember(target, receipt, homes) {
    if (target.kind !== 'home') return;
    insist(receipt.threadId || receipt.sessionId,'ASK_METADATA','Inspect and record the accepted home session/thread id before resolving its failure');
    const key = createHash('sha256').update(JSON.stringify([target.host,target.agent,target.kind,target.cwd,...(target.homeKey?[target.homeKey]:[])])).digest('hex');
    homes[key] = receipt.threadId || receipt.sessionId;
  }
  async deliver(target, prompt, homes, context = {}) {
    let standingId;
    const agents=require('./agents.cjs');
    if(target.kind==='standing' && !agents.isUUID(target.id)){
      const list=await agents.roster([target.host],target.host,this.execute,this.script);
      const found=agents.resolveStanding(list.agents,target.id,target);
      if(!found || !agents.isUUID(found.sessionId))throw Object.assign(new Refusal('AGENT_UNRESOLVED',agents.resolveReason(list.agents,target.id) || 'No unique agent matches the standing name; this message stays held'),{notDelivered:true});
      standingId=found.sessionId;
    }
    const temp = fs.mkdtempSync(path.join(this.directory, 'ask-'));
    const promptFile = path.join(temp, 'prompt.txt'), metadata = path.join(temp, 'metadata.json'), outcome = path.join(temp,'outcome.json');
    fs.writeFileSync(promptFile, prompt, { mode: 0o600 });
    const key = createHash('sha256').update(JSON.stringify([target.host, target.agent, target.kind, target.kind === 'home' ? target.cwd : target.id,...(target.homeKey?[target.homeKey]:[])])).digest('hex');
    const args = [this.script, '--raw', '--no-wait', '--prompt-file', promptFile, '--metadata', metadata,'--outcome',outcome];
    if(target.permissions){for(const [name,value] of Object.entries(target.permissions))if(['sandbox','approvalPolicy','permissionMode'].includes(name))args.push('--'+name.replace(/[A-Z]/g,c=>'-'+c.toLowerCase()),value);for(const tool of target.permissions.allowedTools || [])args.push('--allowed-tools',tool);}
    let pending=this.workers()[key];
    if(pending?.persistent && JSON.stringify(pending.permissions || null)!==JSON.stringify(target.permissions || null)){fs.rmSync(temp,{recursive:true,force:true});insist(false,'ASK_WORKER_PERMISSIONS_CHANGED','The chosen permissions changed. Apply them to the existing agent or choose a new homeKey before releasing this message; the old agent was not reused.');}
    if(pending?.stream){
      const root=require('./store.cjs').read(pending.rootReceipt,null);
      // A worker that has exited, cleanly or not, cannot take more input; its last message was already settled.
      if(root?.closed){const workers=this.workers();delete workers[key];this.saveWorkers(workers);pending=undefined;}
      else{
        if(JSON.stringify(pending.permissions || null)!==JSON.stringify(target.permissions || null)){fs.rmSync(temp,{recursive:true,force:true});insist(false,'ASK_WORKER_PERMISSIONS_CHANGED','The chosen permissions changed. Apply them to the existing agent or choose a new homeKey before the owner resends; the old worker was not reused.');}
        args.push('--worker-input',pending.rootReceipt);
      }
    }else if(pending && !(target.kind==='home' && homes[key])){
      if(!pending.receipt){fs.rmSync(temp,{recursive:true,force:true});insist(false,'ASK_WORKER_PENDING','A previous worker has no completion receipt. Inspect it and record its exact session before starting another.');}
      const observation=await this.observe(pending,target,homes);
      if(observation.status==='observing'){fs.rmSync(temp,{recursive:true,force:true});return {status:'queued',worker:pending};}
    }
    if (target.agent === 'codex') args.push('--codex', '--mid-turn','--exact');
    const saved = homes[key];
    insist(!['home','standing'].includes(target.kind) || saved || Object.keys(homes).length < 500, 'HOME_CAPACITY', 'Too many retained agents; review unused agents before creating another');
    insist(pending || Object.keys(this.workers()).length<500,'HOME_CAPACITY','Too many observed workers; inspect and retire unused agents before starting another');
    if (target.cwd) args.push('--cwd', target.cwd);
    if (target.kind === 'home' && !saved) args.push('--start', '--name', target.name || target.homeKey || path.basename(target.cwd));
    else {
      let session = saved || standingId || target.id;
      args.push('--session', session);
      if (target.agent === 'claude') args.push(...(target.kind === 'live' || standingId || agents.isUUID(session) ? ['--exact', '--ensure'] : ['--ensure']));
    }
    const workerLog=path.join(this.directory, `${key}-${path.basename(temp)}.log`);
    const workerReceipt=workerLog+'.receipt.json';
    if (target.agent === 'claude') {
      args.push('--output', workerLog,'--startup-timeout','2');
      if (pending?.stream) args.push('--worker-receipt',workerReceipt);
      if(context.deliveryId)args.push('--allowed-tools',`Bash(node ${JSON.stringify(path.resolve(__dirname,'../../scripts/text.cjs'))} respond --stdin)`);
    }
    try {
      // --no-wait waits only for a transport acceptance, never for the agent's turn.
      // A hung handshake releases its slot; a killed call is uncertain and cannot retry.
      // A closed session has to come back first, which outlasts an ordinary handshake.
      const result = await this.execute('python3', args, { maxBuffer: 1024 * 1024, timeout: target.kind === 'live' ? 150000 : 30000, env: { ...process.env, TEXT_TARGET: JSON.stringify(target), ...(context.assignmentFile?{ASK_ASSIGNMENT_FILE:context.assignmentFile}:{}) } });
      const meta = fs.existsSync(metadata) ? JSON.parse(fs.readFileSync(metadata, 'utf8')) : {};
      const typed = fs.existsSync(outcome) ? JSON.parse(fs.readFileSync(outcome,'utf8')) : null;
      if(typed?.version===1 && (typed.kind==='started' || meta.socket)){
        const worker={key,sessionId:meta.sessionId,receipt:meta.workerReceipt,permissions:target.permissions,...(meta.socket?{stream:true,rootReceipt:pending?.rootReceipt || meta.workerReceipt}:{})};const workers=this.workers();workers[key]=worker;this.saveWorkers(workers);
        if(worker.receipt)return this.observe(worker,target,homes);
      }
      insist(typed?.version===1 && typed.kind==='accepted' && meta.status!=='spawned','ASK_ACCEPTANCE_UNKNOWN','/ask returned no typed acknowledgement for this message; inspect the worker log before resending');
      if (target.kind === 'home') {
        insist(meta.threadId || meta.sessionId || saved, 'ASK_METADATA', 'Home start did not record an agent id');
        homes[key] = meta.threadId || meta.sessionId || saved;
        // Retain the chosen powers for every persistent agent, so later messages cannot silently change them.
        const workers=this.workers();if(!workers[key]?.stream){workers[key]={key,persistent:true,sessionId:homes[key],permissions:target.permissions};this.saveWorkers(workers);}
      }
      return { status: meta.status || 'delivered', ...meta, detail: result.stderr || '' };
    } catch (e) {
      const { Refusal } = require('./errors.cjs');
      const reason=(e.stderr || e.message)+(target.agent==='claude'?' (worker log: '+workerLog+')':'');
      let typed; try { typed=JSON.parse(fs.readFileSync(outcome,'utf8')); } catch {}
      if(typed?.version===1 && typed.kind==='not-delivered' && typed.code==='TARGET_BUSY')return {status:'queued'};
      const notDelivered = !e.killed && !e.signal && (['ENOENT','ENOTDIR'].includes(e.code) || typed?.version===1 && typed.kind==='not-delivered');
      const error = new Refusal(notDelivered ? 'ASK_FAILED' : 'ASK_ACCEPTANCE_UNKNOWN', reason);
      error.notDelivered = notDelivered;
      if(typed?.version===1){
        let meta;try{meta=JSON.parse(fs.readFileSync(metadata,'utf8'));}catch{}
        const id=typed.threadId || typed.sessionId || meta?.threadId || meta?.sessionId;
        if(typeof id==='string' && id)error.assignment={agent:target.agent,id};
      }
      // Agent failures always need repair and the owner's explicit resend.
      // A missing session is not a momentary WhatsApp transport failure.
      error.retryable = false;
      throw error;
    } finally { fs.rmSync(temp, { recursive: true, force: true }); }
  }
  // Rename the addressed agent where it runs, keeping its id.
  async rename(target, name) {
    insist(target.kind === 'live', 'RENAME_UNSUPPORTED', 'Only an agent addressed by its id can be renamed');
    try {
      const result = await this.execute('python3', [this.script, ...(target.agent==='codex'?['--codex']:[]), '--rename', name, '--session', target.id, '--exact'], { maxBuffer: 1024 * 1024, timeout: 20000 });
      return JSON.parse(result.stdout);
    } catch (e) {
      const { Refusal } = require('./errors.cjs');
      throw new Refusal('RENAME_FAILED', /ERROR: (.*)/.exec(String(e.stderr || ''))?.[1] || 'the session could not be renamed');
    }
  }
  async inspect(target, probe) {
    if (!['claude','codex'].includes(target.agent) || !target.id) return {};
    const ends=Date.now()+750,unknown={compactedAt:null,...(probe?{quoteInContext:null}:{})};
    const args=[this.script,...(target.agent==='codex'?['--codex']:[]),'--inspect',
      ...(/^[0-9a-f-]{36}$/i.test(target.id)?['--exact']:[]),'--session',target.id];
    let temp,softTimer,hardTimer,child,group,reaped=false,signallable=true,leaderDone,termSent=false;
    const live=()=>group && signallable && !reaped && child.exitCode===null && child.signalCode===null;
    const kill=signal=>{if(live())try{if(signal==='SIGTERM')termSent=true;process.kill(-group,signal);}catch{signallable=false;} };
    try {
      if(probe){
        temp=fs.mkdtempSync(path.join(this.directory,'context-'));
        const file=path.join(temp,'probe.json');fs.writeFileSync(file,JSON.stringify(probe),{mode:0o600});
        args.push('--context-file',file);
      } else args.push('--compaction-only');
      if(process.platform==='win32' || ends-Date.now()<=200)return unknown;
      const running=(this.execute===run?inspectProcess:this.execute)('python3',args,{maxBuffer:1024*1024,detached:true,
        env:{...process.env,ASK_INSPECTION_DEADLINE_MS:String(ends),ASK_INSPECTION_OWN_GROUP:'1'}});
      child=running.child;
      group=child?.pid;
      if(child)leaderDone=new Promise(resolve=>{
        if(!live()){reaped=true;resolve();}
        else child.once('exit',()=>{reaped=true;resolve();});
      });
      softTimer=setTimeout(()=>kill('SIGTERM'),Math.max(1,ends-Date.now()-200));
      const deadline=new Promise(resolve=>{hardTimer=setTimeout(()=>{kill('SIGKILL');resolve(unknown);},Math.max(1,ends-Date.now()));});
      const result=await Promise.race([deadline,running]);
      if(result===unknown){if(live())await leaderDone;return unknown;}
      return JSON.parse(result.stdout);
    } catch { return unknown; }
    finally {
      clearTimeout(softTimer);clearTimeout(hardTimer);
      // Every outcome cleans the group while its dedicated leader still owns the ID.
      if(live()){
        if(!termSent)kill('SIGTERM');
        await new Promise(resolve=>setTimeout(resolve,Math.max(0,Math.min(200,ends-Date.now()))));
        kill('SIGKILL');
        if(live())await leaderDone;
      }
      child?.stdin?.destroy();child?.stdout?.destroy();child?.stderr?.destroy();if(temp)fs.rmSync(temp,{recursive:true,force:true});
    }
  }
}
module.exports = { Ask, locateAsk, inspectProcess };
