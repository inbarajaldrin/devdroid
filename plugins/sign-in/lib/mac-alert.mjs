import {readFileSync} from 'node:fs';

// Each plugin ships its renderer so separate installations have no runtime dependency.
export const MAC_ALERT = readFileSync(new URL('./mac-alert.applescript',import.meta.url),'utf8');

// A friendly label replaces its following URL; UTF-16 offsets match NSString's link ranges.
export function alertContent(message){
  const lines=String(message).replace(/\r\n?/g,'\n').trim().split('\n'),question=lines.shift()||'',rest=lines.join('\n').trim().split('\n'),links=[];
  let body='';
  for(let i=0;i<rest.length;i++){
    const label=rest[i],next=rest[i+1]?.trim();let url;
    if(label.trim()&&next&&/^https?:\/\/\S+$/i.test(next)&&!/^https?:\/\//i.test(label.trim()))try{url=new URL(next).href;}catch{}
    if(body)body+='\n';
    if(url){links.push({url,start:body.length,length:label.length});body+=label;i++;}else body+=label;
  }
  return {question,body,links};
}

export async function macAlert(title,message,{buttons,fields=[],seconds,deliberate=true,placement='center',bounds,execute,signal}){
  const {stdout}=await execute('osascript',['-e',MAC_ALERT,title,message,JSON.stringify({buttons,fields,seconds,deliberate,placement,...(bounds?{bounds}:{}),...alertContent(message)})],{timeout:(seconds+30)*1000,signal});
  let result;try{result=JSON.parse(stdout);}catch{throw Error('Unreadable native alert result');}
  if(!result||!['accepted','cancel','timeout','too-fast'].includes(result.status)||!Array.isArray(result.values)||result.values.some(v=>typeof v!=='string')||result.status==='accepted'&&(!buttons.some(b=>b.id===result.choice&&b.id!=='cancel')||result.values.length!==fields.length))throw Error('Invalid native alert result');
  return result;
}
