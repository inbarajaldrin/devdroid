import './environment.mjs';
import test from 'node:test';
import assert from 'node:assert/strict';
import { loginPlacement } from '../lib/login-placement.mjs';
import { config } from './support.mjs';
import { remember } from '../lib/rulings.mjs';

test('login location asks only for different machines, saves their answer and reuses it until changed',async t=>{
  const {file,a}=config(t),screen=a.machine.id,agent='f'.repeat(64);let asked=0;
  const d={screen,ask:async(title,message,options)=>{asked++;assert.match(message,/recommended unless that machine is often off/);assert.equal(options.value,'agent');return {allowed:true,value:'agent'};}};
  assert.equal((await loginPlacement(file,screen,d)).machine,screen);assert.equal(asked,0);
  const first=await loginPlacement(file,agent,d);assert.equal(first.machine,agent);assert.equal(first.carryRequired,true);
  assert.deepEqual(await loginPlacement(file,agent,d),first);assert.equal(asked,1);
  await remember(file,first.ruling,'screen');
  const changed=await loginPlacement(file,agent,d);assert.equal(changed.machine,screen);assert.equal(changed.carryRequired,false);assert.equal(asked,1);
});
