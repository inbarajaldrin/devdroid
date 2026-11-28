// The person approves a standing grant, or an agent's question before something final, with one click in a
// window on their own screen instead of typing in a terminal. The window is opened by this process; the agent
// that asked cannot answer it.
import { execFile } from 'node:child_process';
import { promisify } from 'node:util';
import { Refusal } from './core.mjs';
const run = promisify(execFile);
const WAIT_SECONDS = 600;
const MAC = `on run argv
  -- Keystrokes meant for another window (Return, Escape) answer nothing here; only a click on a button does.
  set answer to display dialog (item 2 of argv) with title (item 1 of argv) buttons {"Don't allow", "Allow"} with icon caution giving up after ${WAIT_SECONDS}
  if gave up of answer then return "timeout"
  return button returned of answer
end run`;

// Whether a window can be shown here. SIGN_IN_NO_WINDOW only ever turns windows off (tests, shared hosts);
// nothing can answer one on the person's behalf.
export function canAskOnScreen({ platform = process.platform, env = process.env } = {}) {
  if (env.SIGN_IN_NO_WINDOW) throw new Refusal('APPROVAL_WINDOW_UNAVAILABLE', 'Approval windows are turned off here; the person approves in a terminal on this machine');
  if (platform === 'darwin' || platform === 'linux' && (env.DISPLAY || env.WAYLAND_DISPLAY)) return true;
  throw new Refusal('APPROVAL_WINDOW_UNAVAILABLE', 'This machine has no screen for an approval window; the person approves in a terminal on it instead');
}
export async function approveOnScreen(title, message, { platform = process.platform, env = process.env, execute = run } = {}) {
  canAskOnScreen({ platform, env });
  if (platform === 'darwin') {
    try { const { stdout } = await execute('osascript', ['-e', MAC, title, message], { timeout: (WAIT_SECONDS + 30) * 1000 }); const button = stdout.trim(); return button === 'Allow' ? 'allow' : button === "Don't allow" ? 'no' : 'no-answer'; }
    catch (e) { if (/User canceled|-128/.test(String(e.stderr || e.message))) return 'no'; throw new Refusal('APPROVAL_WINDOW_FAILED', 'The approval window could not be shown on this machine'); }
  }
  if (platform === 'linux' && (env.DISPLAY || env.WAYLAND_DISPLAY)) {
    try { await execute('zenity', ['--question', '--title', title, '--text', message, '--ok-label', 'Allow', '--cancel-label', "Don't allow", '--timeout', String(WAIT_SECONDS)], { timeout: (WAIT_SECONDS + 30) * 1000 }); return 'allow'; }
    catch (e) { if (e.code === 1) return 'no'; if (e.code === 5) return 'no-answer'; throw new Refusal('APPROVAL_WINDOW_FAILED', 'The approval window could not be shown; install zenity or approve in a terminal'); }
  }
  throw new Refusal('APPROVAL_WINDOW_UNAVAILABLE', 'This machine has no screen for an approval window; the person approves in a terminal on it instead');
}

// Editable facts and the permission to use them are answered in the same window.
export async function promptOnScreen(title, message, { value, accept = 'Allow', platform = process.platform, env = process.env, execute = run } = {}) {
  canAskOnScreen({platform, env});
  try {
    if(platform === 'darwin') {
      const script = `on run argv
  set answer to display dialog (item 2 of argv) with title (item 1 of argv) ${value === undefined ? '' : 'default answer (item 4 of argv)'} buttons {"Cancel", item 3 of argv} cancel button "Cancel" giving up after ${WAIT_SECONDS}
  if gave up of answer then return "timeout"
  return "allowed"${value === undefined ? '' : ' & linefeed & text returned of answer'}
end run`;
      const {stdout} = await execute('osascript', ['-e', script, title, message, accept, ...(value === undefined ? [] : [String(value)])], {timeout:(WAIT_SECONDS+30)*1000});
      const result = stdout.replace(/\r\n/g, '\n').replace(/\n$/, '');
      return result === 'allowed' || result.startsWith('allowed\n') ? {allowed:true, value:value === undefined ? 'yes' : result.slice(8)} : {allowed:false};
    }
    const {stdout} = await execute('zenity', [value === undefined ? '--question' : '--entry', '--title', title, '--text', message, '--ok-label', accept, '--cancel-label', 'Cancel', '--timeout', String(WAIT_SECONDS), ...(value === undefined ? [] : ['--entry-text', String(value)])], {timeout:(WAIT_SECONDS+30)*1000});
    return {allowed:true, value:value === undefined ? 'yes' : stdout.replace(/\n$/, '')};
  } catch(e) {
    if(e.code === 1 || e.code === 5 || /User canceled|-128/.test(String(e.stderr || e.message))) return {allowed:false};
    throw new Refusal('APPROVAL_WINDOW_FAILED', 'The approval window could not be shown; install zenity on Linux');
  }
}

// A step the person takes themselves (signing in): one window that waits for Done, or Cancel, for up to 20 minutes.
const DONE_SECONDS = 1200;
const MAC_DONE = `on run argv
  set answer to display dialog (item 2 of argv) with title (item 1 of argv) buttons {"Cancel", "Done"} default button "Done" giving up after ${DONE_SECONDS}
  if gave up of answer then return "timeout"
  return button returned of answer
end run`;
// While sign-in watches for the sign-in itself, there is nothing for the person to confirm: only Cancel is offered.
const MAC_WAIT = `on run argv
  set answer to display dialog (item 2 of argv) with title (item 1 of argv) buttons {"Cancel"} default button "Cancel" giving up after ${DONE_SECONDS}
  if gave up of answer then return "timeout"
  return button returned of answer
end run`;
export async function doneOnScreen(title, message, { platform = process.platform, env = process.env, execute = run, signal, watching = false } = {}) {
  canAskOnScreen({ platform, env });
  if (platform === 'darwin') {
    try { const { stdout } = await execute('osascript', ['-e', watching ? MAC_WAIT : MAC_DONE, title, message], { timeout: (DONE_SECONDS + 30) * 1000, signal }); const b = stdout.trim(); return b === 'Done' ? 'done' : b === 'timeout' ? 'no-answer' : 'cancel'; }
    catch (e) { if (signal?.aborted) return 'finished'; if (/User canceled|-128/.test(String(e.stderr || e.message))) return 'cancel'; throw new Refusal('APPROVAL_WINDOW_FAILED', 'The window could not be shown on this machine'); }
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
