// Generic public feed mechanics shared by the scanner and OpenCLI adapters.
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
import {publicFetch} from './public-feed.mjs';

const defaults=JSON.parse(readFileSync(new URL('./defaults.json',import.meta.url),'utf8')).scan;
const at=(object,path)=>String(path||'').split('.').filter(Boolean).reduce((value,key)=>value?.[key],object);

export function htmlToText(html){
  if(!html)return null;
  const entities=s=>s.replace(/&(#x[0-9a-f]+|#\d+|amp|lt|gt|quot|apos|nbsp);/gi,(_,e)=>e[0]==='#'?
    String.fromCodePoint(e[1].toLowerCase()==='x'?parseInt(e.slice(2),16):+e.slice(1)):
    ({amp:'&',lt:'<',gt:'>',quot:'"',apos:"'",nbsp:' '})[e.toLowerCase()]);
  let text=/&lt;[a-z/]/i.test(html)?entities(html):html;
  text=text.replace(/<(br|\/p|\/div|\/li|\/h[1-6])[^>]*>/gi,'\n').replace(/<li[^>]*>/gi,'- ').replace(/<[^>]+>/g,'');
  return entities(text).replace(/[ \t]+/g,' ').replace(/ *\n */g,'\n').replace(/\n{3,}/g,'\n\n').trim()||null;
}

export function parseCustom(json,recipe){
  const rows=at(json,recipe.items),paths=recipe.fields||{title:recipe.title,url:recipe.link,location:recipe.location};
  if(!Array.isArray(rows)||!paths.title||!paths.url)throw Error('Feed recipe needs an array and title/url paths');
  return rows.map(row=>Object.fromEntries(Object.entries(paths).map(([key,path])=>{
    const value=at(row,path);return [key,key==='description'&&recipe.description_html?htmlToText(value):value??null];
  })));
}

export async function readFeed(recipe,{root=process.env.CAREER_HOME||'.',settings={},fetch=publicFetch,parser:providedParser}={}){
  if(!recipe?.url||recipe.needs_mapping)throw Object.assign(Error('An observed public feed mapping is required'),{code:'ADAPTER_FEED_MAPPING_REQUIRED'});
  const config={...defaults,...settings},jobs=[],paging=recipe.pagination;
  const size=paging?.size||config.page_size,maxPages=paging?.max_pages||config.max_pages;
  let cursor=paging?.start??0;
  for(let page=0;page<(paging?maxPages:1);page++){
    const url=new URL(recipe.url),body=structuredClone(recipe.body);
    if(paging?.parameter){
      if(paging.in==='body'){
        if(!body||typeof body!=='object')throw Error('Pagination requires an object body');body[paging.parameter]=cursor;
      }else url.searchParams.set(paging.parameter,cursor);
    }
    const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),config.fetch_timeout_ms);
    let json;
    try{
      const response=await fetch(url.href,{method:recipe.method||'GET',headers:recipe.headers,signal:controller.signal,
        ...(body===undefined?{}:{body:JSON.stringify(body)})});
      if(!response.ok)throw Error('HTTP '+response.status);json=await response.json();
    }finally{clearTimeout(timer);}
    let parser=providedParser;
    if(!parser&&recipe.parser){
      const path=resolve(root,recipe.parser),base=resolve(root);
      if(!path.startsWith(base+'/'))throw Error('Feed parsers belong in their adapter directory');
      parser=(await import(pathToFileURL(path).href)).default;
    }
    const rows=parser?await parser(json,recipe):parseCustom(json,recipe);
    if(!Array.isArray(rows))throw Error('A feed parser must return named posting objects');
    for(const row of rows){
      if(!row.title||!row.url)throw Error('Unreadable feed row: title and URL are required');
      row.url=new URL(row.url,recipe.base_url||recipe.url).href;jobs.push(row);
    }
    if(!paging||!rows.length||(paging.total&&jobs.length>=at(json,paging.total))||(!paging.next&&rows.length<size))return jobs;
    const next=paging.next?at(json,paging.next):cursor+(paging.increment||size);
    if(next==null||next===cursor)return jobs;cursor=next;
  }
  throw Error('Feed page limit reached; no partial scan was saved');
}
