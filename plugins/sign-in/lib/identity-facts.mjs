export const identityFields = new Set(['profile', 'name', 'public-id', 'account-id', 'channel-id', 'channel', 'username', 'authenticated', 'site', 'marker']);
export function cleanIdentity(raw={}) {
  const result={};
  for(const [k,v]of Object.entries(raw))if(identityFields.has(k)&&(typeof v==='string'||typeof v==='boolean')){
    if(typeof v==='string'&&!v.trim())continue;
    if(k==='profile'){try{const u=new URL(v);if(u.protocol==='https:')result[k]=u.origin+u.pathname;}catch{}}
    else result[k]=typeof v==='string'?v.replace(/[\r\n\t]/g,' ').slice(0,200):v;
  }
  return result;
}
