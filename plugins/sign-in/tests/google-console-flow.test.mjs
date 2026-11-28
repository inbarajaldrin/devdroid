import './environment.mjs';
import test from 'node:test';
import assert from 'node:assert/strict';
import vm from 'node:vm';
import observed from './fixtures/google-console.json' with {type:'json'};
import steps from '../google/console-steps.json' with {type:'json'};
import {consoleStep} from '../google/workspace.mjs';
import {consoleWizardStage,consoleLegal,consoleAgreement,validAgreement} from '../google/identity.mjs';
import {atomicJSON,sessionState} from '../lib/core.mjs';
import {config} from './support.mjs';

function fixture(t){
  const f=config(t),at=new Date().toISOString(),calls=[],approvals=[],filled=[];let page=observed.wizard[0];
  f.a.google={person:'owner',expectedEmail:'owner@example.invalid',optIn:{userWords:'yes',at},project:'owned-project',services:{}};
  f.a.sites.google={signInUrl:'https://myaccount.google.com/',identity:{kind:'google',url:'https://myaccount.google.com/',expected:{name:'owner@example.invalid'}}};
  atomicJSON(f.file,{version:1,accounts:{work:f.a},rulings:{'setup.google':{value:'yes',at},'project.owner':{value:'owned-project',at}}});
  const d={root:f.dir,guard:async()=>{},check:async()=>({contextId:'fixture'}),launch:async()=>{},handoff:async()=>{},done:async()=> 'cancel',
    prompt:async(title,message,o)=>{approvals.push(message);return {allowed:true,value:o.value};},
    navigate:async()=>{page=observed.wizard[0];},
    oc:async(a,args)=>{
      calls.push(args);const op=args[5];
      if(args.includes('get'))return `https://console.cloud.google.com${page.path}?project=owned-project&authuser=0`;
      if(args.includes('eval'))return args.at(-1)===consoleAgreement?{links:page.controls.flatMap(c=>c.links||[])}:args.at(-1)===consoleWizardStage?page.id:page.personOnly?'terms-required':'ready';
      if(args.includes('state'))return {snapshot:page.id};
      if(args.includes('find')){const text=args[args.indexOf('--name')+1],role=args[args.indexOf('--role')+1];return {entries:page.controls.filter(c=>args.includes('--text')?c.text===args.at(-1):c.role===role&&c.text===text)};}
      if(args.includes('fill')||args.includes('type')){filled.push(args.at(-1));assert.ok(page.controls.some(c=>c.role==='textbox'&&c.text===args.at(-2)));return {};}
      if(args.includes('keys')){assert.equal(page.id,'contact');assert.equal(args.at(-1),'Enter');filled.push('email-chip');return {};}
      if(args.includes('click')){
        const control=page.controls.find(c=>String(c.ref)===args.at(-1));assert.ok(control,`Unobserved control: ${args.at(-1)}`);assert.ok(!page.personOnly,'The agent must never click the agreement');
        if(control.text==='Get started'||control.text==='Next')page=observed.wizard[observed.wizard.indexOf(page)+1];return {};
      }
      throw Error(`Unexpected command ${op}`);
    }};
  return {...f,d,calls,approvals,filled,run:o=>consoleStep(f.file,'work',f.a,{step:'consent',...o},d),get page(){return page;},set page(v){page=v;}};
}

test('recorded wizard follows the same URL through its four stages and stops at the person’s policy agreement',async t=>{
  const f=fixture(t);await f.run({});assert.equal((await f.run({click:'Get started'})).stage,'app');
  await f.run({field:'App name',value:'sign-in test'});await f.run({field:'User support email',value:'owner@example.invalid'});assert.equal((await f.run({click:'Next'})).stage,'audience');
  await assert.rejects(f.run({field:'Text field for emails',value:'owner@example.invalid'}),{code:'GOOGLE_CONSOLE_FIELD'});
  await f.run({click:'External'});assert.equal((await f.run({click:'Next'})).stage,'contact');
  await f.run({field:'Text field for emails',value:'owner@example.invalid'});assert.equal((await f.run({click:'Next'})).stage,'finish');assert.ok(f.filled.includes('email-chip'));
  const before=f.calls.filter(a=>a.includes('click')).length,prompts=f.approvals.length;
  const gate=await f.run({click:'Continue'});assert.match(gate.gate,/Google API Services: User Data Policy/);assert.match(gate.gate,/legal agreement in your name/);assert.ok(gate.gate.includes(observed.wizard.at(-1).controls[0].links[0].href));
  assert.equal(f.calls.filter(a=>a.includes('click')).length,before);assert.equal(f.approvals.length,prompts);assert.equal(sessionState(f.a,'google-console-work',f.dir).humanActive,true);
});
test('Create at the bottom of the first wizard page cannot skip the agreement, and a stage changed during approval refuses',async t=>{
  const f=fixture(t);await f.run({});await f.run({click:'Get started'});await assert.rejects(f.run({click:'Create'}),{code:'GOOGLE_CONSOLE_CONTROL'});
  f.d.prompt=async()=>{f.page=observed.wizard[2];return {allowed:true};};await assert.rejects(f.run({click:'Next'}),{code:'GOOGLE_CONSOLE_STAGE'});assert.ok(!sessionState(f.a,'google-console-work',f.dir).pendingAction);
});
test('wizard probe ignores hidden fields and recognizes the observed agreement',()=>{
  for(const page of observed.wizard.slice(1)){
    const node={getClientRects:()=>[{}],offsetWidth:1,textContent:page.id==='app'?'App name':'I agree to the Google API Services: User Data Policy.'};
    const selectors={app:'label',audience:'input[type=radio]',contact:'input[aria-label="Text field for emails"]',finish:'input[type=checkbox]'};
    const document={querySelectorAll:selector=>selector===selectors[page.id]?[node]:selector.includes('role=checkbox')&&page.id==='finish'?[node]:[]};
    assert.equal(vm.runInNewContext(consoleWizardStage,{document}),page.id);
    if(page.id==='finish')assert.equal(vm.runInNewContext(consoleLegal,{document}),'terms-required');
  }
});
test('module data uses the observed client picker and publishing dialog without enabling Web clients',()=>{
  assert.equal(steps.desktop.path,observed.client.path);assert.equal(steps.desktop.controls['Application type'].role,observed.client.picker.role);
  assert.ok(observed.client.options.includes('Desktop app'));assert.ok(observed.client.options.includes('Web application'));assert.ok(!steps.desktop.clicks.includes('Web application'));
  assert.equal(steps.production.controls.Confirm.dialog,observed.production.dialog.title);assert.equal(steps.production.controls['Publish app'].role,observed.production.publish.role);
  assert.equal(steps.project.afterCreate,observed.project.afterCreate.path);assert.ok(!steps.project.fields.includes('Project ID'));
});

test('recorded Publish app opens the production dialog and Confirm has its own approval',async t=>{
  const f=fixture(t),p=observed.production;
  f.d.navigate=async()=>{f.page={path:p.path,controls:[{ref:10,role:p.publish.role,text:p.publish.name,visible:true}]};};
  await f.run({step:'production'});const oc=f.d.oc;let committed=false;
  f.d.oc=async(a,args)=>{const result=await oc(a,args);if(args.includes('click')){if(args.at(-1)==='10')f.page.controls.push({ref:11,role:'button',text:'Confirm',visible:true});else if(args.at(-1)==='11')committed=true;}return result;};
  await f.run({step:'production',click:'Publish app'});assert.equal(committed,false);assert.equal(f.approvals.length,1);
  await f.run({step:'production',click:'Confirm'});assert.equal(committed,true);assert.equal(f.approvals.length,2);assert.match(f.approvals[1],/Push to production\?/);
});

test('the agreement handoff and field-less pop-up use the page’s adjacent policy link and Done finishes the lease',async t=>{
  const f=fixture(t);await f.run({});await f.run({click:'Get started'});f.page=structuredClone(observed.wizard.at(-1));
  const href='https://policy.example.invalid/the-page-provided-link?hl=en';f.page.controls[0].links[0].href=href;let message;
  f.d.done=async(title,text)=>{message=text;return 'done';};const result=await f.run({click:'Continue'});
  assert.ok(message.includes(href));assert.ok(result.gate.includes(href));assert.equal(result.agreement.links[0].href,href);assert.equal(result.handoff,'completed');assert.equal(sessionState(f.a,'google-console-work',f.dir).humanActive,false);assert.ok(!f.calls.some(c=>c.includes('click')&&c.at(-1)==='51'));
});
test('Google Cloud Terms of Service also use their own page link, with no agreement click by the agent',async t=>{
  const f=fixture(t),href='https://terms.example.invalid/cloud-terms';let message;
  f.d.navigate=async()=>{f.page={id:'terms',path:'/auth/clients/create',personOnly:true,controls:[{text:'I agree to the Terms of Service',links:[{label:'Terms of Service',href}]}]};};
  f.d.done=async(title,text)=>{message=text;return 'cancel';};await f.run({step:'desktop'});const result=await f.run({step:'desktop',click:'Application type'});
  assert.match(message,/Google Terms of Service/);assert.ok(message.includes(href));assert.equal(result.handoff,'waiting');assert.ok(!f.calls.some(c=>c.includes('click')));
});
test('recorded agreement extraction reads adjacent hrefs and rejects missing, private or executable destinations',()=>{
  const policy=observed.wizard.at(-1).controls[0],anchors=policy.links.map(l=>({textContent:l.label,href:l.href,getClientRects:()=>[{}]}));
  const label={textContent:policy.text,getClientRects:()=>[{}],querySelectorAll:()=>anchors};
  const value=vm.runInNewContext(consoleAgreement,{document:{querySelectorAll:()=>[label]},location:{href:'https://console.example.invalid/wizard'},URL,Element:{prototype:{getAttribute:function(){return this.href;}}}});
  assert.equal(value.links[0].href,policy.links[0].href);assert.equal(validAgreement(value),true);
  for(const href of ['javascript:alert(1)','http://terms.example.invalid/','https://terms.example.invalid/?token=SYNTHETIC','https://person:password@terms.example.invalid/'])assert.equal(validAgreement({links:[{label:'Terms',href}]}),false);
  assert.equal(validAgreement({links:[]}),false);assert.equal(validAgreement({...value,pageText:'unrelated private payload'}),false);
});
test('without a safely identified agreement link no handoff pop-up or agreement action runs',async t=>{
  const f=fixture(t);await f.run({});await f.run({click:'Get started'});f.page=structuredClone(observed.wizard.at(-1));delete f.page.controls[0].links;
  f.d.done=async()=>assert.fail('no link to show');await assert.rejects(f.run({click:'Continue'}),{code:'GOOGLE_AGREEMENT_LINK_MISSING'});assert.ok(!sessionState(f.a,'google-console-work',f.dir).humanActive);
});
