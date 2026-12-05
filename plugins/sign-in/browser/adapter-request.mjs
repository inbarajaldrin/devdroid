// Authenticated read requests keep request tokens inside sign-in.
import {insist,Refusal,redactSecrets} from '../lib/core.mjs';

export function createRequestGateway({origin,readCookies,perform,assertPage}){
  const secrets=new Set();
  const remember=value=>{
    for(const token of [value,value.replace(/^"|"$/g,'')])if(token){
      for(const variant of [token,encodeURIComponent(token),encodeURIComponent(encodeURIComponent(token)),JSON.stringify(token).slice(1,-1),
        token.split('').map(c=>'\\u'+c.charCodeAt(0).toString(16).padStart(4,'0')).join(''),
        Buffer.from(token).toString('base64'),Buffer.from(token).toString('base64url')])secrets.add(variant);
    }
  };
  const scrub=value=>{
    if(typeof value==='string'){
      for(const secret of [...secrets].sort((a,b)=>b.length-a.length)){
        const escaped=secret.replace(/[.*+?^${}()|[\]\\]/g,'\\$&');
        value=value.replace(new RegExp(escaped,'gi'),'[redacted]');
      }
      return value;
    }
    if(Array.isArray(value))return value.map(scrub);
    if(value&&typeof value==='object')return Object.fromEntries(Object.entries(value).map(([key,item])=>[scrub(key),scrub(item)]));
    return value;
  };
  const sanitize=value=>redactSecrets(scrub(value));
  const request=async(input,options={})=>{
    insist(options&&typeof options==='object'&&!Array.isArray(options)&&
      Object.keys(options).every(key=>['method','headers','csrfCookie'].includes(key))&&
      (options.method===undefined||options.method==='GET'),'ADAPTER_REQUEST_METHOD','Adapter requests support GET only');
    let url;try{url=new URL(input,origin);}catch{}
    insist(typeof input==='string'&&url?.protocol==='https:'&&!url.username&&!url.password&&url.origin===origin,
      'ADAPTER_REQUEST_ORIGIN','Adapter requests must use the registered HTTPS origin');
    url.hash='';
    const suppliedHeaders=options.headers||{};
    insist(suppliedHeaders&&typeof suppliedHeaders==='object'&&!Array.isArray(suppliedHeaders),
      'ADAPTER_REQUEST_HEADERS','Only the fixed read-protocol header is accepted');
    const headers={...suppliedHeaders};
    insist(
      Object.entries(headers).every(([key,value])=>key==='x-restli-protocol-version'&&value==='2.0.0'),
      'ADAPTER_REQUEST_HEADERS','Only the fixed read-protocol header is accepted');
    const suppliedCookie=options.csrfCookie;
    insist(suppliedCookie&&typeof suppliedCookie==='object'&&!Array.isArray(suppliedCookie),
      'ADAPTER_REQUEST_CSRF','Choose a named request cookie and the exact csrf-token header');
    const csrf={...suppliedCookie};
    insist(
      Object.keys(csrf).every(key=>['name','header','stripQuotes'].includes(key))&&
      typeof csrf.name==='string'&&/^[A-Za-z0-9_-]{1,80}$/.test(csrf.name)&&csrf.header==='csrf-token'&&
      (csrf.stripQuotes===undefined||typeof csrf.stripQuotes==='boolean'),
      'ADAPTER_REQUEST_CSRF','Choose a named request cookie and the exact csrf-token header');
    try{
      await assertPage();
      const cookies=await readCookies(url.href);
      const matches=cookies.filter(cookie=>cookie.name===csrf.name&&typeof cookie.value==='string'&&cookie.value);
      insist(matches.length===1,'ADAPTER_CSRF_MISSING','The site request token is unavailable or ambiguous; no request was sent');
      const original=matches[0].value;
      remember(original);
      const token=csrf.stripQuotes?original.replace(/^"|"$/g,''):original;
      insist(token&&!/[\r\n\0]/.test(token),'ADAPTER_CSRF_MISSING','The site request token cannot be used; no request was sent');
      await assertPage();
      const response=await perform({url:url.href,method:'GET',headers:{...headers,'csrf-token':token},
        credentials:'same-origin',mode:'same-origin',redirect:'error',cache:'no-store'});
      insist(response&&response.redirected===false&&response.url===url.href&&
        Number.isInteger(response.status)&&response.status>=100&&response.status<=599&&typeof response.text==='string',
        'ADAPTER_REQUEST_REDIRECT','The request did not return the exact same-origin response');
      await assertPage();
      let data;try{data=JSON.parse(response.text);}catch{data=response.text;}
      return {status:response.status,ok:response.status>=200&&response.status<300,data:sanitize(data)};
    }catch(error){
      if(error instanceof Refusal&&['ADAPTER_CSRF_MISSING','ADAPTER_REQUEST_REDIRECT'].includes(error.code))throw error;
      throw new Refusal('ADAPTER_REQUEST_FAILED','The protected read request did not complete; no request was retried');
    }
  };
  return {request,sanitize};
}
