import { realpathSync } from 'node:fs';
import path from 'node:path';
import {spawn} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import {ROOT,read,locations,settings as loadSettings,installedVersion,marketplaceSource} from './common.mjs';

// Runs before the session opens, so it only reads the saved result of the last check:
// the person sees a hook's systemMessage only when the hook is synchronous. The network
// check runs detached with no output and its result is shown at a later session start.
export function savedNotice({env=process.env,installed=installedVersion(),config=loadSettings(env),cache=locations(env).cache}={}) {
  if(config.checkUpdates===false||/^(1|true|yes)$/i.test(env.DEVDROID_NO_UPDATE_CHECK||''))return null;
  const repo=config.source||marketplaceSource(env).repo;
  const key=JSON.stringify([repo,config.channel||'stable',config.ref||'',installed]);
  const saved=read(path.join(cache,'update.json'),{});
  if(saved.key!==key||!saved.result?.update_available)return null;
  const command=env.PLUGIN_ROOT||env.CODEX_THREAD_ID?'$devdroid:update':'/devdroid:update';
  return `devdroid v${saved.result.latest} is available (you have v${installed}). Run ${command}`;
}

if(process.argv[1]&&realpathSync(fileURLToPath(import.meta.url))===realpathSync(path.resolve(process.argv[1]))){
try {
  const notice=savedNotice();
  if(notice)console.log(JSON.stringify({systemMessage:notice}));
} catch {/* Update hints never prevent a session from opening. */}
try {
  spawn(process.execPath,[path.join(ROOT,'scripts/check.mjs')],{detached:true,stdio:'ignore',windowsHide:true}).unref();
} catch {/* An unavailable check stays silent. */}
}
