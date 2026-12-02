import fs from 'node:fs';
import path from 'node:path';
import os from 'node:os';
import crypto from 'node:crypto';
import {HOME,Refusal,insist,run,writeNew,local} from '../lib/core.mjs';
import {load,accountAt} from '../lib/accounts.mjs';
import {remember} from '../lib/rulings.mjs';
import {feed} from '../lib/download.mjs';
import {privateHolder} from '../lib/daemon.mjs';
import {promptOnScreen} from '../lib/approval.mjs';
import {googleHome,consoleStep} from './workspace.mjs';
import {email,exactScope,identityScopes} from './contract.mjs';
const hash=s=>crypto.createHash('sha256').update(s).digest('hex');
const esc=s=>String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const publicURL=s=>{let u;try{u=new URL(s);}catch{}insist(u?.protocol==='https:'&&!u.username&&!u.password&&!u.search&&!u.hash&&/^[a-z0-9.-]+$/i.test(u.hostname)&&u.hostname.includes('.')&&!/^(localhost|(?:[0-9]+\.){3}[0-9]+$)/.test(u.hostname),'GOOGLE_WEBSITE_URL','Use a public HTTPS website URL without credentials or query data');if(!u.pathname.endsWith('/'))u.pathname+='/';return u;};
export function pages(plan){
  const name=esc(plan.appName),contact=esc(plan.contact),scopes=plan.scopes.map(s=>`<li><code>${esc(s)}</code></li>`).join('');
  const page=(title,body)=>`<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>${name} — ${title}</title><style>body{font:18px/1.6 system-ui;max-width:48rem;margin:4rem auto;padding:0 1.5rem}code{overflow-wrap:anywhere}a{color:#174ea6}</style><main><h1>${name}</h1>${body}<hr><nav><a href="${esc(plan.url)}">Home</a> · <a href="${esc(plan.privacyUrl)}">Privacy policy</a> · <a href="${esc(plan.termsUrl)}">Terms</a></nav></main></html>\n`;
  return {
    'index.html':page('Personal account tools',`<p>This personal application lets its owner use chosen tools and agents with their own account. Access is limited to the permissions explicitly approved in the provider’s consent screen.</p><h2>Selected access</h2><ul>${scopes}</ul><p>This website provides application information only; it does not sign visitors in or collect account credentials.</p><p>Contact: <a href="mailto:${contact}">${contact}</a>.</p>`),
    'privacy/index.html':page('Privacy policy',`<h2>Privacy policy</h2><p>This is an owner-operated personal integration. Authorized account data is used to carry out the owner’s requests, within the approved permissions listed below. Access is not permission to make changes: actions also require the owner’s approval.</p><ul>${scopes}</ul><h2>Storage and sharing</h2><p>Credentials are stored privately on the machine holding the connection. Requested data may be supplied to tools or AI services chosen by the owner; their privacy and retention terms also apply. Account data must not be sold, used for advertising, or used to train general-purpose AI models. The operator must enable only tools whose settings and terms honor these limits, and review their use of data before connecting them.</p><p>This static information site contains no account data or credentials. Its hosting provider may process ordinary request logs, including IP addresses.</p><h2>Control and deletion</h2><p>The owner can disconnect locally and revoke access in their Google Account. Remove retained task output in the relevant tool and contact the operator for deletion requests.</p><p>Use of information received from Google APIs follows the <a href="https://developers.google.com/terms/api-services-user-data-policy">Google API Services User Data Policy</a>, including Limited Use requirements.</p><p>Contact: <a href="mailto:${contact}">${contact}</a>.</p>`),
    'terms/index.html':page('Terms',`<h2>Terms</h2><p>This application is for its owner’s personal use. It grants no access to another person’s account. The owner chooses permissions and reviews consequential actions. The underlying services’ terms continue to apply.</p><p>Contact: <a href="mailto:${contact}">${contact}</a>.</p>`),
    '.nojekyll':'',
  };
}
const quote=s=>`'${String(s).replace(/'/g,`'\\''`)}'`;
const remoteWrite=`import os,sys,json,hashlib,tempfile
p=json.load(sys.stdin);root=sys.argv[1]
if not os.path.isabs(root) or root=='/': raise Exception('absolute web directory required')
os.makedirs(root,exist_ok=True)
for name,body in p['files'].items():
 dest=os.path.join(root,name)
 if os.path.lexists(dest):
  if os.path.islink(dest) or not os.path.isfile(dest): raise Exception('existing non-file content preserved')
  old=open(dest,'rb').read()
  if old!=body.encode() and hashlib.sha256(old).hexdigest()!=p['prior'].get(name): raise Exception('existing content changed')
for name,body in p['files'].items():
 dest=os.path.join(root,name);os.makedirs(os.path.dirname(dest),exist_ok=True)
 fd,tmp=tempfile.mkstemp(dir=os.path.dirname(dest))
 with os.fdopen(fd,'w') as f:f.write(body)
 os.chmod(tmp,0o644);os.replace(tmp,dest)
`;
async function ownDirectory(to,files,prior,d){
  const remote=/^([a-zA-Z][\w.-]*):(.+)$/.exec(to);
  if(remote){insist(path.posix.isAbsolute(remote[2])&&remote[2]!=='/','GOOGLE_WEBSITE_TARGET','Use an absolute web directory');await d.feed('ssh',[remote[1],`python3 -c ${quote(remoteWrite)} ${quote(remote[2])}`],{input:JSON.stringify({files,prior}),timeout:60000});return;}
  const root=path.resolve(to);insist(root!==path.parse(root).root,'GOOGLE_WEBSITE_TARGET','Choose the website directory');fs.mkdirSync(root,{recursive:true});
  for(const [name,body]of Object.entries(files)){const dest=path.join(root,name);if(fs.existsSync(dest)){insist(fs.lstatSync(dest).isFile()&&!fs.lstatSync(dest).isSymbolicLink(),'GOOGLE_WEBSITE_CONTENT_CHANGED','Existing non-file website entries are preserved');const old=fs.readFileSync(dest);insist(old.equals(Buffer.from(body))||hash(old)===prior[name],'GOOGLE_WEBSITE_CONTENT_CHANGED','Existing website content is preserved; choose another directory or review the changes');}}
  for(const [name,body]of Object.entries(files)){const dest=path.join(root,name);fs.mkdirSync(path.dirname(dest),{recursive:true});const tmp=path.join(path.dirname(dest),'.publish-'+crypto.randomUUID());fs.writeFileSync(tmp,body,{mode:0o644,flag:'wx'});fs.renameSync(tmp,dest);}
}
async function github(d,method,route,body){
  const dir=fs.mkdtempSync(path.join(os.tmpdir(),'signin-public-pages-'));try{
    const args=['api','--hostname','github.com','--method',method,'-H','X-GitHub-Api-Version: 2026-03-10',route];if(body){const file=path.join(dir,'input.json');writeNew(file,body);args.push('--input',file);}
    let result;try{result=await d.execute('gh',args);}catch(e){if(method==='GET'&&/HTTP 404/.test(e.stderr||e.message))return null;if(/401|not logged|auth login|ENOENT/i.test(`${e.stderr||''} ${e.message||''}`))throw new Refusal('GOOGLE_WEBSITE_GITHUB_SIGN_IN','Sign into GitHub and authorize the GitHub CLI on the person’s screen. Creating an account, entering credentials and granting OAuth access stay with the person; never paste codes into chat.',{signUp:'https://github.com/signup',guide:'https://cli.github.com/manual/gh_auth_login'});throw new Refusal('GOOGLE_WEBSITE_PROVIDER','The website provider refused the operation; raw output was withheld');}
    try{return result.stdout.trim()?JSON.parse(result.stdout):{};}catch{throw new Refusal('GOOGLE_WEBSITE_PROVIDER','The website provider returned an unreadable response');}
  }finally{fs.rmSync(dir,{recursive:true,force:true});}
}
export async function website(file,name,o={},deps={}){
  const d={root:HOME,prompt:promptOnScreen,execute:run,feed,fetcher:fetch,console:consoleStep,...deps},a=accountAt(load(file),name),key=`website.${a.google?.person}`;
  insist(local(a.machine)&&a.google?.project,'GOOGLE_PROJECT_REQUIRED','Use the holder and the person’s recorded project');
  await (deps.guard||privateHolder)(a.machine);
  insist(['authorize','preview','publish','check','apply'].includes(o.phase||'publish'),'GOOGLE_WEBSITE_PHASE','Choose authorize, preview, publish, check or apply');
  let saved;try{saved=JSON.parse(load(file).rulings[key]?.value);}catch{}
  let baseline=JSON.stringify(load(file));
  const unchanged=()=>insist(JSON.stringify(load(file))===baseline,'GOOGLE_ACCOUNT_CHANGED','The account or saved choices changed while publication was being approved');
  const approve=async(message,options={})=>{const answer=await d.prompt('Publish your application information',`${message}\n\nAccount: ${a.google.expectedEmail}\nProject: ${a.google.project}`,options);insist(answer?.allowed,answer?.timeout?'GOOGLE_APPROVAL_UNANSWERED':'GOOGLE_WEBSITE_DECLINED',answer?.timeout?'The publication approval timed out; ask again. Nothing was published':'Publication was declined; no pending public change was made');unchanged();return options.fields&&answer.fields?options.fields.map(f=>answer.fields[f.label]):answer.value;};
  if(o.phase==='authorize'){
    await approve('Open GitHub’s browser authorization for the installed GitHub CLI? The CLI copies its one-time code to your clipboard; you paste it into GitHub yourself and review its requested repository access. Sign-in never enters a code or approves OAuth. If you need an account, create it yourself at https://github.com/signup. Credentials and legal agreements remain yours.',{accept:'Open browser'});
    try{await d.execute('gh',['auth','login','--hostname','github.com','--git-protocol','https','--web','--clipboard','--skip-ssh-key'],{timeout:600000});}
    catch{throw new Refusal('GOOGLE_WEBSITE_GITHUB_SIGN_IN','GitHub authorization did not complete. Finish account creation or authorization in your own browser; no pages were published. CLI output and codes were withheld.');}
    unchanged();const user=await github(d,'GET','user');insist(typeof user?.login==='string'&&/^[a-zA-Z0-9-]+$/.test(user.login),'GOOGLE_WEBSITE_OWNER','GitHub did not prove an account');return {account:name,websiteOwner:user.login,authorized:true,public:false};
  }
  const save=async plan=>{unchanged();await remember(file,key,JSON.stringify(plan));baseline=JSON.stringify(load(file));};
  const probe=async plan=>{const expected=pages(plan);for(const [url,rel]of [[plan.url,'index.html'],[plan.privacyUrl,'privacy/index.html'],[plan.termsUrl,'terms/index.html']]){let response;try{response=await d.fetcher(url,{redirect:'manual',signal:AbortSignal.timeout(15000)});}catch{return false;}if(!response.ok||(await response.text()).trim()!==expected[rel].trim())return false;}return true;};
  if(o.phase==='check'||o.phase==='apply'){
    insist(saved?.project===a.google.project,'GOOGLE_WEBSITE_REQUIRED','Publish this project’s own information pages first');
    const ready=await probe(saved);if(!ready)return {account:name,status:'pending',url:saved.url,next:'Wait for the public host or finish its DNS setup, then check again. Branding was not changed.'};
    saved={...saved,status:'ready'};await save(saved);
    if(o.phase==='check')return {account:name,status:'ready',url:saved.url,privacyUrl:saved.privacyUrl};
    const bridge=d.withBridge||(await import('../lib/bridge-lifecycle.mjs')).withBridge;
    return bridge(file,name,a,'google-website',async()=>{
      const initial=await d.console(file,name,a,{step:'branding'},deps);
      if(!JSON.stringify(initial.content?.data||'').includes('Authorized domain 1'))await d.console(file,name,a,{step:'branding',click:'Add domain'},deps);
      for(const [field,value]of Object.entries({'App name':saved.appName,'User support email':a.google.expectedEmail,'Application home page':saved.url,'Application privacy policy link':saved.privacyUrl,'Application terms of service link':saved.termsUrl,'Authorized domain 1':saved.domain,'Email addresses':saved.contact}))await d.console(file,name,a,{step:'branding',field,value},deps);
      await d.console(file,name,a,{step:'branding',click:'Save'},deps);
      await d.console(file,name,a,{step:'production'},deps);await d.console(file,name,a,{step:'production',click:'Publish app'},deps);return d.console(file,name,a,{step:'production',click:'Confirm'},deps);
    });
  }
  const selected=[...new Set(o.scope?[...identityScopes,...o.scope.split(',')]:saved?.scopes||[...identityScopes,...Object.values(a.google.services).flatMap(s=>s.scopes)])];
  insist(selected.every(s=>s==='openid'||exactScope(s)),'GOOGLE_EXACT_SCOPE','List exact scopes for the information pages');
  let plan={project:a.google.project,appName:o['app-name']||saved?.appName||`${name} personal tools`,contact:o.contact||saved?.contact||a.google.expectedEmail,scopes:selected,repository:o.github||saved?.repository,to:o.to||saved?.to,status:'pending'};
  insist((!!plan.repository)!==(!!plan.to),'GOOGLE_WEBSITE_TARGET','Choose GitHub Pages or your own local/SSH web directory');
  if(plan.repository)insist(/^[a-zA-Z0-9-]+\/[a-zA-Z0-9_.-]+$/.test(plan.repository),'GOOGLE_WEBSITE_TARGET','Use OWNER/REPOSITORY for GitHub Pages');
  let owner=plan.repository?.split('/')[0],repo=plan.repository?.split('/')[1];
  if(owner)insist(repo.toLowerCase()===`${owner}.github.io`.toLowerCase(),'GOOGLE_WEBSITE_TARGET','Use OWNER/OWNER.github.io so the person can publish the domain-verification file at their own site root');
  const defaultURL=owner?`https://${owner}.github.io/${repo.toLowerCase()===`${owner}.github.io`.toLowerCase()?'':repo+'/'}signin-${a.google.project}/`:undefined;
  plan.url=publicURL(o.url||saved?.url||defaultURL).href;plan.privacyUrl=new URL('privacy/',plan.url).href;plan.termsUrl=new URL('terms/',plan.url).href;plan.domain=o['authorized-domain']||saved?.domain||new URL(plan.url).hostname;
  insist(/^[a-z0-9.-]+$/i.test(plan.domain)&&(new URL(plan.url).hostname===plan.domain||new URL(plan.url).hostname.endsWith('.'+plan.domain)),'GOOGLE_WEBSITE_DOMAIN','The authorized domain must contain the chosen website');
  if(!o['verification-file']){
    const values=await approve(`Review the proposed public fields. The next publication approval will identify the public host. These pages disclose the exact scopes:\n${selected.join(', ')}\nApp name | Contact email | Homepage URL | Authorized domain | Hosting target`,{value:[plan.appName,plan.contact,plan.url,plan.domain,plan.repository||plan.to].join(' | '),fields:['App name','Contact email','Homepage URL','Authorized domain','Hosting target'].map((label,i)=>({label,value:[plan.appName,plan.contact,plan.url,plan.domain,plan.repository||plan.to][i]}))});
    const parts=Array.isArray(values)?values:values.split(' | ');insist(parts.length===5&&parts[0].trim()&&parts[0].length<=200&&email(parts[1]),'GOOGLE_WEBSITE_DETAILS','Keep the five public fields separated by |');[plan.appName,plan.contact]=parts;plan.url=publicURL(parts[2]).href;plan.privacyUrl=new URL('privacy/',plan.url).href;plan.termsUrl=new URL('terms/',plan.url).href;plan.domain=parts[3];if(plan.repository)plan.repository=parts[4];else plan.to=parts[4];insist(/^[a-z0-9.-]+$/i.test(plan.domain)&&(new URL(plan.url).hostname===plan.domain||new URL(plan.url).hostname.endsWith('.'+plan.domain)),'GOOGLE_WEBSITE_DOMAIN','The authorized domain must contain the chosen website');if(plan.repository){insist(/^[a-zA-Z0-9-]+\/[a-zA-Z0-9_.-]+$/.test(plan.repository),'GOOGLE_WEBSITE_TARGET','Use your own OWNER/OWNER.github.io repository');[owner,repo]=plan.repository.split('/');insist(repo.toLowerCase()===`${owner}.github.io`.toLowerCase(),'GOOGLE_WEBSITE_TARGET','Use OWNER/OWNER.github.io for domain-root verification');}else insist(plan.to.trim(),'GOOGLE_WEBSITE_TARGET','Choose your own web directory');
  }else {insist(saved?.project===a.google.project,'GOOGLE_WEBSITE_REQUIRED','Publish the site before adding its verification file');insist(!['app-name','contact','scope','github','url','authorized-domain'].some(k=>o[k]),'GOOGLE_VERIFICATION_FILE','A verification upload uses the saved site; change the site separately');plan={...saved};}
  let files=pages(plan),prefix=plan.repository?new URL(plan.url).pathname.slice(1):'';
  if(o['verification-file']){const src=path.resolve(o['verification-file']),stat=fs.lstatSync(src),base=path.basename(src);insist(stat.isFile()&&!stat.isSymbolicLink()&&stat.uid===process.getuid?.()&&(stat.mode&0o077)===0&&/^google[a-zA-Z0-9_-]+\.html$/.test(base)&&stat.size<65536,'GOOGLE_VERIFICATION_FILE','Use the private, unchanged HTML verification file downloaded from Google');const body=fs.readFileSync(src,'utf8');insist(body.trim()===`google-site-verification: ${base}`,'GOOGLE_VERIFICATION_FILE','The file does not match Google’s unchanged HTML verification format');files={[base]:body};prefix='';}
  const preview=path.join(googleHome(file,name,a,d.root),'website-preview-'+crypto.randomUUID());fs.mkdirSync(preview,{mode:0o700});for(const [rel,body]of Object.entries(files)){const dest=path.join(preview,rel);fs.mkdirSync(path.dirname(dest),{recursive:true,mode:0o700});fs.writeFileSync(dest,body,{mode:0o600,flag:'wx'});}
  if(o.phase==='preview')return {account:name,preview,url:plan.url,public:false};
  if(plan.to){const target=o['verification-file']?o.to||plan.to:plan.to;insist(!o['verification-file']||new URL(plan.url).pathname==='/'||o.to,'GOOGLE_VERIFICATION_ROOT','Supply --to for the host root containing the verification file');await approve(`Publish ${Object.keys(files).join(', ')} at ${plan.url} from ${target}? These pages and contact ${plan.contact} will be public. Review the exact files at ${preview}.`,{accept:'Publish'});await ownDirectory(target,files,saved?.files||{},d);}
  else{
    const identity=await github(d,'GET','user');insist(identity?.login?.toLowerCase()===owner.toLowerCase(),'GOOGLE_WEBSITE_OWNER','Use the authenticated person’s own GitHub repository');
    let info=await github(d,'GET',`repos/${plan.repository}`);
    if(!info){await approve(`Create the PUBLIC GitHub repository ${plan.repository} for your own information pages?`,{accept:'Create'});info=await github(d,'POST','user/repos',{name:repo,private:false,auto_init:true,description:`Public information for ${plan.appName}`});}
    insist(info?.private===false&&info.owner?.login?.toLowerCase()===owner.toLowerCase(),'GOOGLE_WEBSITE_OWNER','The repository must be public and owned by the authenticated person');
    const branch=info.default_branch||'main',changed={},ref=await github(d,'GET',`repos/${plan.repository}/git/ref/heads/${encodeURIComponent(branch)}`);
    insist(ref?.object?.sha,'GOOGLE_WEBSITE_BRANCH','The repository branch is not ready; no files were published');
    for(const [rel,body]of Object.entries(files)){
      const relpath=prefix+rel,prior=await github(d,'GET',`repos/${plan.repository}/contents/${relpath}?ref=${encodeURIComponent(ref.object.sha)}`);
      if(prior){const old=Buffer.from(prior.content||'', 'base64');if(old.equals(Buffer.from(body)))continue;insist(hash(old)===saved?.files?.[relpath],'GOOGLE_WEBSITE_CONTENT_CHANGED','Existing repository content was preserved; choose another path or review its edits');}changed[relpath]=body;
    }
    if(Object.keys(changed).length){
      await approve(`Publish ${Object.keys(changed).join(', ')} to PUBLIC ${plan.repository} at ${plan.url}? App: ${plan.appName}; public contact: ${plan.contact}. Review the exact files at ${preview}.`,{accept:'Publish'});
      const commit=await github(d,'GET',`repos/${plan.repository}/git/commits/${ref.object.sha}`);
      const tree=await github(d,'POST',`repos/${plan.repository}/git/trees`,{base_tree:commit.tree.sha,tree:Object.entries(changed).map(([rel,body])=>({path:rel,mode:'100644',type:'blob',content:body}))});
      const revision=await github(d,'POST',`repos/${plan.repository}/git/commits`,{message:'Publish personal application information',tree:tree.sha,parents:[ref.object.sha]});await github(d,'PATCH',`repos/${plan.repository}/git/refs/heads/${encodeURIComponent(branch)}`,{sha:revision.sha,force:false});
    }
    const site=await github(d,'GET',`repos/${plan.repository}/pages`);
    if(!site){await approve(`Enable PUBLIC GitHub Pages for ${plan.repository} from ${branch}?`,{accept:'Enable'});await github(d,'POST',`repos/${plan.repository}/pages`,{source:{branch,path:'/'},build_type:'legacy'});}
    else insist(site.source?.branch===branch&&site.source?.path==='/','GOOGLE_WEBSITE_PAGES_SOURCE','Existing Pages source is preserved; use a repository publishing its root from the expected branch');
    if(new URL(plan.url).hostname!==`${owner.toLowerCase()}.github.io`){await approve(`Point this Pages site at your OWN domain ${new URL(plan.url).hostname}? You must own it and configure its DNS.`,{accept:'Set domain'});await github(d,'PUT',`repos/${plan.repository}/pages`,{cname:new URL(plan.url).hostname,source:{branch,path:'/'}});}
  }
  plan.files={...(saved?.files||{}),...Object.fromEntries(Object.entries(files).map(([rel,body])=>[prefix+rel,hash(body)]))};if(!o['verification-file'])plan.status=await probe(plan)?'ready':'pending';else plan.status=saved.status;
  await save(plan);return {account:name,status:plan.status,url:plan.url,privacyUrl:plan.privacyUrl,preview,public:true,...(o['verification-file']?{verificationURL:new URL(path.basename(o['verification-file']),new URL(plan.url).origin+'/').href}:{}),next:plan.status==='ready'?'Apply Branding and publish through google website --phase apply.':'Wait for Pages or finish DNS, then use google website --phase check. No Google publishing was attempted.'};
}
