"""Recognized public schema reads rendered as account-free OpenCLI commands.

Source is inspected as AST data only. Changed definitions remain pending; no
source initializer, network reader, browser code or credential access is run.
"""
from __future__ import annotations

import ast
import hashlib
import html.entities
import json

from site_adapters import identifier


_HASHES = {
    'apply_lever': {
        '_Node': 'f2a3d4da93536a9bf09c04dc6d25a3609a3335623cee738445334e75a4c016b6',
        '_Tree': 'ba0e98e1f23a266c8ee96fa85970bfe3c95970db981c58be79ff5ae1b3e8c772',
        'public_fields': 'a5fb315aa9f728c06cc3c53834827432a9da3b89925e8e76011a6d4e3f97d30a',
        'fetch_form': 'dc65398155bee8072435348e98be94361b7520473b7ee1553c0ad0a5c7b7179f'},
    'lever_page': {'application_url': '82c58c84d08aaf237105635a7dd395b900d5caa6ce1c80d5b185c747afe3c425'},
    'workable_page': {
        'API': '2168e6d6593106764c82e49baf9e92962719e1ca82eabee419927a7ad3be213d',
        'api_fields': 'cb9f6168457484f552a8ef0037b9d68fe4a58c555c28c2f533c4964a6542f8c7'},
    'apply_smartrecruiters': {'oneclick_url': 'aa529bd340d03076ab0e0a61cb30a5c0ccee280de3ac1f432cf8701871151d93'},
    'apply': {
        'OPTION_KINDS': 'ca9cad7492a2f30a1b1bdf2dcfddf271a175ba912a211ab86618d9477d30fea4',
        'norm_label': '0cffa0dc86a5d2d03361cb3d17a087870fc5051a0ba1f2cbef4ca7f172904fbb',
        'GH_API': '2e9cd9ee7a2087674f394856067e70c1b56edaafdfcd23cb37b7ec7e0ba7e186',
        'GH_KIND': '0a416a14fb90948a49c7da36f3341e1b4b4a3716e45dcf08821e8ebec41e9294',
        'GH_SKIP': '2f9a315c918c0fd1e63f1dbc33cb8fd992fbd94d00aed28bd2396d62baeb681d',
        'GH_EEO_LABEL': '95ee74bf69d5132e30d8f1617abae6939f5ee078c78370fc4ecccc490e7eaa6c',
        'fetch_greenhouse_schema': 'ba61baf9492cff97f37a021f05940a79b0e1271465c81daa23b7403e42dc18c2',
        'greenhouse_fields': '41be4b5186e060b47162befc01edcc467a1253f2963c9057a020220edb23532f',
        'merge_greenhouse_fields': 'fb9fdb07305c33010fcef06487d174f45a10194dd3ab1a14ce2911282bae00e9',
        'ASHBY_GRAPHQL': '49a3088a6fdb5e6e2f47563da2eacf154e7e89072338aa0d2f9a7220d38f8689',
        'ASHBY_QUERY': '3c30edbb2345570a99b12645716af0c2b8fac3a296e83dfda8d34042910a3870',
        'ASHBY_URL_RX': '32ec4381396944833d60819230f5193918ae6fd5c89e3b53e99b890903e98c5d',
        'fetch_ashby_form': 'e24c43bd7861f841be63f305bbb54c46189575ac3a70cf8088feb839bc2dd14d'}
}
_SITES = {
    'lever': {'apply_lever': ['_Node', '_Tree', 'public_fields', 'fetch_form'], 'lever_page': ['application_url']},
    'workable': {'workable_page': ['API', 'api_fields']},
    'smartrecruiters': {'apply_smartrecruiters': ['oneclick_url']},
    'greenhouse': {'apply': ['GH_API', 'GH_KIND', 'GH_SKIP', 'GH_EEO_LABEL', 'OPTION_KINDS', 'norm_label',
                           'fetch_greenhouse_schema', 'greenhouse_fields', 'merge_greenhouse_fields']},
    'ashby': {'apply': ['ASHBY_GRAPHQL', 'ASHBY_QUERY', 'ASHBY_URL_RX', 'fetch_ashby_form']}
}


def _definitions(tree):
    result = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            result[node.name] = node
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                if isinstance(target, ast.Name):
                    result[target.id] = node
    return result


def render_site_reads(source, site):
    """Return a statically matched schema command and symbol-specific proof.

    ``source`` implements Source.module/constant from site_adapter_import. Files
    are relative to the adapter layer. Unknown sites have no command; missing or
    changed known definitions leave a pending entry and retire no symbols.
    """
    identifier(site)
    output = dict(files={}, command=None, source_modules=[], proof=[], replacements={}, pending=[])
    if site not in _SITES:
        return output
    nodes = {}
    for module, names in _SITES[site].items():
        try:
            definitions = _definitions(source.module(module)['tree'])
        except FileNotFoundError:
            output['pending'].append(dict(site=site, source=module+'.py', definitions=names,
                reason='The public schema source is missing.'))
            continue
        output['source_modules'].append(module+'.py')
        for name in names:
            node = definitions.get(name)
            fingerprint = hashlib.sha256(ast.unparse(node).encode()).hexdigest() if node else None
            if fingerprint != _HASHES[module][name]:
                output['pending'].append(dict(site=site, source=module+'.py', definitions=[name],
                    reason='The public schema definition differs from its recognized executable port.'))
            else:
                nodes[module, name] = node
    if output['pending']:
        return output
    values = {}
    for (module, name), node in nodes.items():
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            values[name] = source.constant(module, name)
        else:
            output['replacements'].setdefault(module+'.py', []).append(name)
            output['proof'].append(dict(source=module+'.py', symbol=name,
                source_sha256=hashlib.sha256(ast.unparse(node).encode()).hexdigest(), status='verified',
                proof=['test_site_schema_reads.py::test_public_source_schema_command['+site+']']))
    # Sort sets read as static lists so generated files do not depend on hash seeds.
    for name in ('GH_SKIP', 'OPTION_KINDS'):
        if name in values:
            values[name] = sorted(values[name])
    constants = 'const CONFIG = '+json.dumps(values, ensure_ascii=True)+';\n'
    if site == 'lever':
        constants += 'const ENTITIES = '+json.dumps(html.entities.html5, ensure_ascii=True)+';\n'
    metadata = dict(site=site, name='source-schema', browser=False, access='read', navigateBefore=False,
        description='Read the observed public application schema without an account.', args=[
            dict(name='public-core', type='string', required=True, help='Shared publicFetch module URL'),
            dict(name='helper', type='string', default='schema', help='Original source helper name or schema'),
            dict(name='input', type='string', default='{}', help='JSON arguments for the public schema read')])
    script = "import {cli} from '@jackwener/opencli/registry';\n"+constants+_COMMON+_PROGRAMS[site]
    script += '\ncli({...'+json.dumps(metadata)+''',func:async(args)=>{
      const input=JSON.parse(args.input);
      if(!input || typeof input!=='object' || Array.isArray(input))throw Error('Supply a JSON argument object');
      const {publicFetch}=await import(args['public-core']);
      if(typeof publicFetch!=='function')throw Error('The public core must export publicFetch');
      return run(args.helper,input,publicFetch);
    }});\n'''
    notes = ('# Public application schema\n\n'
        'Run `source-schema --helper schema --input JSON` through OpenCLI. The caller supplies '
        '`--public-core` from the installed public request core. No account or browser is used. '
        'Only the observed endpoint and request shape are supported. A schema is discovery evidence; '
        'the current browser read must still verify the actual form before filling or submission.\n')
    output['files'] = {'source-schema.js': script, 'source-schema-notes.md': notes}
    output['notes'] = ['source-schema-notes.md']
    output['command'] = dict(name='source-schema', site=site, browser=False, access='read', transport='public',
        help=metadata['description'], public_core=True)
    return output


_COMMON = r'''
const object=value=>value!==null && typeof value==='object' && !Array.isArray(value);
const truth=value=>Array.isArray(value)?value.length>0:object(value)?Object.keys(value).length>0:!!value;
const pystr=value=>value===null?'None':value===true?'True':value===false?'False':String(value);
const fail=message=>{throw Object.assign(Error(message),{code:'ADAPTER_SCHEMA_INPUT'});};
const string=(value,name)=>typeof value==='string'?value:fail('Supply '+name+' as a string');
const quote=value=>encodeURIComponent(value).replace(/[!'()*]/g,c=>'%'+c.charCodeAt(0).toString(16).toUpperCase()).replace(/%2F/gi,'/');
async function request(fetch,url,init,timeout){
  const response=await fetch(url,{...init,signal:AbortSignal.timeout(timeout)});
  if(!response.ok)throw Error('Public schema HTTP '+response.status);
  return response;
}
'''

_LEVER = r'''
function application_url(url){
  const match=(url||'').match(/https?:\/\/(jobs\.(?:eu\.)?lever\.co)\/([^/?#]+)\/([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})/i);
  return match?`https://${match[1]}/${match[2]}/${match[3]}/apply`:null;
}
function unescape(value){
  return value.replace(/&(#(?:[xX][0-9a-fA-F]+|[0-9]+);?|[^\t\n\f <&#;]{1,32};?)/g,(whole,part)=>{
    if(part[0]==='#'){
      const number=parseInt(part.replace(/^#(?:[xX])?/,''),/^#[xX]/.test(part)?16:10);
      const replacements={0:65533,13:13,128:8364,130:8218,131:402,132:8222,133:8230,134:8224,135:8225,136:710,137:8240,138:352,139:8249,140:338,142:381,145:8216,146:8217,147:8220,148:8221,149:8226,150:8211,151:8212,152:732,153:8482,154:353,155:8250,156:339,158:382,159:376};
      if(number>0x10ffff || number>=0xd800&&number<=0xdfff)return '\uFFFD';
      if(Object.hasOwn(replacements,number))return String.fromCodePoint(replacements[number]);
      if(number>=1&&number<=8 || number===11 || number>=14&&number<=31 || number>=127&&number<=159 || number>=0xfdd0&&number<=0xfdef || (number&0xffff)>=0xfffe)return '';
      return String.fromCodePoint(number);
    }
    for(let length=part.length;length>0;length--)if(Object.hasOwn(ENTITIES,part.slice(0,length)))return ENTITIES[part.slice(0,length)]+part.slice(length);
    return whole;
  });
}
class Node {
  constructor(tag,attrs={},parent=null){Object.assign(this,{tag,attrs,parent,kids:[],text:[]});}
  *walk(){for(const child of this.kids){yield child;yield*child.walk();}}
  find_all(predicate){return [...this.walk()].filter(predicate);}
  classes(){return (this.attrs.class||'').split(/\s+/).filter(Boolean);}
  inner_text(skip){return [...this.text,...this.kids.filter(child=>!skip||!skip(child)).map(child=>child.inner_text(skip))].join(' ').replace(/\s+/g,' ').trim();}
}
function tree(html){
  const root=new Node('#root');let current=root,index=0;
  const voids=new Set(['input','br','img','meta','link','hr','source','area','col','embed','wbr','base','param','track']);
  const close=tag=>{let node=current;while(node!==root&&node.tag!==tag)node=node.parent;if(node!==root)current=node.parent;};
  while(index<html.length){
    if(current.tag==='script'||current.tag==='style'){
      const end=new RegExp('</'+current.tag+'\\s*>','ig');end.lastIndex=index;
      const match=end.exec(html);if(!match)break;close(current.tag);index=end.lastIndex;continue;
    }
    if(html.startsWith('<!--',index)){const end=html.indexOf('-->',index+4);index=end<0?html.length:end+3;continue;}
    if(html[index]==='<'){
      const endTag=/^<\/\s*([a-zA-Z][\w:-]*)[^>]*>/.exec(html.slice(index));
      if(endTag){close(endTag[1].toLowerCase());index+=endTag[0].length;continue;}
      const tag=/^<([a-zA-Z][\w:-]*)(?=[\s/>])/.exec(html.slice(index));
      if(tag){
        let end=index+tag[0].length,quote=null;
        for(;end<html.length;end++){const c=html[end];if(quote){if(c===quote)quote=null;}else if(c==='"'||c==="'")quote=c;else if(c==='>')break;}
        if(end>=html.length)break;
        const attributes={},body=html.slice(index+tag[0].length,end),attribute=/([^\s=/'">]+)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]*)))?/g;
        let match;while((match=attribute.exec(body)))attributes[match[1].toLowerCase()]=match[2]!==undefined?unescape(match[2]):match[3]!==undefined?unescape(match[3]):match[4]!==undefined?unescape(match[4]):null;
        const name=tag[1].toLowerCase(),node=new Node(name,attributes,current);current.kids.push(node);
        if(!voids.has(name))current=node;if(/\/\s*$/.test(body))close(name);index=end+1;continue;
      }
      if(/^<!|^<\?/.test(html.slice(index))){const end=html.indexOf('>',index+2);index=end<0?html.length:end+1;continue;}
    }
    let end=html.indexOf('<',index+1);if(end<0)end=html.length;current.text.push(unescape(html.slice(index,end)));index=end;
  }
  return root;
}
function public_fields(html){
  const root=tree(html),templates=new Map(),out=[],seen=new Set();
  for(const node of root.find_all(node=>node.tag==='input'&&(node.attrs.name||'').endsWith('[baseTemplate]'))){
    try{templates.set(node.attrs.name.slice(0,-14),JSON.parse(node.attrs.value||''));}catch{}
  }
  for(const li of root.find_all(node=>node.tag==='li'&&node.classes().includes('application-question'))){
    const inputs=li.find_all(node=>['input','select','textarea'].includes(node.tag)&&node.attrs.name&&!['hidden','submit','button'].includes((node.attrs.type||'').toLowerCase()));
    if(!inputs.length||seen.has(inputs[0].attrs.name))continue;
    const element=inputs[0],name=element.attrs.name,type=(element.attrs.type||element.tag).toLowerCase();seen.add(name);
    const labelNode=li.find_all(node=>node.classes().includes('application-label'))[0];
    let label=labelNode?labelNode.inner_text(child=>child.classes().includes('required')):'',required=li.find_all(node=>node.classes().includes('required')&&node.tag==='span').length>0||inputs.some(node=>Object.hasOwn(node.attrs,'required'));
    const match=/^(cards\[[^\]]+\])\[field(\d+)\]$/.exec(name),card=match?templates.get(match[1]):null;
    const field=truth(card)?(card.fields||[])[Number(match[2])]:null;
    if(truth(card)&&field===undefined)throw Error('Observed card field index is outside its template');
    const boxes=inputs.filter(node=>node.attrs.name===name);
    let texts=boxes.map(node=>(node.parent?.tag==='label'?node.parent.inner_text():'')||node.attrs.value||'');
    if(truth(field)){label=(field.text||label).trim();required=truth(field.required);texts=(field.options||[]).map(option=>option.text??'');if(!texts.length)texts=boxes.map(node=>(node.parent?.tag==='label'?node.parent.inner_text():'')||node.attrs.value||'');}
    const widget=type==='file'?'file':type==='radio'?'radio':type==='checkbox'?(boxes.length<=1?'checkbox':'checkbox_group'):element.tag==='select'?'select':element.tag==='textarea'?'textarea':element.classes().includes('location-input')?'typeahead':'text';
    if(element.tag==='select')texts=element.find_all(node=>node.tag==='option').map(node=>node.inner_text());
    if(widget==='checkbox'&&!label)label=texts[0]||'';
    const result={fid:'name:'+name,aid:name,label,widget,required,value:'',refs:{},options:['radio','checkbox','checkbox_group','select'].includes(widget)?texts.map(text=>({text,checked:false})):[],section:(card?.text||'').trim()};
    if(widget==='checkbox'&&texts.length)result.box_text=texts[0];out.push(result);
  }
  return out;
}
async function fetch_form(target,fetch){
  const url=application_url(target);if(!url)return null;
  try{return await (await request(fetch,url,{headers:{'User-Agent':'Mozilla/5.0 career-harness/apply_lever.py'}},15000)).text();}catch{return null;}
}
async function run(helper,input,fetch){
  if(helper==='application_url')return application_url(string(input.url,'url'));
  if(helper==='public_fields')return public_fields(string(input.page_html,'page_html'));
  if(!['schema','fetch_form'].includes(helper))return fail('Unknown schema helper');
  const html=await fetch_form(string(input.target??input.url,'target'),fetch);
  return helper==='fetch_form'?html:html===null?null:{html,fields:public_fields(html)};
}
'''

_WORKABLE = r'''
async function api_fields(input,fetch){
  let data=input.data;
  if(data===null||data===undefined){
    const sc=string(input.sc,'sc');if(!/^[A-Za-z0-9_-]+$/.test(sc))return fail('Supply the observed job shortcode');
    try{data=await (await request(fetch,CONFIG.API.replace('{sc}',sc),{headers:{Accept:'application/json','User-Agent':'career-harness/apply_workable.py'}},8000)).json();}catch{return null;}
  }
  const out=[];
  for(const section of data||[])for(const field of section.fields||[]){
    let options=(truth(field.options)?field.options:field.choices||[]).filter(object).map(option=>pystr(option.name||option.label||option.body||option.value||'').trim());
    if(field.type==='boolean'&&!options.length)options=['Yes','No'];
    out.push({id:field.id??null,label:(field.label||'').trim(),required:truth(field.required),type:field.type??null,section:section.name||'',options:options.filter(Boolean),group:field.type==='group'?(field.fields||[]).map(item=>item.id??null):null});
  }
  return out;
}
async function run(helper,input,fetch){if(!['schema','api_fields'].includes(helper))return fail('Unknown schema helper');return api_fields(input,fetch);}
'''

_SMARTRECRUITERS = r'''
async function oneclick_url(url,fetch){
  let match=(url||'').match(/jobs\.smartrecruiters\.com\/oneclick-ui\/company\/[^/]+\/publication\/[0-9a-f-]{36}/);
  if(match)return 'https://'+match[0];
  match=(url||'').match(/jobs\.smartrecruiters\.com\/([^/?#]+)\/(\d+)/);if(!match)return null;
  const response=await request(fetch,`https://api.smartrecruiters.com/v1/companies/${match[1]}/postings/${match[2]}`,{headers:{'User-Agent':'career-harness/apply_smartrecruiters.py'}},15000);
  const uuid=(await response.json()).uuid;
  return truth(uuid)?`https://jobs.smartrecruiters.com/oneclick-ui/company/${match[1]}/publication/${uuid}`:null;
}
async function run(helper,input,fetch){if(!['schema','oneclick_url'].includes(helper))return fail('Unknown schema helper');return oneclick_url(string(input.url,'url'),fetch);}
'''

_GREENHOUSE = r'''
const norm_label=value=>pystr(value||'').replace(/\u00a0/g,' ').toLowerCase().replace(/\(required\)|\(optional\)|\*/g,' ').replace(/\s+/g,' ').trim();
function greenhouse_fields(data){
  const out=[];
  function add(name,label,type,required,values){
    if(!truth(name)||CONFIG.GH_SKIP.includes(name)||type==='input_hidden'||out.some(field=>field.key===name))return;
    let kind=CONFIG.GH_KIND[type||'']||'text';if(kind==='text'&&name==='email')kind='email';else if(kind==='text'&&name==='phone')kind='tel';
    let options=values.map(value=>pystr(value).trim()).filter(Boolean).map(label=>({label,selector:null,nth:null}));
    if(type==='boolean'&&!options.length)options=['Yes','No'].map(label=>({label,selector:null,nth:null}));
    out.push({key:name,label:(label||'').replace(/\s*\*+\s*$/,'').trim(),kind,required:truth(required),selector:'#'+name,options,value:'',section:'',options_source:options.length?'api':null,multi:(type||'').includes('multi')});
  }
  for(const question of data.questions||[])for(const field of question.fields||[])add(field.name,question.label,field.type,question.required,(field.values||[]).map(value=>value.label??null));
  for(const block of data.compliance||[])for(const question of block.questions||[])for(const field of question.fields||[])add(field.name,CONFIG.GH_EEO_LABEL[field.name]??question.label,field.type,question.required,(field.values||[]).map(value=>value.label??null));
  const demographic=data.demographic_questions||{};
  for(const question of (object(demographic)?demographic.questions:demographic)||[])add('demographic_'+pystr(question.id??null),question.label,'multi_value_single_select',question.required,(question.answer_options||[]).map(answer=>answer.label??null));
  return out;
}
function merge_greenhouse_fields(page,fields){
  const byKey=new Map(fields.map(field=>[field.key,field])),byLabel=new Map(fields.filter(field=>truth(field.label)).map(field=>[norm_label(field.label),field])),used=new Set();let count=0;
  for(const field of page){
    const api=byKey.get(field.key)||byLabel.get(norm_label(field.label));if(!api)continue;
    used.add(api.key);field.required=truth(field.required)||api.required;if(!truth(field.label))field.label=api.label;
    if(!truth(field.options)&&truth(api.options)&&CONFIG.OPTION_KINDS.includes(field.kind)){field.options=api.options.map(option=>({...option}));field.options_source='api';count++;}
  }
  return {matched:used.size,options_from_api:count,api_only:fields.filter(field=>!used.has(field.key)).map(field=>field.label||field.key)};
}
async function fetch_greenhouse_schema(input,fetch){
  const url=CONFIG.GH_API.replace('{token}',quote(string(input.token,'token'))).replace('{job}',quote(string(input.job_id,'job_id')));
  try{const data=await (await request(fetch,url,{headers:{Accept:'application/json','User-Agent':'career-harness/apply.py'}},8000)).json();return object(data)&&truth(data.questions)?data:null;}catch{return null;}
}
async function run(helper,input,fetch){
  if(helper==='norm_label')return norm_label(input.s);
  if(helper==='greenhouse_fields')return greenhouse_fields(input.data);
  if(helper==='merge_greenhouse_fields')return merge_greenhouse_fields(input.page_fields,input.gh);
  if(!['schema','fetch_greenhouse_schema'].includes(helper))return fail('Unknown schema helper');
  const schema=await fetch_greenhouse_schema(input,fetch);if(helper==='fetch_greenhouse_schema'||schema===null)return schema;
  const fields=greenhouse_fields(schema),result={schema,fields};
  if(input.page_fields){result.merge=merge_greenhouse_fields(input.page_fields,fields);result.page_fields=input.page_fields;}
  return result;
}
'''

_ASHBY = r'''
async function fetch_ashby_form(url,fetch){
  const match=new RegExp('^(?:'+CONFIG.ASHBY_URL_RX.pattern+')',CONFIG.ASHBY_URL_RX.flags).exec(url||'');if(!match)return null;
  const body=JSON.stringify({operationName:'ApiJobPosting',query:CONFIG.ASHBY_QUERY,variables:{organizationHostedJobsPageName:match[1],jobPostingId:match[2]}});
  try{
    const data=await (await request(fetch,CONFIG.ASHBY_GRAPHQL,{method:'POST',body,headers:{'Content-Type':'application/json','User-Agent':'career-harness/apply.py'}},10000)).json();
    const job=(object(data)?data.data:null)?.jobPosting;return object(job)&&truth(job.applicationForm)?job:null;
  }catch{return null;}
}
async function run(helper,input,fetch){if(!['schema','fetch_ashby_form'].includes(helper))return fail('Unknown schema helper');return fetch_ashby_form(string(input.url,'url'),fetch);}
'''

_PROGRAMS = dict(lever=_LEVER, workable=_WORKABLE, smartrecruiters=_SMARTRECRUITERS,
                 greenhouse=_GREENHOUSE, ashby=_ASHBY)
