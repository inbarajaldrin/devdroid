// OpenCLI ships read-only "whoami" adapters for some sites, which ask the site itself who is signed in (its own
// account data, not the page's wording). Resolve effective commands, including user and plugin overrides.
import { siteDomain } from './cookies.mjs';
import {accountsPath,load} from './accounts.mjs';

export async function adapterFor(url, registry) {
  registry ||= await (await import('./adapters.mjs')).discover();
  const commands = [...registry.values()];
  const want = siteDomain(url);
  const hit = commands.find(c => c?.name === 'whoami' && c.access === 'read' && c.browser === true && typeof c.domain === 'string' && siteDomain('https://' + c.domain) === want);
  return hit?.site || null;
}
export async function probe(a,i,contextId){
  const site=await adapterFor(i.url);if(!site)return null;
  const file=accountsPath(),entry=Object.entries(load(file).accounts).find(([,account])=>account.bridge.profileDir===a.bridge.profileDir);
  if(!entry)return null;
  const [name]=entry,key=Object.entries(a.sites).find(([,s])=>s.identity?.url===i.url)?.[0];
  if(!key)return null;
  const result=await (await import('./adapters.mjs')).runAdapter(file,name,a,key,[site,'whoami'],{contextId});
  return reading(result);
}
// { loggedIn: true|false } from the adapter's answer, or null when it gives none.
export function reading(result) {
  const body = result && typeof result === 'object' && !Array.isArray(result) && 'data' in result ? result.data : result;
  const row = Array.isArray(body) ? body[0] : body;
  return typeof row?.logged_in === 'boolean' ? { loggedIn: row.logged_in } : null;
}
