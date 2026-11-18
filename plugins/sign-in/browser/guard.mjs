// Boundaries enforced inside the page, whatever the agent's command or script does.
// mode 'read': nothing on the page may be clicked, submitted, typed or set (no grant for this part of the site).
// mode 'fill': the person's grant covers this part of the site; final and legal actions, agreement or license
// choices and password or code fields still stay with the person.
export const PERSON_ONLY = /\b(?:submit|publish|post|send|pay|purchase|buy|order|checkout|confirm|delete|remove|withdraw|replace|cancel (?:submission|order|account)|sign ?out|log ?out|i agree|agree|accept|terms|consent|certify|licen[cs]e)\b/i;

function install(personOnly) {
  const K = '__signInGuard', g = window[K] || (window[K] = { blocked: [], mode: 'read' });
  if (g.installed) return;
  g.installed = true;
  const re = new RegExp(personOnly, 'i'), norm = v => String(v || '').replace(/\s+/g, ' ').trim();
  const labelOf = el => [...(el.labels || [])].map(l => l.innerText).join(' ');
  const nameOf = el => norm([el.getAttribute?.('aria-label'), labelOf(el), el.getAttribute?.('title'), el.tagName === 'INPUT' && ['submit', 'button', 'image'].includes(el.type) ? el.value : '', el.innerText, el.getAttribute?.('alt')].filter(Boolean).join(' ')).slice(0, 120);
  const isInput = el => el && el.tagName === 'INPUT';
  const secret = el => isInput(el) && (el.type === 'password' || el.autocomplete === 'one-time-code');
  const choice = el => isInput(el) && ['checkbox', 'radio'].includes(el.type);
  const legal = el => choice(el) && re.test(nameOf(el) + ' ' + labelOf(el));
  const final = el => { const c = el?.closest?.('button,a,input[type=submit],input[type=button],input[type=image],[role=button]'); return c && re.test(nameOf(c)) ? c : null; };
  const block = what => { g.blocked.push(what); };
  const stop = (e, what) => { e.preventDefault(); e.stopImmediatePropagation(); block(what); };
  document.addEventListener('click', e => {
    if (g.mode === 'read') return stop(e, 'clicking (needs the person\'s grant for this part of the site)');
    // The person can let one named control through (allowOnce), after approving that exact click on their screen.
    const f = final(e.target); if (f && g.allowOnce && nameOf(f) === g.allowOnce) { g.allowOnce = null; return; }
    if (f) return stop(e, 'a final or legal action "' + nameOf(f) + '"');
    const target = e.target?.closest?.('label')?.control || e.target;
    if (legal(target)) stop(e, 'an agreement or license choice "' + nameOf(target) + '"');
  }, true);
  document.addEventListener('submit', e => {
    if (g.mode === 'read') return stop(e, 'submitting a form (needs the person\'s grant)');
    if (e.submitter && re.test(nameOf(e.submitter))) { if (g.allowedSubmit === nameOf(e.submitter)) { g.allowedSubmit = null; return; } stop(e, 'a final submit "' + nameOf(e.submitter) + '"'); }
  }, true);
  for (const type of ['beforeinput', 'input', 'change']) document.addEventListener(type, e => {
    const t = e.target;
    if (g.mode === 'read') { if (type === 'beforeinput') stop(e, 'typing (needs the person\'s grant)'); return; }
    if (secret(t)) { if (type === 'beforeinput') e.preventDefault(); if (t.value) t.value = ''; block('a password or code field'); }
    if (legal(t) && t.checked && type !== 'beforeinput') { t.checked = false; block('an agreement or license choice "' + nameOf(t) + '"'); }
  }, true);
  const proto = HTMLInputElement.prototype, value = Object.getOwnPropertyDescriptor(proto, 'value'), checked = Object.getOwnPropertyDescriptor(proto, 'checked');
  Object.defineProperty(proto, 'value', { ...value, set(v) { if (g.mode === 'restore') return value.set.call(this, v); if (g.mode === 'read' && !['hidden'].includes(this.type)) { block('setting a field (needs the person\'s grant)'); return; } if (secret(this) && v) { block('a password or code field'); return; } return value.set.call(this, v); } });
  Object.defineProperty(proto, 'checked', { ...checked, set(v) { if (g.mode === 'restore') return checked.set.call(this, v); if (g.mode === 'read') { block('ticking a box (needs the person\'s grant)'); return; } if (v && legal(this) && !checked.get.call(this)) { block('an agreement or license choice "' + nameOf(this) + '"'); return; } return checked.set.call(this, v); } });
  const area = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value');
  Object.defineProperty(HTMLTextAreaElement.prototype, 'value', { ...area, set(v) { if (g.mode === 'read') { block('setting a field (needs the person\'s grant)'); return; } return area.set.call(this, v); } });
  const submit = HTMLFormElement.prototype.submit, request = HTMLFormElement.prototype.requestSubmit;
  const onlyFinal = form => { const b = [...form.querySelectorAll('button[type=submit],button:not([type]),input[type=submit],input[type=image]')]; return b.length && b.every(x => re.test(nameOf(x))) ? nameOf(b[0]) : ''; };
  HTMLFormElement.prototype.submit = function () { if (g.mode === 'read') return block('submitting a form (needs the person\'s grant)'); const f = onlyFinal(this); if (f) return block('a final submit "' + f + '"'); return submit.call(this); };
  HTMLFormElement.prototype.requestSubmit = function (s) { if (g.mode === 'read') return block('submitting a form (needs the person\'s grant)'); const f = s ? (re.test(nameOf(s)) ? nameOf(s) : '') : onlyFinal(this); if (f) return block('a final submit "' + f + '"'); return request.call(this, s); };
}

// Whatever route a script takes (even a setter borrowed from another frame), password, code and agreement
// fields are compared before and after, and any change is undone and reported.
function snapshot(personOnly) {
  const re = new RegExp(personOnly, 'i'), g = window.__signInGuard;
  const labelOf = el => [...(el.labels || [])].map(l => l.innerText).join(' ') + ' ' + (el.getAttribute('aria-label') || '');
  g.watched = [...document.querySelectorAll('input')].filter(el => el.type === 'password' || el.autocomplete === 'one-time-code' || ['checkbox', 'radio'].includes(el.type) && re.test(labelOf(el))).map(el => ({ el, value: el.value, checked: el.checked, label: labelOf(el).replace(/\s+/g, ' ').trim().slice(0, 80) }));
}
function verify() {
  const g = window.__signInGuard; if (!g) return [];
  const value = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value');
  for (const w of g.watched || []) {
    if (!w.el.isConnected) continue;
    if (w.el.checked !== w.checked && w.el.checked) { g.blocked.push('an agreement or license choice "' + w.label + '" (undone)'); const was = g.mode; g.mode = 'restore'; try { w.el.checked = w.checked; } finally { g.mode = was; } }
    if (w.el.value !== w.value && (w.el.type === 'password' || w.el.autocomplete === 'one-time-code')) { g.blocked.push('a password or code field (undone)'); const was = g.mode; g.mode = 'restore'; try { value.set.call(w.el, w.value); } finally { g.mode = was; } }
  }
  return g.blocked;
}
export function arm(mode, allowOnce = null) {
  return `(()=>{(${install.toString()})(${JSON.stringify(PERSON_ONLY.source)});const g=window.__signInGuard;g.mode=${JSON.stringify(mode)};g.blocked=[];g.allowOnce=${JSON.stringify(allowOnce)};g.allowedSubmit=${JSON.stringify(allowOnce)};(${snapshot.toString()})(${JSON.stringify(PERSON_ONLY.source)});return true;})()`;
}
export const report = `JSON.stringify((${verify.toString()})())`;
export function runScript(code, mode) {
  return `(async()=>{${arm(mode)};const g=window.__signInGuard;let result=null,error=null;try{result=await (async()=>{\n${code}\n})();}catch(e){error=String(e&&e.message||e).slice(0,500);}const blocked=(${verify.toString()})();let out;try{out=JSON.stringify({result:result===undefined?null:result,error,blocked});}catch{out=JSON.stringify({result:String(result),error,blocked});}return out;})()`;
}
