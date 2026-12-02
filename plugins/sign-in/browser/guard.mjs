// Boundaries enforced inside the page, whatever the agent's command or script does.
// mode 'read': nothing on the page may be clicked, submitted, typed or set (no grant for this part of the site).
// mode 'fill': the person's grant covers this part of the site; agents decide when to ask the person first.
// In every mode, password and code fields are the person's: nothing types into or sets them, and while an
// agent's script runs it cannot read them or the page's cookies. Between agent commands the guard is idle.

function install() {
  const K = '__signInGuard', g = window[K] || (window[K] = { blocked: [], mode: 'idle' });
  if (g.installed) return;
  g.installed = true;
  const secret = el => el && el.tagName === 'INPUT' && (el.type === 'password' || el.autocomplete === 'one-time-code');
  const block = what => { g.blocked.push(what); };
  const stop = (e, what) => { e.preventDefault(); e.stopImmediatePropagation(); block(what); };
  document.addEventListener('click', e => { if (g.mode === 'read') stop(e, 'clicking (needs the person\'s grant for this part of the site)'); }, true);
  document.addEventListener('submit', e => { if (g.mode === 'read') stop(e, 'submitting a form (needs the person\'s grant)'); }, true);
  for (const type of ['beforeinput', 'input', 'change']) document.addEventListener(type, e => {
    const t = e.target;
    if (g.mode === 'read') { if (type === 'beforeinput') stop(e, 'typing (needs the person\'s grant)'); return; }
    if (g.mode === 'fill' && secret(t)) { if (type === 'beforeinput') e.preventDefault(); if (t.value) t.value = ''; block('a password or code field'); }
  }, true);
  const proto = HTMLInputElement.prototype, value = Object.getOwnPropertyDescriptor(proto, 'value'), checked = Object.getOwnPropertyDescriptor(proto, 'checked');
  Object.defineProperty(proto, 'value', { ...value,
    get() { if (g.running && secret(this)) return ''; return value.get.call(this); },
    set(v) { if (g.mode === 'restore' || g.mode === 'idle') return value.set.call(this, v); if (g.mode === 'read' && this.type !== 'hidden') { block('setting a field (needs the person\'s grant)'); return; } if (secret(this) && v) { block('a password or code field'); return; } return value.set.call(this, v); } });
  Object.defineProperty(proto, 'checked', { ...checked, set(v) { if (g.mode === 'read') { block('ticking a box (needs the person\'s grant)'); return; } return checked.set.call(this, v); } });
  const area = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value');
  Object.defineProperty(HTMLTextAreaElement.prototype, 'value', { ...area, set(v) { if (g.mode === 'read') { block('setting a field (needs the person\'s grant)'); return; } return area.set.call(this, v); } });
  const submit = HTMLFormElement.prototype.submit, request = HTMLFormElement.prototype.requestSubmit;
  HTMLFormElement.prototype.submit = function () { if (g.mode === 'read') return block('submitting a form (needs the person\'s grant)'); return submit.call(this); };
  HTMLFormElement.prototype.requestSubmit = function (s) { if (g.mode === 'read') return block('submitting a form (needs the person\'s grant)'); return request.call(this, s); };
  const cookie = Object.getOwnPropertyDescriptor(Document.prototype, 'cookie');
  Object.defineProperty(Document.prototype, 'cookie', { ...cookie, get() { if (g.running) return ''; return cookie.get.call(this); } });
  // Page scripts need the same grant for request writes as for field and form writes.
  const canSend=method=>!g.running||g.mode!=='read'||['GET','HEAD','OPTIONS'].includes(String(method||'GET').toUpperCase());
  const fetch=window.fetch;
  window.fetch=function(input,init){if(!canSend(init?.method||(input instanceof Request?input.method:'GET'))){block('a request write (needs the person\'s grant)');return Promise.reject(new Error('Request write needs a grant'));}return fetch.call(this,input,init);};
  const xhrOpen=XMLHttpRequest.prototype.open,xhrSend=XMLHttpRequest.prototype.send,methods=new WeakMap();
  XMLHttpRequest.prototype.open=function(method,...args){methods.set(this,method);return xhrOpen.call(this,method,...args);};
  XMLHttpRequest.prototype.send=function(...args){if(!canSend(methods.get(this))){block('a request write (needs the person\'s grant)');throw new Error('Request write needs a grant');}return xhrSend.apply(this,args);};
  const beacon=navigator.sendBeacon;
  if(beacon)navigator.sendBeacon=function(...args){if(!canSend('POST')){block('a beacon write (needs the person\'s grant)');return false;}return beacon.apply(this,args);};
  const socket=WebSocket.prototype.send;
  WebSocket.prototype.send=function(...args){if(!canSend('POST')){block('a socket write (needs the person\'s grant)');throw new Error('Socket write needs a grant');}return socket.apply(this,args);};
}

// Whatever route a script takes (even a setter borrowed from another frame), password and code fields are
// compared before and after, and any change is undone and reported.
function snapshot() {
  const g = window.__signInGuard, value = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value');
  g.watched = [...document.querySelectorAll('input')].filter(el => el.type === 'password' || el.autocomplete === 'one-time-code').map(el => ({ el, value: value.get.call(el) }));
}
function verify() {
  const g = window.__signInGuard; if (!g) return [];
  g.running = false;
  const value = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value');
  for (const w of g.watched || []) {
    if (!w.el.isConnected || value.get.call(w.el) === w.value) continue;
    g.blocked.push('a password or code field (undone)'); g.mode = 'restore'; value.set.call(w.el, w.value);
  }
  g.mode = 'idle';
  return g.blocked;
}
export function arm(mode) {
  return `(()=>{(${install.toString()})();const g=window.__signInGuard;g.mode=${JSON.stringify(mode)};g.blocked=[];(${snapshot.toString()})();return true;})()`;
}
export const report = `JSON.stringify((${verify.toString()})())`;
export function runScript(code, mode) {
  return `(async()=>{${arm(mode)};const g=window.__signInGuard;let result=null,error=null;g.running=true;try{result=await (async()=>{\n${code}\n})();}catch(e){error=String(e&&e.message||e).slice(0,500);}finally{g.running=false;}const blocked=(${verify.toString()})();let out;try{out=JSON.stringify({result:result===undefined?null:result,error,blocked});}catch{out=JSON.stringify({result:String(result),error,blocked});}return out;})()`;
}
