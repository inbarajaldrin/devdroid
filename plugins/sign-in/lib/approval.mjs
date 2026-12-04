// The person approves a standing grant, or an agent's question before something final, with one click in a
// window on their own screen instead of typing in a terminal. The window is opened by this process; the agent
// that asked cannot answer it.
import { execFile } from 'node:child_process';
import { promisify } from 'node:util';
import { Refusal } from './core.mjs';
import {systemClock} from './time.mjs';
import {macAlert} from './mac-alert.mjs';
const run = promisify(execFile);
const WAIT_SECONDS = 600;
// Whether a window can be shown here. SIGN_IN_NO_WINDOW only ever turns windows off (tests, shared hosts);
// nothing can answer one on the person's behalf.
export function canAskOnScreen({ platform = process.platform, env = process.env } = {}) {
  if (env.SIGN_IN_NO_WINDOW) throw new Refusal('APPROVAL_WINDOW_UNAVAILABLE', 'Approval windows are turned off here; use the machine with the person’s screen');
  if (platform === 'darwin' || platform === 'linux' && (env.DISPLAY || env.WAYLAND_DISPLAY)) return true;
  throw new Refusal('APPROVAL_WINDOW_UNAVAILABLE', 'This machine has no screen for an approval window; use the machine with the person’s screen');
}
export async function approveOnScreen(title, message, { platform = process.platform, env = process.env, execute = run } = {}) {
  canAskOnScreen({ platform, env });
  if (platform === 'darwin') {
    const answer=await deliberateWindow(title,message,{accept:'Allow',decline:"Don't allow",platform,execute,clock:systemClock});
    return answer.allowed?'allow':answer.timeout?'no-answer':'no';
  }
  if (platform === 'linux' && (env.DISPLAY || env.WAYLAND_DISPLAY)) {
    try { await execute('zenity', ['--question', '--title', title, '--text', message, '--ok-label', 'Allow', '--cancel-label', "Don't allow", '--timeout', String(WAIT_SECONDS)], { timeout: (WAIT_SECONDS + 30) * 1000 }); return 'allow'; }
    catch (e) { if (e.code === 1) return 'no'; if (e.code === 5) return 'no-answer'; throw new Refusal('APPROVAL_WINDOW_FAILED', 'The approval window could not be shown; install zenity'); }
  }
  throw new Refusal('APPROVAL_WINDOW_UNAVAILABLE', 'This machine has no screen for an approval window; use the machine with the person’s screen');
}

// Wait for an idle keyboard before an editable window can take focus. Continuous input leaves the request unanswered.
async function keyboardIdle({platform,execute,clock}) {
  const deadline=clock.now()+15000;
  while(clock.now()<deadline){
    let stdout;
    try{({stdout}=await execute(platform==='darwin'?'ioreg':'xprintidle',platform==='darwin'?['-c','IOHIDSystem','-r','-d','1']:[],{timeout:Math.min(1000,deadline-clock.now())}));}
    catch{if(platform==='linux')return;throw new Refusal('APPROVAL_IDLE_UNAVAILABLE','Keyboard idle time could not be checked; no editable window was opened');}
    const match=platform==='darwin'?stdout.match(/"HIDIdleTime"\s*=\s*(\d+)/):stdout.trim().match(/^(\d+)$/);
    if(!match){if(platform==='linux')return;throw new Refusal('APPROVAL_IDLE_UNAVAILABLE','Keyboard idle time was unreadable; no editable window was opened');}
    if(Number(match[1])/(platform==='darwin'?1e6:1)>=2000)return;
    if(clock.now()<deadline)await clock.sleep(Math.min(250,deadline-clock.now()));
  }
  throw new Refusal('APPROVAL_KEYBOARD_BUSY','The keyboard stayed busy for 15 seconds; no editable window was opened. Ask again when typing is finished');
}

// Native replies carry only the person's button and optional text, never an executable answer.
async function promptWindow(title,message,{value,fields,label='Answer',accept,alternative,decline='Cancel',platform,execute,signal,seconds=WAIT_SECONDS,deliberate=true,placement,bounds}){
  try{
    if(platform==='darwin'){
      const nativeFields=fields||(value===undefined?[]:[{label,value:String(value)}]);
      const result=await macAlert(title,message,{fields:nativeFields,buttons:[...(deliberate?[{id:'allowed',label:accept}]:[]),...(alternative?[{id:'proposed',label:'Use proposed'}]:[]),{id:'cancel',label:decline}],seconds,deliberate,placement,bounds,execute,signal});
      if(result.status==='too-fast')return {allowed:true,tooFast:true};
      if(result.status==='timeout')return {allowed:false,timeout:true};
      if(result.status!=='accepted')return {allowed:false};
      if(result.choice==='proposed')return {allowed:true,proposed:true};
      return {allowed:true,value:nativeFields.length?result.values.join(' | '):'yes',...(fields?{fields:Object.fromEntries(fields.map((f,i)=>[f.label,result.values[i]]))}:{})};
    }
    const {stdout}=await execute('zenity',[value===undefined?'--question':'--entry','--title',title,'--text',message,'--ok-label',accept,'--cancel-label','Cancel','--timeout',String(WAIT_SECONDS),...(alternative?['--extra-button','Use proposed']:[]),...(value===undefined?[]:['--entry-text',String(value)])],{timeout:(WAIT_SECONDS+30)*1000});
    if(alternative&&stdout.trim()==='Use proposed')return {allowed:true,proposed:true};
    return {allowed:true,value:value===undefined?'yes':stdout.replace(/\n$/,'')};
  }catch(e){
    // Zenity's extra button returns its label on stdout with exit code 1, also used by Cancel.
    if(platform==='linux'&&alternative&&e.code===1&&e.stdout?.trim()==='Use proposed')return {allowed:true,proposed:true};
    if(platform==='linux'&&(e.code===1||e.code===5)||/User canceled|-128/.test(String(e.stderr||e.message)))return {allowed:false};
    throw new Refusal('APPROVAL_WINDOW_FAILED','The approval window could not be shown; install zenity on Linux');
  }
}

// A fast answer can be a keystroke intended for another window. Reopening restores the original proposal.
async function deliberateWindow(title,message,options){
  for(let attempt=0;attempt<3;attempt++){
    if(options.value!==undefined)await keyboardIdle(options);
    const started=options.clock.now();
    const result=await promptWindow(title,attempt?`${message}\n\nThe last answer was too quick to be deliberate. Please review and click again.`:message,options);
    if(!result.allowed||options.deliberate===false||!result.tooFast&&(options.platform==='darwin'||options.clock.now()-started>=1500))return result;
  }
  throw new Refusal('APPROVAL_TOO_FAST','The window was answered too quickly three times; nothing was approved');
}

// Edited values require a separate field-less choice, so an accidental overwrite is one click to undo.
export async function promptOnScreen(title,message,{value,fields,label,accept='Allow',platform=process.platform,env=process.env,execute=run,clock=systemClock}={}){
  canAskOnScreen({platform,env});
  if(fields&&(!Array.isArray(fields)||fields.length<1||fields.length>12||fields.some(f=>!f||typeof f.label!=='string'||!f.label.trim()||typeof f.value!=='string')||new Set(fields.map(f=>f.label)).size!==fields.length))throw new Refusal('APPROVAL_FIELDS','Use distinct labels and text proposals for editable fields');
  const options={value:value??(fields?fields.map(f=>f.value).join(' | '):undefined),fields:platform==='darwin'?fields:undefined,label,accept,platform,execute,clock};
  const result=await deliberateWindow(title,message,options);
  const unchanged=options.fields?JSON.stringify(result.fields)===JSON.stringify(Object.fromEntries(fields.map(f=>[f.label,f.value]))):result.value===String(options.value);
  if(!result.allowed||options.value===undefined||unchanged)return result;
  const proposed=options.fields?fields.map(f=>f.label+': '+f.value).join('\n'):options.value;
  const typed=options.fields?fields.map(f=>f.label+': '+result.fields[f.label]).join('\n'):result.value;
  const choice=await deliberateWindow(title,`${message}\n\nSign-in proposed:\n${proposed}\n\nYou typed:\n${typed}\n\nWhich value should be used?`,{...options,value:undefined,fields:undefined,accept:'Use typed',alternative:true});
  return choice.allowed?(choice.proposed?{allowed:true,value:String(options.value),...(options.fields?{fields:Object.fromEntries(fields.map(f=>[f.label,f.value]))}:{})}:result):choice;
}

// A step the person takes themselves (signing in): one window that waits for Done, or Cancel, for up to 20 minutes.
const DONE_SECONDS = 1200;
export async function doneOnScreen(title, message, { platform = process.platform, env = process.env, execute = run, signal, watching = false, placement = 'center', bounds } = {}) {
  canAskOnScreen({ platform, env });
  if (platform === 'darwin') {
    try {
      const result=await deliberateWindow(title,message,{accept:watching?'Cancel':'Done',platform,execute,signal,seconds:DONE_SECONDS,deliberate:!watching,placement,bounds,clock:systemClock,...(watching?{decline:'Cancel'}:{})});
      return watching?(result.timeout?'no-answer':'cancel'):result.allowed?'done':result.timeout?'no-answer':'cancel';
    }catch(e){if(signal?.aborted)return 'finished';throw e;}
  }
  if (platform === 'linux' && (env.DISPLAY || env.WAYLAND_DISPLAY)) {
    try { await execute('zenity', [...(watching ? ['--info', '--ok-label', 'Cancel'] : ['--question', '--ok-label', 'Done', '--cancel-label', 'Cancel']), '--title', title, '--text', message, '--timeout', String(DONE_SECONDS)], { timeout: (DONE_SECONDS + 30) * 1000, signal }); return watching ? 'cancel' : 'done'; }
    catch (e) { if (signal?.aborted) return 'finished'; if (e.code === 1) return 'cancel'; if (e.code === 5) return 'no-answer'; throw new Refusal('APPROVAL_WINDOW_FAILED', 'The window could not be shown; install zenity'); }
  }
  throw new Refusal('APPROVAL_WINDOW_UNAVAILABLE', 'This machine has no screen; sign in at the machine that holds the login');
}
export function askMessage({ name, why }) {
  return [`Your agent asks, using your "${name}" sign-in:`, '', String(why).replace(/\s+/g, ' ').trim().slice(0, 600), '', 'Allow it to go ahead this once?'].join('\n');
}
export function grantMessage({ name, site, action, resource, why }) {
  const doing = { fill: 'fill in and click through forms', upload: 'attach files' }[action] || action;
  return [
    why ? `Your agent asks: ${String(why).replace(/\s+/g, ' ').slice(0, 300)}` : 'Your agent asks for this.',
    '',
    `Allow agents to ${doing} on ${resource} using your "${name}" sign-in (${site})?`,
    '',
    'Before anything final, paid, legal or hard to undo, your agent asks you first. Passwords and codes stay with you.',
    'You can take this back with revoke.',
  ].join('\n');
}
export function cookiesMessage({ name, host, to }) {
  return `Allow sharing the sign-in of the login "${name}" (${host}) with a tool, as a cookie file only you can read, at:\n${to}\n\nAnyone who can read that file is signed in as you on ${host}. Your answer is remembered for this login and place.`;
}
export function carryMessage({ name, host, origins }) {
  return [`Your agent asks to carry your "${name}" sign-in to the machine ${host}.`, '', `That machine will then be signed in as you on ${origins.map(o => new URL(o).host).join(', ')}. The sign-in travels over ssh and is not kept anywhere else.`, '', 'Allow it this once?'].join('\n');
}
