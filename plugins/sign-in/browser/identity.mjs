// Authentication checks only. No form interaction or site-task automation.
export const oauthOutcome = `(() => {const code=new URL(location.href).searchParams.get('error');if(['admin_policy_enforced','org_internal'].includes(code))return code;const text=(document.body?.innerText||'').slice(0,6000);return /admin_policy_enforced|org_internal|blocked by.*administrator/i.test(text)?'admin_policy_enforced':'pending';})()`;
export const identityFields = new Set(['profile', 'name', 'public-id', 'account-id', 'channel-id', 'channel', 'username', 'authenticated', 'site', 'marker']);
export const kinds = new Set(['generic', 'google']);
export const identityAssurance = i => i?.kind==='generic' ? {assurance:'generic-lower',personalIdentityVerified:false} : {};
export const validMarker = value => typeof value==='string' && value===value.trim() && value.length>0 && value.length<=200 && !/[\x00-\x1f\x7f]/.test(value) && !/^(?:menu|settings|home|log ?out|sign out|log ?in|sign in|sign up)$/i.test(value);

// Fixed DOM observation only: no forms, storage, globals, requests or site selectors.
function genericPage(origin, marker) {
  const empty=(state,reason)=>({state,identity:{},...(reason?{reason}:{})}), normal=value=>(value||'').replace(/\s+/g,' ').trim();
  // Some pages hand out elements that throw when read (a sandboxed link); such an element is simply skipped.
  const attr=(el,name)=>{try{return el?el.getAttribute(name):null;}catch{return null;}};
  if(location.href==='about:blank'||document.readyState==='loading')return empty('loading');
  if(location.origin!==origin)return empty('signed-out','left the site: '+location.origin);
  const title=normal(document.title), text=(document.body?.innerText||'').slice(0,16000);
  if(/verify (?:that )?you are human|unusual traffic|security check\b|access denied|checking your browser|challenge required|verify your identity|verification code|two.factor authentication/i.test(title+' '+text) || /\/(?:challenge|checkpoint|mfa|verify)(?:\/|$)/i.test(location.pathname))return empty('blocked','challenge wording or path');
  // An address alone (/auth, /login) proves nothing: settings pages live there too. The page's own signs decide below.
  const visible=el=>{
    if(el.closest('[hidden], [aria-hidden="true"], [inert]')||!el.getClientRects().length)return false;
    for(let node=el;node;node=node.parentElement){const style=getComputedStyle(node);if(['hidden','collapse'].includes(style.visibility)||style.display==='none'||style.opacity==='0')return false;}
    return true;
  };
  const controls=[...document.querySelectorAll('button, a, [role="button"], [aria-label], img[alt]')].filter(el=>!['INPUT','TEXTAREA','SELECT'].includes(el.tagName)&&visible(el));
  const labels=el=>[attr(el,'aria-label'),attr(el,'title'),el.tagName==='IMG'?attr(el,'alt'):el.innerText].map(normal).filter(v=>v&&v.length<=200);
  // Some sites keep a public "Log in" link in a cached header even for a signed-in person;
  // a visible sign-out control is stronger evidence than any of the signed-out signals below.
  const signedIn=controls.flatMap(labels).some(v=>/^(?:log ?out|sign ?out)$/i.test(v));
  if(!signedIn){
    if(/sign in|log in|login|sign up/i.test(title))return empty('signed-out','sign-in title "'+title.slice(0,80)+'"');
    const outText=text.match(/you (?:are|have been) (?:signed|logged) out|(?:sign|log) in to (?:continue|access)|session (?:has )?expired/i);
    if(outText)return empty('signed-out','page text "'+outText[0]+'"');
    if([...document.querySelectorAll('input[type="password"], input[autocomplete="one-time-code"]')].some(visible))return empty('signed-out','visible password or code field');
    const entry=controls.flatMap(labels).find(v=>/^(?:log ?in|sign in|sign up|register|join now)(?:\s+(?:to|with)\b.*)?$/i.test(v));
    if(entry)return empty('signed-out','sign-in control "'+entry+'"');
  }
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
export function expression(i) {
  if(!kinds.has(i.kind))throw new Error('Unknown identity kind');
  if(i.kind==='generic')return `(${genericPage.toString()})(${JSON.stringify(new URL(i.url).origin)},${JSON.stringify(i.expected?.marker||'')})`;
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
