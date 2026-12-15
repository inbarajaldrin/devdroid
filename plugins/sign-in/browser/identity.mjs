// Authentication checks only. No form interaction or site-task automation.
import extension from '../extensions.mjs';
import {authInput} from './auth-input.mjs';
export {identityFields} from '../lib/identity-facts.mjs';
export const kinds = new Set(['generic',...Object.keys(extension.identities)]);
export const identityAssurance = i => i?.kind==='generic' ? {assurance:'generic-lower',personalIdentityVerified:false} : {};
// Without expectedConfirmed, a checkUrl marks a review-enrolled label: only review enrollment records one.
export const reviewedIdentity = i => i?.kind==='generic' && (i.expectedConfirmed ?? !!i.checkUrl);
export const confirmedMarker = i => reviewedIdentity(i) ? i.expected?.marker : undefined;
export const validMarker = value => typeof value==='string' && value===value.trim() && value.length>0 && value.length<=200 && !/[\x00-\x1f\x7f]/.test(value) && !/^(?:menu|settings|home|log ?out|sign out|log ?in|sign in|sign up(?: to .+)?|create account|join(?: now)?|register)$/i.test(value);

// Fixed page and navigation observations only: no forms, storage, requests or site selectors.
function genericPage(origin, marker, authInput, confirmed=false, signInPath='', checkPath='') {
  const empty=(state,reason)=>({state,identity:{},...(reason?{reason}:{})}), normal=value=>(value||'').replace(/\s+/g,' ').trim();
  // Some pages hand out elements that throw when read (a sandboxed link); such an element is simply skipped.
  const attr=(el,name)=>{try{return el?el.getAttribute(name):null;}catch{return null;}};
  if(location.href==='about:blank'||document.readyState==='loading')return empty('loading');
  if(confirmed&&!['https:','http:'].includes(location.protocol))return empty('unknown','browser error or unsupported page');
  if(location.origin!==origin)return empty(confirmed?'signed-out':'unknown','left the site: '+location.origin);
  if(confirmed){
    const status=performance.getEntriesByType('navigation')[0]?.responseStatus;
    if(!(status>=200&&status<300))return empty('unknown','check page did not return a successful response');
    if(location.pathname!==checkPath&&((signInPath&&signInPath!=='/'&&location.pathname===signInPath)||/\/(?:log-?in|sign[-_]?in|auth|sso|saml|challenge|checkpoint|mfa|verify)(?:[/.]|$)/i.test(location.pathname)))return empty('signed-out','sign-in or challenge path');
  }
  const title=normal(document.title);
  const visible=el=>{
    if(el.closest('[hidden], [aria-hidden="true"], [inert]')||!el.getClientRects().length)return false;
    for(let node=el;node;node=node.parentElement){const style=getComputedStyle(node);if(['hidden','collapse'].includes(style.visibility)||style.display==='none'||style.opacity==='0')return false;}
    return true;
  };
  if([...document.querySelectorAll('input')].some(el=>visible(el)&&authInput(el)))return empty(confirmed?'signed-out':'blocked','visible password or verification input');
  if(!confirmed&&(/^(?:verify (?:that )?you are human|unusual traffic|security check|access denied|checking your browser|challenge required|verify your identity|two.factor authentication)[.!…]*$/i.test(title)||/^\/(?:challenge|checkpoint|mfa|verify)(?:\/|$)/i.test(location.pathname)))return empty('blocked','challenge title or path');
  const controls=[...document.querySelectorAll('button, a, [role="button"], [aria-label], img[alt]')].filter(el=>!['INPUT','TEXTAREA','SELECT'].includes(el.tagName)&&visible(el));
  const labels=el=>[attr(el,'aria-label'),attr(el,'title'),el.tagName==='IMG'?attr(el,'alt'):el.innerText].map(normal).filter(v=>v&&v.length<=200);
  const accountLabel=/\b(?:account|profile|avatar|user)\b/i;
  // Account labels are short. A label with an email address is the strongest proof of whose account it is,
  // then a name; a generic "account" word comes last. Sentences (a banner, a notice) are never account labels.
  const email=/[^\s@]+@[^\s@]+\.[^\s@]+/, rank=v=>email.test(v)?0:accountLabel.test(v)?2:1;
  // An account control sits in the page's top band (its header). Images and links further down belong to the
  // content (a feed's channel avatars, an article's author), never to whoever is signed in.
  const inHeader=el=>{let r;try{r=el.getClientRects()[0];}catch{return true;}return !r||typeof r.top!=='number'||r.top+((typeof window!=='undefined'&&window.scrollY)||0)<160;};
  // A container whose text mentions "account" (a site menu) is not itself an account label.
  const candidates=[...new Set(controls.filter(inHeader).flatMap(el=>{const own=[...labels(el),normal(attr(el.querySelector('img'),'alt'))].filter(Boolean),avatar=(el.tagName==='BUTTON'||attr(el,'role')==='button')&&el.querySelector('img');return avatar?own:own.filter(v=>accountLabel.test(v));}))].filter(v=>v&&v.length<=80&&v.split(/\s+/).length<=10&&!/[.!?]\s+\S/.test(v)&&!/^(?:menu|settings|home|log ?out|sign out)$/i.test(v)).sort((a,b)=>rank(a)-rank(b)).slice(0,12);
  let found=false;
  if(marker){
    found=controls.some(el=>labels(el).includes(marker));
    // Generic account labels must belong to a control; names can also be rendered text.
    if(!found&&!/^(?:(?:open |your |my )?(?:account|profile|avatar|user)(?: menu)?)$/i.test(marker))found=[...document.querySelectorAll('body *:not(script):not(style):not(input):not(textarea):not(select)')].some(el=>visible(el)&&normal(el.innerText)===marker);
  }
  return {state:'ready',identity:found?{marker}:{},page:{title:title.slice(0,200),candidates,path:location.pathname.slice(0,300)}};
}
export function expression(i, {confirmed=false,signInUrl=i.url}={}) {
  if(!kinds.has(i.kind))throw new Error('Unknown identity kind');
  if(i.kind==='generic')return `(${genericPage.toString()})(${JSON.stringify(new URL(i.url).origin)},${JSON.stringify(i.expected?.marker||'')},${authInput.toString()},${confirmed},${JSON.stringify(new URL(signInUrl).pathname)},${JSON.stringify(new URL(i.checkUrl||i.url).pathname)})`;
  return extension.identities[i.kind].expression(i);
}
