import fs from 'node:fs';
import {load,validate} from './accounts.mjs';
import {locked,atomicJSON,writeNew,insist,grantKey} from './core.mjs';
import extension from '../extensions.mjs';
export const ruling = value => ({value,at:new Date().toISOString()});
export async function remember(file,key,value,extra={},options={}) {
 return locked(file,()=>{const data=fs.existsSync(file)?load(file):{version:1,accounts:{},rulings:{}};data.rulings||={};if(Object.hasOwn(options,'expectedAll'))insist(JSON.stringify(data.rulings)===options.expectedAll,'RULING_CHANGED','Saved rulings changed while awaiting an answer; newer answers were preserved');data.rulings[key]={...data.rulings[key],...ruling(value),...extra};if(key.startsWith('grant.')&&value!=='yes')for(const [name,a]of Object.entries(data.accounts))a.permissions=a.permissions.filter(p=>grantKey(name,p)!==key);validate(data);if(fs.existsSync(file))atomicJSON(file,data);else writeNew(file,data);return data.rulings[key];});
}
export async function decide(file,key,ask,prompt,extra={}) {
 const comparable=v=>JSON.stringify(Array.isArray(v)?[...v].sort():v);
 const records=load(file).rulings,expectedAll=JSON.stringify(records),prior=records[key],same=prior&&Object.entries(extra).every(([k,v])=>comparable(prior[k])===comparable(v));
 if(prior?.value==='no')return 'no';
 if(same&&prior.value!=='ask')return prior.value;
 const answer=await ask(`${prompt}\n${prior?.value==='ask'?'Your saved rule is ask every time. Answer yes or no: ':'Answer yes, no, or ask (ask every time): '}`);
 insist(['yes','no','ask'].includes(answer),'RULING_REQUIRED','The person must choose yes, no or ask');
 if(!same&&prior?.value!=='ask')await remember(file,key,answer,extra,{expectedAll});
 else insist(JSON.stringify(load(file).rulings)===expectedAll,'RULING_CHANGED','Saved rulings changed while awaiting an answer; newer answers were preserved');
 return answer;
}
export const setupChoices=(file,options)=>extension.setupChoices(file,options);
export function upgradeRulings(data){return extension.upgradeRulings(data);}
