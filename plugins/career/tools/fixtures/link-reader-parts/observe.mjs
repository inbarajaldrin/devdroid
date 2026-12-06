// Only generated read-only composition is evaluated; no browser/driver APIs exist.
import fs from 'node:fs';
import vm from 'node:vm';
import {givenDOM} from './dom.mjs';
const input=JSON.parse(fs.readFileSync(0,'utf8'));
const recorded=givenDOM(input);
const context=vm.createContext(recorded.globals,{codeGeneration:{strings:false,wasm:false}});
context.core=structuredClone(input.core);
context.core.text=recorded.body.innerText;
if(input.change==='body-drift')context.core.text='Earlier page body';
const normalize=vm.runInContext('('+input.normalizer+')',context,{timeout:1000});
let observation,before;
context.__CAREER_NORMALIZE_SITE_STATE__=(core,observed)=>{
  if(input.change==='source-value')observed.fields.find(f=>f.aid==='formField-websiteAddress').value='Earlier source value';
  if(input.change==='source-nth')observed.fields.find(f=>f.aid==='formField-websiteAddress').refs.input={sel:'input',nth:1};
  if(input.change==='source-add-role')observed.state.entry_observations.links.adds[0].ref.facts.role='link';
  if(input.change==='missing-capture')delete observed.state.entry_observations;
  observation=structuredClone(observed);
  const page=normalize(core,observed);
  before=structuredClone(page);
  return page;
};
try {
  const extension=vm.runInContext('('+input.extension+')',context,{timeout:1000});
  const page=await extension(false,{},context.core,{});
  process.stdout.write(JSON.stringify({observation,before,page,reads:recorded.reads,writes:recorded.writes}));
} catch(error) {
  process.stdout.write(JSON.stringify({error:{code:error.code || 'VM_READ_ERROR',message:error.message},writes:recorded.writes}));
}
