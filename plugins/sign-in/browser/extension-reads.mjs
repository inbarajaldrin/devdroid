// Reference: OpenCLI extension 1.0.27, dist/background.js (https://github.com/jackwener/OpenCLI, Apache-2.0)
//
// The browser tool reads page elements with el.getAttribute(). A page may put its own getAttribute on an element
// (a sandboxed link does), and when that one throws, every read of the whole page fails. So the installed
// extension runs each page script with attribute reads going to the browser's own getAttribute instead.
// The tool also sends a "stealth" script with every page it opens, which disguises the automated browser from the
// site's own checks. Sign-in never hides that a tool is driving, and the script breaks sandboxed frames (the page’s
// console then never loads its data and every save fails), so the extension leaves it out and runs the rest.
// The change is applied once to the verified download, at setup or upgrade, and the result is what gets hashed.
import fs from 'node:fs';
import path from 'node:path';
import { Refusal } from '../lib/core.mjs';

const MARK = '/* devdroid: page scripts read element attributes with the browser\'s own functions and run without stealth */';
// What a page may override on one element and the tool reads: a method, and two properties. Each read goes to
// the browser's own function under a symbol the page's code never uses; an assignment is left alone, and so is
// location.href, which is not an element's.
const METHODS = ['getAttribute'], PROPERTIES = { attributes: ['Element'], href: ['HTMLAnchorElement', 'HTMLAreaElement', 'HTMLLinkElement', 'HTMLBaseElement'] };
const key = name => `devdroid.${name}`, VERSION = 4;
// The worker is an ES module: its lease map is private to that module. Expose only a checked transfer,
// alongside the existing page-script patch, rather than editing persisted storage behind the worker's back.
export const HANDOFF = `globalThis.devdroidHandoffAdapter = async ({from,to,contextId,origin}) => withLeaseMutation(async()=>{
  if(currentContextId!==contextId)return {transferred:false};
  const sourceKey=getLeaseKey(from,'adapter'),destinationKey=getLeaseKey(to,'browser');
  const source=automationSessions.get(sourceKey);
  if(!source?.owned||automationSessions.has(destinationKey))return {transferred:false};
  const tab=await chrome.tabs.get(source.preferredTabId).catch(()=>null);
  if(!tab||new URL(tab.url).origin!==origin)return {transferred:false};
  automationSessions.delete(sourceKey);scheduleIdleAlarm(sourceKey,IDLE_TIMEOUT_NONE);sessionOverrides.delete(sourceKey);
  automationSessions.set(destinationKey,makeSession(destinationKey,{...source,session:to,surface:'browser'}));
  resetWindowIdleTimer(destinationKey);
  await persistRuntimeState();return {transferred:true};
});\n`;
// Runs in the page before each script, in this window and in every same-origin frame the script may reach.
const PRELUDE = `(()=>{const own=w=>{try{const O=w.Object,P=O.prototype;${METHODS.map(m => `{const k=Symbol.for(${JSON.stringify(key(m))});if(w.Element&&!O.prototype.hasOwnProperty.call(P,k)){const f=w.Element.prototype.${m};O.defineProperty(P,k,{configurable:true,value:function(...a){try{return f.apply(this,a);}catch(e){return this.${m}(...a);}}});}}`).join('')}${Object.entries(PROPERTIES).map(([p, owners]) => `{const k=Symbol.for(${JSON.stringify(key(p))});if(!O.prototype.hasOwnProperty.call(P,k)){const g=${JSON.stringify(owners)}.map(c=>w[c]&&O.getOwnPropertyDescriptor(w[c].prototype,${JSON.stringify(p)})).filter(d=>d&&d.get).map(d=>d.get);O.defineProperty(P,k,{configurable:true,get(){for(const f of g){try{return f.call(this);}catch{}}return this.${p};}});}}`).join('')}}catch{}};own(window);try{for(let i=0;i<window.frames.length;i++)own(window.frames[i]);}catch{}})();\n`;
const CALL = name => `[Symbol.for(${JSON.stringify(key(name))})]`;
const NAMES = [...METHODS, ...Object.keys(PROPERTIES)];
// The stealth script is recognised by its once-only guard and replaced by the value it returns when skipped.
const STEALTH_GUARD = "const _gKey = '__lsn'";
export const HELPER = `${MARK}
function devdroidPlain(expression) {
  if (typeof expression !== "string") return expression;
  for (let at = expression.indexOf(${JSON.stringify(STEALTH_GUARD)}); at >= 0; at = expression.indexOf(${JSON.stringify(STEALTH_GUARD)})) {
    const start = expression.lastIndexOf("(() => {", at), done = expression.indexOf("return 'applied';", at), end = done < 0 ? -1 : expression.indexOf("})()", done);
    if (start < 0 || end < 0) return expression;
    expression = expression.slice(0, start) + "'skipped'" + expression.slice(end + 4);
  }
  return expression;
}
function devdroidReads(expression) {
  if (typeof expression !== "string" || !/${NAMES.join('|')}/.test(expression)) return expression;
  return ${JSON.stringify(PRELUDE)} + expression
    .replace(/(\\?\\.|\\.)(${METHODS.join('|')})(\\?\\.)?\\(/g, (m, dot, name, optional) => (dot === "?." ? "?." : "") + '[Symbol.for("devdroid.' + name + '")]' + (optional || "") + "(")
    .replace(/(?<!\\blocation)(\\?\\.|\\.)(${Object.keys(PROPERTIES).join('|')})\\b(?!\\s*(?:[-+*\\/%&|^]|\\*\\*|<<|>>>?|&&|\\|\\||\\?\\?)?=(?!=))/g, (m, dot, name) => (dot === "?." ? "?." : "") + '[Symbol.for("devdroid.' + name + '")]');
}
${HANDOFF}globalThis.devdroidReadsVersion = ${VERSION};
/* devdroid: end */
`;
// Both functions that run the tool's page scripts start here; everything else in the file runs fixed expressions.
const ENTRIES = [
  'async function evaluate(tabId, expression, aggressiveRetry = false, timeoutMs = CDP_COMMAND_TIMEOUT_MS) {',
  'async function evaluateInFrame(tabId, expression, frameId, aggressiveRetry = false, timeoutMs = CDP_COMMAND_TIMEOUT_MS) {',
];
const file = dir => path.join(dir, 'dist', 'background.js');
export const readsPatched = dir => readsVersion(dir)===VERSION;
// The version of this change a folder on disk carries, or null for a folder without it.
export function readsVersion(dir) {
  try { const m = fs.readFileSync(file(dir), 'utf8').match(/globalThis\.devdroidReadsVersion = (\d+);/); return m ? Number(m[1]) : null; } catch { return null; }
}

// An earlier version of this change is taken out first, so the file only ever carries the current one.
function original(source) {
  if (!source.startsWith('/* devdroid:')) return source;
  const end = source.indexOf('/* devdroid: end */\n'), first = source.indexOf('\n}\n');
  const body = end >= 0 ? source.slice(end + '/* devdroid: end */\n'.length) : source.slice(first + 3);
  return body.replace(/\n  expression = devdroid[^\n]*;/g, '');
}
export function patchSource(source) {
  if (source.includes(`globalThis.devdroidReadsVersion = ${VERSION};`)) return source;
  let out = original(source);
  for (const entry of ENTRIES) {
    if (out.split(entry).length !== 2) throw new Refusal('EXTENSION_PATCH', 'The pinned extension changed shape; update browser/extension-reads.mjs for it');
    out = out.replace(entry, `${entry}\n  expression = devdroidReads(devdroidPlain(expression));`);
  }
  return `${HELPER}${out}`;
}
// True when the folder was changed, false when it already carried the change.
export function patchExtension(dir) {
  const source = fs.readFileSync(file(dir), 'utf8'), patched = patchSource(source);
  if (patched === source) return false;
  fs.writeFileSync(file(dir), patched);
  return true;
}
