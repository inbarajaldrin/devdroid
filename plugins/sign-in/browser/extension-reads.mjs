// Reference: OpenCLI extension 1.0.26, dist/background.js (https://github.com/jackwener/OpenCLI, Apache-2.0)
//
// The browser tool reads page elements with el.getAttribute(). A page may put its own getAttribute on an element
// (a sandboxed link does), and when that one throws, every read of the whole page fails. So the installed
// extension runs each page script with attribute reads going to the browser's own getAttribute instead.
// The change is applied once to the verified download, at setup or upgrade, and the result is what gets hashed.
import fs from 'node:fs';
import path from 'node:path';
import { Refusal } from '../lib/core.mjs';

const MARK = '/* devdroid: page scripts read attributes with the browser\'s own getAttribute */';
const KEY = 'devdroid.getAttribute';
// Runs in the page before each script: a symbol-keyed method, invisible to the page's own code, in this window
// and in every same-origin frame the script may reach.
const PRELUDE = `(()=>{const k=Symbol.for(${JSON.stringify(KEY)});const own=w=>{try{const E=w.Element,O=w.Object;if(!E||O.prototype.hasOwnProperty.call(O.prototype,k))return;const read=E.prototype.getAttribute;O.defineProperty(O.prototype,k,{configurable:true,value:function(n){try{return read.call(this,n);}catch(e){return this.getAttribute(n);}}});}catch{}};own(window);try{for(let i=0;i<window.frames.length;i++)own(window.frames[i]);}catch{}})();\n`;
const CALL = `[Symbol.for(${JSON.stringify(KEY)})]`;
export const HELPER = `${MARK}
function devdroidReads(expression) {
  if (typeof expression !== "string" || !expression.includes("getAttribute")) return expression;
  return ${JSON.stringify(PRELUDE)} + expression.replace(/(\\?\\.|\\.)getAttribute(\\?\\.)?\\(/g, (m, dot, optional) => (dot === "?." ? "?." : "") + ${JSON.stringify(CALL)} + (optional || "") + "(");
}
`;
// Both functions that run the tool's page scripts start here; everything else in the file runs fixed expressions.
const ENTRIES = [
  'async function evaluate(tabId, expression, aggressiveRetry = false, timeoutMs = CDP_COMMAND_TIMEOUT_MS) {',
  'async function evaluateInFrame(tabId, expression, frameId, aggressiveRetry = false, timeoutMs = CDP_COMMAND_TIMEOUT_MS) {',
];
const file = dir => path.join(dir, 'dist', 'background.js');
export const readsPatched = dir => fs.readFileSync(file(dir), 'utf8').includes(MARK);

export function patchSource(source) {
  if (source.includes(MARK)) return source;
  let out = source;
  for (const entry of ENTRIES) {
    if (out.split(entry).length !== 2) throw new Refusal('EXTENSION_PATCH', 'The pinned extension changed shape; update browser/extension-reads.mjs for it');
    out = out.replace(entry, `${entry}\n  expression = devdroidReads(expression);`);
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
