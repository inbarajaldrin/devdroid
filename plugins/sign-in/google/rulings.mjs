import fs from 'node:fs';
import {writeNew,insist} from '../lib/core.mjs';
import {setupInterview} from './contract.mjs';
export async function setupChoices(file,{ask,sites,google}={}) {
 const {load}=await import('../lib/accounts.mjs'),{remember}=await import('../lib/rulings.mjs');
 if(!fs.existsSync(file))writeNew(file,{version:1,accounts:{},rulings:{}});
 let data=load(file),r=data.rulings;
 let chosen=r['setup.sites']?.value;
 if(!r['setup.sites']||chosen==='ask'){const q=setupInterview().question;const answer=sites??await ask(`${q.recommendation}\n${q.text} (comma-separated words, none, or ask each setup): `);if(answer==='ask'){await remember(file,'setup.sites','ask');return {complete:false,saved:true,next:'Site choice deferred by your ask policy; run setup when ready.'};}chosen=setupInterview({sites:answer}).sites;if(r['setup.sites']?.value!=='ask')await remember(file,'setup.sites',chosen);}
 data=load(file);r=data.rulings;
 if(!r['setup.google']){const q=setupInterview({sites:chosen.join(',')||'none'}).question;const answer=google??await ask(`${q.recommendation}\n${q.text} (yes/no/ask): `);insist(['yes','no','ask'].includes(answer),'SETUP_CHOICE','Choose yes, no or ask');await remember(file,'setup.google',answer);}
 r=load(file).rulings;return {complete:true,sites:chosen,google:r['setup.google'].value,saved:true};
}

export function upgradeRulings(data) {
 // Additive v1 migration: no old account, grant or identity is discarded.
 const legacy=!Object.hasOwn(data,'rulings');data.rulings||={};if(!legacy)return data;
 const r=data.rulings,people=new Set();
 for(const [name,a]of Object.entries(data.accounts||{}))if(a.google){const g=a.google,legacyRuling=value=>({value,at:g.optIn.at});people.add(g.person);r['setup.google']??=legacyRuling('yes');r[`email.${name}`]??=legacyRuling(g.expectedEmail);if(g.project)r[`project.${g.person}`]??=legacyRuling(g.project);if(g.productionConfirmedAt)r[`production.${g.person}`]??={value:g.project,at:g.productionConfirmedAt};for(const [key,s]of Object.entries(g.services))if(s.connectedAt)r[`service.${name}.${key}`]??={...legacyRuling('yes'),api:s.api,scopes:s.scopes};}
 if(people.size===1)r.person??={value:[...people][0],at:Object.values(data.accounts).find(a=>a.google)?.google.optIn.at};return data;
}
