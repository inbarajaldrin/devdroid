import {cli,Strategy} from '@jackwener/opencli/registry';
import {createHash} from 'node:crypto';
import {fileURLToPath} from 'node:url';
import {grabcadRead} from './site.js';

const library='https://grabcad.com/library';
const register=opts=>{const command=cli(opts);command.source=fileURLToPath(import.meta.url);return command;};
const fail=(code,message)=>{const e=new Error(message);e.code=code;throw e;};
// The rendered library submits search as a POST. Only its observed search payload is a read.
export function readRequest(command,args,request){
  if(command!=='search'||request.method!=='POST'||request.url!=='https://grabcad.com/community/api/v1/models')return false;
  let body;try{body=JSON.parse(request.postData);}catch{body=Object.fromEntries(new URLSearchParams(request.postData));}
  if(!body||Object.keys(body).sort().join(',')!=='page,per_page,query,sort,time')return false;
  return body.sort==='recent'&&body.time==='all_time'&&body.query===args.query&&Number(body.page)===args.page&&(body.per_page===null||Number.isInteger(Number(body.per_page))&&Number(body.per_page)>0&&Number(body.per_page)<=100);
}
export function modelURL(value){
  const url=String(value).includes('://')?String(value):library+'/'+value;
  let u;try{u=new URL(url);}catch{fail('INVALID_MODEL_URL','Use a GrabCAD Community model URL or slug');}
  if(u.protocol!=='https:'||u.host!=='grabcad.com'||u.username||u.password||!/^\/library\/[\w-]+(?:\/details)?\/?$/.test(u.pathname)||u.pathname.replace(/\/$/,'')==='/library/new'||u.hash||u.search&&!/^\?folder_id=\d+$/.test(u.search))fail('INVALID_MODEL_URL','Use a model URL or slug, with only an observed folder_id query');
  return url;
}
async function readPage(page,mode){
  const data=await page.evaluate('('+grabcadRead.toString()+')('+JSON.stringify(mode)+')');
  if(data.challenged)fail('CHALLENGE','Complete the challenge by hand; stop here');
  if(!data.authenticated)fail('LOGIN_REQUIRED','Sign in by hand through sign-in');
  if(mode==='search'&&!data.models?.length&&!data.empty_message)fail('PAGE_UNAVAILABLE','The authenticated search results did not render; inspect the page');
  return data;
}
const base={site:'grabcad',domain:'grabcad.com',strategy:Strategy.COOKIE,browser:true,navigateBefore:false};
register({...base,name:'whoami',access:'read',description:'Read the signed-in community UI',func:async page=>{
  await page.goto(library);const state=await page.evaluate('('+grabcadRead.toString()+')("status")');
  if(state.challenged)fail('CHALLENGE','Complete the challenge by hand');
  return {logged_in:state.authenticated,url:state.url};
}});
register({...base,name:'search',access:'read',description:'Search community models',args:[{name:'query',positional:true,default:''},{name:'page',type:'int',default:1},{name:'limit',type:'int',default:24}],func:async(page,args)=>{
  if(args.page<1||args.limit<1||args.limit>100)fail('INVALID_ARGUMENT','Page must be positive; limit must be 1–100');
  await page.goto(library+'?'+new URLSearchParams({page:args.page,time:'all_time',sort:'recent',query:args.query}));
  const data=await readPage(page,'search');data.models=data.models.slice(0,args.limit);return data;
}});
// Folder traversal and menu preparation dispatch rendered UI handlers and use the login's library grant.
register({...base,name:'files',access:'write',description:'List model files; descend exact folders and optionally prepare an exact download',args:[{name:'model',positional:true,required:true},{name:'folder',help:'Exact folder name or JSON array of names for nested folders'},{name:'file',help:'Exact filename to prepare for sign-in download'}],func:async(page,args)=>{
  await page.goto(modelURL(args.model));let model=await readPage(page,'model');
  const folders=args.folder?(args.folder.startsWith('[')?JSON.parse(args.folder):[args.folder]):[];
  if(!Array.isArray(folders)||!folders.every(v=>typeof v==='string'))fail('INVALID_ARGUMENT','folder needs a name or JSON array of names');
  for(const name of folders){
    const matches=model.folders.filter(f=>f.name===name);
    if(matches.length!==1)fail('FOLDER_NOT_FOUND','Choose an exact folder name from files');
    await page.evaluate(index=>document.querySelector('[data-grabcad-folder="'+index+'"]').click(),matches[0].index);
    await page.evaluate(async(name,previousDepth)=>{
      for(let attempt=0;attempt<30;attempt++){
        const path=[...document.querySelectorAll('[ng-repeat="folder in fileTree.folder_path"] > span')].map(e=>e.textContent.trim());
        if(path.length>previousDepth&&path.at(-1)===name)return true;
        await new Promise(resolve=>setTimeout(resolve,500));
      }
      throw new Error('The selected folder did not finish opening');
    },name,(model.breadcrumbs||[]).length);
    model=await readPage(page,'model');
  }
  if(args.file){
    const matches=model.files.filter(f=>f.name===args.file);
    if(matches.length!==1)fail('FILE_NOT_FOUND','Choose one exact filename from the current folder');
    const chosen=matches[0];
    if(/[\\/]/.test(chosen.name)||['.','..'].includes(chosen.name))fail('INVALID_FILENAME','Unsafe filename');
    await page.evaluate(index=>document.querySelector('[data-grabcad-file="'+index+'"] .dropdown-toggle').click(),chosen.index);
    const selected=await page.evaluate(()=>{
      const links=[...document.querySelectorAll('a[ng-click="downloadFile(file.download_url, file.name)"]')].filter(a=>a.getClientRects().length);
      if(links.length!==1)return false;links[0].setAttribute('data-grabcad-download','selected');return true;
    });
    if(!selected)fail('SITE_CHANGED','No unique rendered Download action for the selected file');
    model.download={filename:chosen.name,click:'[data-grabcad-download="selected"]',source_url:model.url,model_title:model.model_title,author:model.author,author_url:model.author_url,community_upload:true};
  }
  return model;
}});
export function validateDownload(bytes,selection){
  const data=Buffer.from(bytes),start=data.toString('utf8',0,100).trimStart();
  if(!data.length||/^(<!doctype html|<html)/i.test(start))fail('INVALID_DOWNLOAD','Downloaded response is empty or HTML');
  if(/\.(step|stp)$/i.test(selection.filename)&&(!start.startsWith('ISO-10303-21;')||!data.subarray(-1024).includes(Buffer.from('END-ISO-10303-21;'))))fail('INVALID_STEP','Missing STEP header or closing marker');
  return {...selection,click:undefined,captured_at:new Date().toISOString(),bytes:data.length,sha256:createHash('sha256').update(data).digest('hex')};
}
