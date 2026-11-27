// OpenCLI ships read-only "whoami" adapters for some sites, which ask the site itself who is signed in (its own
// account data, not the page's wording). The adapter for a login is found by domain in OpenCLI's own manifest.
import fs from 'node:fs';
import path from 'node:path';
import { HOME } from './core.mjs';
import { siteDomain } from './cookies.mjs';

export function adapterFor(url, manifestFile = path.join(HOME, 'opencli', 'node_modules', '@jackwener', 'opencli', 'cli-manifest.json')) {
  let manifest; try { manifest = JSON.parse(fs.readFileSync(manifestFile, 'utf8')); } catch { return null; }
  const commands = Array.isArray(manifest) ? manifest : manifest.commands || [];
  const want = siteDomain(url);
  const hit = commands.find(c => c?.name === 'whoami' && c.access === 'read' && c.browser === true && typeof c.domain === 'string' && siteDomain('https://' + c.domain) === want);
  return hit?.site || null;
}
// { loggedIn: true|false } from the adapter's answer, or null when it gives none.
export function reading(result) {
  const body = result && typeof result === 'object' && !Array.isArray(result) && 'data' in result ? result.data : result;
  const row = Array.isArray(body) ? body[0] : body;
  return typeof row?.logged_in === 'boolean' ? { loggedIn: row.logged_in } : null;
}
