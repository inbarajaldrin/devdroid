import consoleSteps from './console-steps.json' with {type:'json'};
// Personal onboarding can reveal credentials. Return only its named, non-secret setup controls.
export const consolePersonal=`(() => {const norm=s=>(s||'').replace(/\\s+/g,' ').trim().replace(/\\s*\\*$/,''),visible=e=>!!e.getClientRects().length,name=e=>norm(e.getAttribute('aria-label')||e.labels?.[0]?.textContent||e.closest('mat-form-field')?.querySelector('mat-label')?.textContent||e.getAttribute('name'));const selects=[...document.querySelectorAll('select,mat-select,[role=combobox]')].filter(visible).map(e=>{let n=name(e);const text=norm(e.closest('mat-form-field')?.innerText);if(text.includes('Select Project'))n='Select Project';if(text.includes('Application type'))n='Application type';return {name:n,selected:norm(e.selectedOptions?.[0]?.textContent||e.innerText),options:e.options?[...e.options].map(o=>norm(o.textContent)):[]};}).filter(e=>['Select Project','Application type'].includes(e.name));const input=[...document.querySelectorAll('input')].find(e=>visible(e)&&name(e)==='Name');const controls=[...document.querySelectorAll('button,a,[role=button]')].filter(visible).map(e=>({name:norm(e.getAttribute('aria-label')||e.innerText||e.textContent),role:e.tagName==='A'?'link':'button',disabled:!!e.disabled||e.getAttribute('aria-disabled')==='true'})).filter(e=>['Continue','Download JSON','Download','Download client configuration','Create OAuth client'].includes(e.name));const project=(document.body?.innerText||'').match(new RegExp(${JSON.stringify(consoleSteps.personal.newProjectPattern)}));return {onboarding:[...document.querySelectorAll('h1,h2')].some(e=>visible(e)&&norm(e.textContent)==='Personal mode onboarding'),selects,name:input?.value||'',newProjectName:project?.[1]||'',controls};})()`;
export function validPersonal(v){return !!v&&Object.keys(v).sort().join(',')==='controls,name,newProjectName,onboarding,selects'&&typeof v.onboarding==='boolean'&&['name','newProjectName'].every(k=>typeof v[k]==='string'&&v[k].length<=200)&&Array.isArray(v.selects)&&v.selects.length<=2&&v.selects.every(s=>['Select Project','Application type'].includes(s.name)&&typeof s.selected==='string'&&s.selected.length<=200&&Array.isArray(s.options)&&s.options.length<=100&&s.options.every(o=>typeof o==='string'&&o.length<=200))&&Array.isArray(v.controls)&&v.controls.length<=10&&v.controls.every(c=>['Continue','Download JSON','Download','Download client configuration','Create OAuth client'].includes(c.name)&&['button','link'].includes(c.role)&&typeof c.disabled==='boolean');}
// Project IDs may change when the person submits Personal onboarding. Never return authorization query data.
export const consolePersonalLocation=`(() => {const u=new URL(location.href);if(u.origin!=='https://console.cloud.google.com'||u.username||u.password||u.hash||[...u.searchParams.keys()].some(k=>/secret|token|password|authorization|^code$|^state$/i.test(k)))return {state:'unknown'};return {path:u.pathname,project:u.searchParams.get('project')||'',authuser:u.searchParams.get('authuser')||''};})()`;
export function validPersonalLocation(v){return v&&Object.keys(v).join(',')==='state'&&v.state==='unknown'||!!v&&Object.keys(v).sort().join(',')==='authuser,path,project'&&typeof v.path==='string'&&/^\/auth\/[a-zA-Z0-9._/-]{1,300}$/.test(v.path)&&typeof v.project==='string'&&/^[a-z][a-z0-9-]{4,28}[a-z0-9]$/.test(v.project)&&typeof v.authuser==='string'&&v.authuser.length<=255&&(v.authuser==='0'||/^[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+$/.test(v.authuser));}
// Return only the active wizard stage; hidden fields from other steps are not evidence.
export const consoleWizardStage = `(() => {const visible=e=>!!e.getClientRects().length;const has=s=>[...document.querySelectorAll(s)].some(visible);if(has('input[type=checkbox]'))return 'finish';if(has('input[aria-label="Text field for emails"]'))return 'contact';if(has('input[type=radio]'))return 'audience';if([...document.querySelectorAll('label')].some(e=>visible(e)&&e.textContent.trim()==='App name'))return 'app';return 'unknown';})()`;
// Report only whether the visible page asks for a legal agreement; never expose page text.
export const consoleLegal = `(() => {const visible=e=>!!(e.offsetWidth||e.offsetHeight||e.getClientRects().length);const controls=[...document.querySelectorAll('label,button,[role=checkbox],[role=button]')].filter(visible);return controls.some(e=>/terms of service|terms and conditions|I agree|agree and continue|accept and continue|accept terms|User Data Policy/i.test(e.textContent||e.getAttribute('aria-label')||''))?'terms-required':'ready';})()`;
// Only links next to the visible agreement are returned; destinations come from the page, not a URL catalogue.
export const consoleAgreement = `(() => {const legal=/terms of service|terms and conditions|user data policy|I agree|agree and continue|accept terms/i;const visible=e=>!!e.getClientRects().length;const links=[];for(const label of document.querySelectorAll('label,[role=checkbox],button')){if(!visible(label)||!legal.test(label.textContent||''))continue;for(const scope of [label,label.parentElement]){if(!scope||(scope.textContent||'').length>4000)continue;for(const a of scope.querySelectorAll('a[href]')){if(!visible(a))continue;const text=(a.textContent||'').replace(/\\s+/g,' ').trim();if(!/terms|policy|agreement/i.test(text))continue;try{const href=new URL(Element.prototype.getAttribute.call(a,'href'),location.href).href;if(!links.some(l=>l.href===href))links.push({label:text.slice(0,200),href});}catch{}}}}return {links:links.slice(0,8)};})()`;
export function validAgreement(value){
  return !!value&&typeof value==='object'&&Object.keys(value).length===1&&Array.isArray(value.links)&&value.links.length>0&&value.links.length<=8&&value.links.every(l=>{
    if(!l||Object.keys(l).sort().join(',')!=='href,label'||typeof l.label!=='string'||!l.label.trim()||l.label.length>200||typeof l.href!=='string'||l.href.length>2048)return false;
    try{const u=new URL(l.href);return u.protocol==='https:'&&!u.username&&!u.password&&[...u.searchParams.keys()].every(k=>!/secret|token|password|authorization|^code$|^state$/i.test(k));}catch{return false;}
  });
}
import {insist,Refusal} from '../lib/core.mjs';
import {cleanIdentity} from '../lib/identity-facts.mjs';
const outcomes=[...new Map(Object.values(consoleSteps).flatMap(s=>s.outcomes||[]).map(o=>[o.id,o])).values()];
export const consoleOutcome=`(() => {const text=(document.body?.innerText||'').slice(0,30000);if([...(document.querySelectorAll?.('button,[role=button]')||[])].some(e=>e.getClientRects().length&&(e.textContent||'').trim()==='Publish app'&&(e.disabled||e.getAttribute('aria-disabled')==='true')))return 'branding-incomplete';for(const o of ${JSON.stringify(outcomes.map(({id,pattern})=>({id,pattern})))})if(new RegExp(o.pattern,'i').test(text))return o.id;return 'ready';})()`;
export const consoleTestUsers=`(() => {return [...new Set([...document.querySelectorAll('table td,[role=cell]')].filter(e=>e.getClientRects().length).map(e=>(e.textContent||'').trim().toLowerCase()).filter(t=>/^[^\\s@<>]+@[^\\s@<>]+\\.[^\\s@<>]+$/.test(t)))];})()`;
export const oauthOutcome = `(() => {const code=new URL(location.href).searchParams.get('error');if(['admin_policy_enforced','org_internal'].includes(code))return code;const text=(document.body?.innerText||'').slice(0,6000);if(new RegExp(${JSON.stringify(consoleSteps.consent.oauthBlockedPattern)},'i').test(text))return 'test_user_required';return /admin_policy_enforced|org_internal|blocked by.*administrator/i.test(text)?'admin_policy_enforced':'pending';})()`;

export function expression(i){
  return String.raw`(async () => {
    const expectedOrigin = ${JSON.stringify(new URL(i.url).origin)};
    const href = location.href, title = document.title.toLowerCase();
    if(href==='about:blank'||document.readyState==='loading')return {state:'loading',identity:{}};
    const text = (document.body?.innerText || '').slice(0,4000).toLowerCase();
    const blocked = /verify you are human|unusual traffic|security check required|access denied/.test(text+' '+title);
    const out = location.origin !== expectedOrigin || !!document.querySelector('input[type=password]') ||
      /\/login|\/signin|\/sign-in|\/sign_in|\/auth|shibboleth|\/cas\/login|duosecurity|\/saml/.test(href.toLowerCase()) ||
      /sign in|log in|login|sign up|join now/.test(title);
    if (blocked || out) return {state:blocked?'blocked':'signed-out',identity:{}};
    // Only an active account control, never a chooser's list of identifiers.
    const attr=(el,name)=>{try{return el?el.getAttribute(name):null;}catch{return null;}};
    const controls=[...document.querySelectorAll('a[aria-label*="Google Account"], button[aria-label*="Google Account"]')];
    const names=[...new Set(controls.flatMap(el=>(attr(el,'aria-label')||'').match(/[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}/ig)||[]))];
    if(names.length!==1)return {state:'unknown',identity:{}};
    return {state:document.readyState==='loading'?'loading':'ready',identity:{name:names[0]}};
  })()`;
}
export function judge(i,observed){
  insist(i.kind==='google','IDENTITY_UNKNOWN','Unknown identity kind');
  if(typeof observed==='string'){try{observed=JSON.parse(observed);}catch{throw new Refusal('IDENTITY_UNKNOWN','Unreadable identity result');}}
  insist(observed&&['ready','loading','signed-out','blocked','unknown'].includes(observed.state),'IDENTITY_UNKNOWN','Incomplete identity result');
  insist(observed.state!=='signed-out','SIGNED_OUT','Signed out; stop and ask the user');
  insist(observed.state!=='blocked','BLOCKED','Site challenge; stop and ask the user');
  insist(observed.state==='ready','IDENTITY_LOADING','Identity page has not settled');
  const identity=googleIdentity(observed.identity),expected=i.expected||{};
  insist(expected.name,'IDENTITY_ENROLLMENT_REQUIRED','Open Google Workspace and sign in by hand first',{identity});
  insist(Object.keys(expected).every(k=>identity[k]!==undefined&&identity[k]!==''),'IDENTITY_LOADING','Identity facts are not rendered yet');
  insist(Object.entries(expected).every(([k,v])=>identity[k]===v),'IDENTITY_MISMATCH','Expected identity not proven; stop and ask the user');
  return {status:'signed-in',identity};
}
export function googleIdentity(raw){const identity=cleanIdentity(raw);return identity.name?{name:identity.name}:{};}
export function capture(i,raw){
  insist(i.kind==='google','IDENTITY_UNKNOWN','Unknown identity kind');
  insist(raw?.state==='ready',raw?.state==='signed-out'?'SIGNED_OUT':raw?.state==='blocked'?'BLOCKED':'IDENTITY_LOADING','The sign-in page is not ready');
  const identity=googleIdentity(raw.identity);insist(identity.name,'IDENTITY_LOADING','Google Workspace email is not visible yet');return identity;
}
export function enroll(raw){const identity=googleIdentity(raw);insist(identity.name,'IDENTITY_LOADING','Google Workspace email is not visible');return identity;}
export {googleIdentity as clean};
