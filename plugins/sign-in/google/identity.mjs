// Return only the active wizard stage; hidden fields from other steps are not evidence.
export const consoleWizardStage = `(() => {const visible=e=>!!e.getClientRects().length;const has=s=>[...document.querySelectorAll(s)].some(visible);if(has('input[type=checkbox]'))return 'finish';if(has('input[aria-label="Text field for emails"]'))return 'contact';if(has('input[type=radio]'))return 'audience';if([...document.querySelectorAll('label')].some(e=>visible(e)&&e.textContent.trim()==='App name'))return 'app';return 'unknown';})()`;
// Report only whether the visible page asks for a legal agreement; never expose page text.
export const consoleLegal = `(() => {const visible=e=>!!(e.offsetWidth||e.offsetHeight||e.getClientRects().length);const controls=[...document.querySelectorAll('label,button,[role=checkbox],[role=button]')].filter(visible);return controls.some(e=>/terms of service|terms and conditions|I agree|agree and continue|accept and continue|accept terms|User Data Policy/i.test(e.textContent||e.getAttribute('aria-label')||''))?'terms-required':'ready';})()`;
import {insist,Refusal} from '../lib/core.mjs';
import {cleanIdentity} from '../lib/identity-facts.mjs';
export const oauthOutcome = `(() => {const code=new URL(location.href).searchParams.get('error');if(['admin_policy_enforced','org_internal'].includes(code))return code;const text=(document.body?.innerText||'').slice(0,6000);return /admin_policy_enforced|org_internal|blocked by.*administrator/i.test(text)?'admin_policy_enforced':'pending';})()`;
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
