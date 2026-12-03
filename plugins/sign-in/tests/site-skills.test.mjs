import './environment.mjs';
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {config,temp,observed} from './support.mjs';
import {atomicJSON,read,untrusted} from '../lib/core.mjs';
import {load,siteAt} from '../lib/accounts.mjs';
import {remember} from '../lib/rulings.mjs';
import {drive} from '../lib/sign-in.mjs';
import {discover,packageRoot,runAdapter,commandFor} from '../lib/adapters.mjs';
import {offerSiteSkill,skillRuling} from '../lib/site-skills.mjs';
import {main,parse} from '../scripts/sign-in.mjs';
import {opencliDependency} from './opencli-dependency.mjs';

const command={site:'portal',name:'search',description:'Search documents',access:'read',domain:'portal.example.invalid',browser:true,args:[{name:'query',positional:true,required:true},{name:'limit',type:'int',default:10}]};
const registry=()=>new Map([['portal/search',command]]);
const payload=untrusted({items:['synthetic result']},'browser-page');
function fixture(t){const f=config(t);return {...f,home:temp(t),root:path.join(f.dir,'state')};}
const offer=(f,session,result=payload)=>offerSiteSkill(f.file,'work',f.a,'portal',session,result,f);
const make=(f,options={})=>main(['--accounts',f.file,'site-skill','work'],{siteSkill:{home:f.home,registry:registry(),approve:async()=>'allow',...options}});

test('three separate successful drive task sessions offer once per task, never at navigation or sign-in',async t=>{
  const f=fixture(t);let url='https://portal.example.invalid/library';
  const deps={root:f.root,check:async()=>({contextId:'ctx'}),care:async()=>null,execute:async(a,args)=>{
    if(args[5]==='open'){url=args[6];return {};}
    if(args.includes('get')&&args.at(-1)==='url')return url;
    if(args[5]==='eval')return observed;
    return 'synthetic document';
  }};
  const run=(session,...tail)=>drive(f.file,'work',f.a,'portal',['browser','--session',session,...tail],deps);
  for(const session of ['one','two','three']){
    assert.equal((await run(session,'open',url)).siteSkillOffer,undefined);
    assert.equal((await run(session,'back')).siteSkillOffer,undefined);
  }
  for(let i=0;i<4;i++)assert.equal((await run('one','extract')).siteSkillOffer,undefined);
  assert.equal((await run('two','extract')).siteSkillOffer,undefined);
  const result=await run('three','extract');assert.equal(result.siteSkillOffer.login,'work');assert.equal(result.siteSkillOffer.needsUserOK,true);
  assert.equal(result.data,'synthetic document');assert.equal((await run('three','extract')).siteSkillOffer,undefined);
  assert.equal(fs.existsSync(path.join(f.home,'.claude/skills')),false);
  await assert.rejects(run('failed','open','https://wrong.invalid'),{code:'DRIVE_ARGS'});
});

test('a no is saved, suppresses future sessions, and can be changed through rulings',async t=>{
  const f=fixture(t);for(const id of ['one','two','three'])await offer(f,id);
  assert.equal((await make(f,{approve:async()=>'no'})).declined,true);
  assert.equal(load(f.file).rulings[skillRuling('portal')].value,'no');
  for(const id of ['four','five','six'])assert.equal((await offer(f,id)).siteSkillOffer,undefined);
  assert.equal((await make(f,{approve:async()=>assert.fail('saved no does not ask again')})).declined,true);
  await remember(f.file,skillRuling('portal'),'yes');
  assert.equal((await make(f,{approve:async()=>assert.fail('saved yes resumes creation')})).written,true);
});

test('yes writes a valid thin skill and references into a temporary home through the CLI entrance',async t=>{
  const f=fixture(t),result=await make(f),dir=path.join(f.home,'.claude/skills/portal');
  assert.equal(result.directory,dir);assert.equal(result.written,true);
  assert.deepEqual(fs.readdirSync(dir).sort(),['SKILL.md','references']);
  assert.deepEqual(fs.readdirSync(path.join(dir,'references')),['commands.md']);
  const skill=fs.readFileSync(path.join(dir,'SKILL.md'),'utf8'),reference=fs.readFileSync(path.join(dir,'references/commands.md'),'utf8');
  const frontmatter=/^---\nname: (.+)\ndescription: (.+)\n---\n/.exec(skill);
  assert.equal(JSON.parse(frontmatter[1]),'portal');assert.ok(JSON.parse(frontmatter[2]).includes('portal.example.invalid'));
  assert.match(skill,/run work --site portal -- SITE COMMAND/);assert.match(skill,/download work --site portal --adapter SITE/);
  assert.match(skill,/Their current\s+request is that decision/);assert.match(skill,/action differs from it/);
  assert.match(skill,/standing grant, earlier approval/);assert.doesNotMatch(skill,/Before anything final[^\n]*ask the person first/);
  assert.match(reference,/run work --site portal -- portal search <query> \[--limit VALUE\]/);
  assert.ok(reference.includes(f.file));assert.doesNotMatch(skill+reference,/\{\{|page\.evaluate|document\.|Avery Example|synthetic result/);
  assert.equal(fs.statSync(path.join(dir,'SKILL.md')).mode&0o777,0o600);
  assert.equal(load(f.file).rulings[skillRuling('portal')].value,'yes');
  assert.equal((await offer(f,'later')).siteSkillOffer,undefined);
  const again=await make(f,{approve:async()=>assert.fail('existing skills are preserved')});assert.equal(again.existing,true);
});

test('Codex sessions install into Codex skills and the CLI can choose either harness',async t=>{
  const prior=process.env.CODEX_THREAD_ID;process.env.CODEX_THREAD_ID='fixture-thread';
  t.after(()=>{if(prior===undefined)delete process.env.CODEX_THREAD_ID;else process.env.CODEX_THREAD_ID=prior;});
  const f=fixture(t),claude=path.join(f.home,'.claude/skills/portal');
  fs.mkdirSync(claude,{recursive:true});fs.writeFileSync(path.join(claude,'SKILL.md'),'Claude skill');
  const result=await make(f);assert.equal(fs.readFileSync(path.join(claude,'SKILL.md'),'utf8'),'Claude skill');
  assert.equal(result.directory,path.join(f.home,'.codex/skills/portal'));
  assert.equal(fs.existsSync(path.join(result.directory,'SKILL.md')),true);
  const other=fixture(t);
  const chosen=await main(['--accounts',other.file,'site-skill','work','--harness','claude'],{siteSkill:{home:other.home,registry:registry(),approve:async()=>'allow'}});
  assert.equal(chosen.directory,path.join(other.home,'.claude/skills/portal'));
});

test('generated run and download commands retain a non-primary login site',async t=>{
  const f=fixture(t),cmd={...command,site:'archive',domain:'archive.example.invalid'},effective=new Map([['archive/search',cmd]]);
  f.a.sites.archive={signInUrl:'https://archive.example.invalid/login',identity:{kind:'generic',url:'https://archive.example.invalid/library',expected:{}}};
  atomicJSON(f.file,{version:1,accounts:{work:f.a}});
  const result=await main(['--accounts',f.file,'site-skill','work','--site','archive'],{siteSkill:{home:f.home,registry:effective,approve:async()=>'allow'}});
  const skill=fs.readFileSync(path.join(result.directory,'SKILL.md'),'utf8'),reference=fs.readFileSync(path.join(result.directory,'references/commands.md'),'utf8');
  const run=/run work (.*?) -- (\w+) (\w+)/.exec(reference);
  const parsed=parse(['run','work',...run[1].split(' '),'--',run[2],run[3],'needle']);
  assert.equal(parsed.options.site,'archive');
  assert.equal(commandFor(effective,parsed.rest,siteAt(f.a,parsed.options.site)[1].identity.url),cmd);
  assert.equal([...skill.matchAll(/download work --site archive /g)].length,2);
});

test('unanswered and unavailable approval windows write neither a skill nor a ruling',async t=>{
  const f=fixture(t);assert.equal((await make(f,{approve:async()=>'no-answer'})).unanswered,true);
  assert.equal(load(f.file).rulings[skillRuling('portal')],undefined);
  await assert.rejects(make(f,{approve:undefined}),{code:'APPROVAL_WINDOW_UNAVAILABLE'});
  assert.equal(fs.existsSync(path.join(f.home,'.claude/skills/portal')),false);
});

test('a missing adapter saves yes and resumes creation after the adapter is available',async t=>{
  const f=fixture(t),first=await make(f,{registry:new Map()});
  assert.equal(first.adapterRequired,true);assert.equal(first.adapterDirectory,path.join(f.home,'.opencli/clis/portal'));
  assert.equal(first.written,false);assert.equal(fs.existsSync(path.join(f.home,'.claude/skills/portal')),false);
  for(const id of ['one','two','three','four'])assert.equal((await offer(f,id)).siteSkillOffer,undefined);
  assert.equal((await make(f,{approve:async()=>assert.fail('approval was already saved')})).written,true);
});

test('existing personal skills and unfinished folders are preserved',async t=>{
  for(const location of ['.claude/skills','.codex/skills','.agents/skills']){
    const f=fixture(t),dir=path.join(f.home,location,'portal');f.harness=location.startsWith('.codex')?'codex':'claude';fs.mkdirSync(dir,{recursive:true});fs.writeFileSync(path.join(dir,'SKILL.md'),'user skill');
    for(const id of ['one','two','three'])assert.equal((await offer(f,id)).siteSkillOffer,undefined);
    assert.equal((await make(f,{harness:f.harness,approve:async()=>assert.fail('already exists')})).existing,true);
    assert.equal(fs.readFileSync(path.join(dir,'SKILL.md'),'utf8'),'user skill');
  }
  const f=fixture(t),dir=path.join(f.home,'.claude/skills/portal');fs.mkdirSync(dir,{recursive:true});fs.writeFileSync(path.join(dir,'notes.md'),'user draft');
  await assert.rejects(make(f),{code:'SKILL_EXISTS'});assert.equal(fs.readFileSync(path.join(dir,'notes.md'),'utf8'),'user draft');
});

test('a ruling changed during approval preserves the newer answer and writes nothing',async t=>{
  const f=fixture(t);
  await assert.rejects(make(f,{approve:async()=>{await remember(f.file,skillRuling('portal'),'no');return 'allow';}}),{code:'RULING_CHANGED'});
  assert.equal(load(f.file).rulings[skillRuling('portal')].value,'no');assert.equal(fs.existsSync(path.join(f.home,'.claude/skills/portal')),false);
});

test('effective user and plugin overrides supply the skill and successful run task sessions supply offers',async t=>{
  if(!opencliDependency(t))return;
  const f=fixture(t),builtin=path.join(f.dir,'built-in/clis'),user=path.join(os.homedir(),'.opencli/clis'),plugin=path.join(f.dir,'plugins');
  fs.mkdirSync(builtin,{recursive:true});const userDir=path.join(user,'site-skill-fixture');fs.mkdirSync(userDir,{recursive:true});t.after(()=>fs.rmSync(userDir,{recursive:true,force:true}));
  const register=cmd=>`cli(${JSON.stringify(cmd)});`;
  const header="import {cli} from '@jackwener/opencli/registry';";
  fs.writeFileSync(path.join(f.dir,'built-in/cli-manifest.json'),JSON.stringify([{...command,description:'built-in',modulePath:'shadowed.js'}]));
  fs.writeFileSync(path.join(userDir,'index.js'),header+register({...command,description:'user override'}));
  const pluginDir=path.join(plugin,'site-skill-fixture');fs.mkdirSync(pluginDir,{recursive:true});
  fs.writeFileSync(path.join(pluginDir,'index.js'),header+register({...command,description:'plugin winner',aliases:['find']})+register({...command,name:'wrong-origin',domain:'wrong.invalid'})+register({...command,name:'local',browser:false}));
  const effective=await discover({builtin,user,plugins:plugin});
  const deps={root:f.root,registry:effective,prove:async()=>({contextId:'fixture-profile'}),withBrowser:async(context,work)=>{assert.equal(context.trusted,null);return work();},execute:async()=>({items:['synthetic result']})};
  const run=task=>runAdapter(f.file,'work',f.a,'portal',['portal','search','document'],{...deps,taskSession:task});
  assert.equal((await run('one')).siteSkillOffer,undefined);assert.equal((await run('one')).siteSkillOffer,undefined);
  await assert.rejects(runAdapter(f.file,'work',f.a,'portal',['portal','missing'],{...deps,taskSession:'failed'}),{code:'ADAPTER_MISSING'});
  assert.equal((await run('two')).siteSkillOffer,undefined);assert.equal((await run('three')).siteSkillOffer.site,'portal');
  const result=await make(f,{registry:effective});assert.deepEqual(result.commands,['portal/search']);
  const reference=fs.readFileSync(path.join(result.directory,'references/commands.md'),'utf8');
  assert.match(reference,/plugin winner/);assert.doesNotMatch(reference,/built-in|user override|wrong-origin|portal find|portal local/);
});

test('run and drive in the same calling agent session count as one task; no task identity means no run offer',async t=>{
  const f=fixture(t);const {taskSession}=await import('../lib/site-skills.mjs');
  assert.equal(taskSession(null,{}),null);assert.equal(taskSession('chosen',{CODEX_THREAD_ID:'thread'}),'chosen');
  for(let i=0;i<5;i++)assert.equal((await offer(f,taskSession(null,{CODEX_THREAD_ID:'one'}))).siteSkillOffer,undefined);
  assert.equal((await offer(f,null)).siteSkillOffer,undefined);
  assert.equal((await offer(f,taskSession(null,{CLAUDE_CODE_SESSION_ID:'two'}))).siteSkillOffer,undefined);
  assert.equal((await offer(f,taskSession(null,{CODEX_THREAD_ID:'three'}))).siteSkillOffer.site,'portal');
  const history=fs.readdirSync(path.join(f.root,'site-work')).map(n=>read(path.join(f.root,'site-work',n)));
  assert.equal(history[0].sessions.length,3);assert.ok(history[0].sessions.every(s=>/^[a-f0-9]{64}$/.test(s)));
});

test('site-skill needs no browser or live login and run accepts a task session before its adapter',()=>{
  const parsed=parse(['run','work','--session','lookup','--','portal','search','document']);assert.equal(parsed.options.session,'lookup');
  assert.deepEqual(parsed.rest,['portal','search','document']);
  assert.throws(()=>parse(['site-skill','work','--yes']),{code:'USAGE'});
});
