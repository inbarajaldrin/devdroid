"""Recognized public schema reads rendered as account-free OpenCLI commands.

Source is inspected as AST data only. Changed definitions remain pending; no
source initializer, network reader, browser code or credential access is run.
"""
from __future__ import annotations

import ast
import hashlib
import json

from site_adapters import identifier


_HASHES = {'apply_lever': {'_Node': '14f85e4603ae1fe83703224e06095bfbf11b3c1376eba8d121666147f52b879d',
                 '_Tree': '79f709e45fcd89d3abd927510e583b79c8b518de111d43178384475ba9597c24',
                 'public_fields': '52dfbc7a66f80271306c0a1033821b37859ae6daba726ecfcf2a03f2a05cf2c3',
                 'fetch_form': '22bdf327a0e35d56d275e58524db1a23d0e6bb9c0f78aba4789af84ce5816de7'},
 'lever_page': {'application_url': '157f6c0dfc0ea932e3be91225e82c6ddf25f26af9b39c6fab5d4dfa9c8dbd796'},
 'workable_page': {'API': '396929ef30ad698c5e4bf53111b08cef70dff6258c4496c2bc6ba1a5f4afffe6',
                   'api_fields': '82e4097f23cba365a6443c124dfa04d4da49d723044a92e7df8ad0c006b665c4'},
 'apply_smartrecruiters': {'oneclick_url': 'c9e65e77e2e1c55db5ef07bd03a80fdc3337913a498fdd7b257aeb64b4c43b38'},
 'apply': {'OPTION_KINDS': '087f42e38ee22360351b2545c75a3823cd2e2950ac0fdd167169574acc0bb73d',
           'norm_label': '2a30525978cd354537842637af2e1fdc91deb7bf6c92567a133cc0cb27976b6b',
           'GH_API': '8d9265b9469b1857927924032d62f8afbda47672dc17450a7fe87a5d836746b4',
           'GH_KIND': '5e7698b4beb4c4e320ada353fd5b647eac632e371ac1d671e644347fcf642894',
           'GH_SKIP': 'bebbb651bbef56af682acbd2b1b305811efa4717107c8e619a1c1c97eab7a755',
           'GH_EEO_LABEL': '934fec3d72bb5a9235012546f795297c288e877307d9dd145daafe450c0a6570',
           'fetch_greenhouse_schema': 'b80522eabab3c555e24aa11bdbd61a224891d02b342067dc355e7274bf2e1d82',
           'greenhouse_fields': 'a042af97a53a45df2f5502b3879ea6073a4e60f2b19559a12a44081a3b289425',
           'merge_greenhouse_fields': 'c47768a70e9acb8160b9f18f60b2f4da79385a8ea694a7b86c04cb8d4f3d0257',
           'ASHBY_GRAPHQL': 'd980bb77b5acd412cdc0e25284f9487c3e26136ab695a487875c63929757e2e1',
           'ASHBY_QUERY': '75be444d607fccca98f507bc68ea758f6e0c00a87d8fc171f4b99388d1265c1f',
           'ASHBY_URL_RX': '2d1386970cb9b3bbab3edc2142c5e1e3822db4d2f4ceb6fb80755e4291b05ef8',
           'fetch_ashby_form': '56a8c9db06dbde8764f64a7bc00b659230519cd2d5284fb8260bbcd8b67ca52e'}}
_SITES = {
    'lever': {'apply_lever': ['_Node', '_Tree', 'public_fields', 'fetch_form'], 'lever_page': ['application_url']},
    'workable': {'workable_page': ['API', 'api_fields']},
    'smartrecruiters': {'apply_smartrecruiters': ['oneclick_url']},
    'greenhouse': {'apply': ['GH_API', 'GH_KIND', 'GH_SKIP', 'GH_EEO_LABEL', 'OPTION_KINDS', 'norm_label',
                           'fetch_greenhouse_schema', 'greenhouse_fields', 'merge_greenhouse_fields']},
    'ashby': {'apply': ['ASHBY_GRAPHQL', 'ASHBY_QUERY', 'ASHBY_URL_RX', 'fetch_ashby_form']}
}


def _syntax(node):
    """Structural recognition, independent of unparser quotes and optional AST fields."""
    if isinstance(node, ast.AST):
        return [type(node).__name__, {name: _syntax(value) for name, value in ast.iter_fields(node)
                if value is not None and not (isinstance(value, list) and not value)}]
    return [_syntax(value) for value in node] if isinstance(node, list) else node


def _fingerprint(node):
    return hashlib.sha256(json.dumps(_syntax(node), sort_keys=True, separators=(',', ':')).encode()).hexdigest()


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
            try:
                fingerprint = _fingerprint(node) if node else None
            except (TypeError, ValueError):
                fingerprint = None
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
    metadata = dict(site=site, name='source-schema', browser=False, access='read', navigateBefore=False,
        description='Read the observed public application schema without an account.', args=[
            dict(name='public-core', type='string', required=True, help='Shared publicFetch module URL'),
            dict(name='helper', type='string', default='schema', help='Original source helper name or schema'),
            dict(name='input', type='string', default='{}', help='JSON arguments for the public schema read')])
    imports = "import {cli} from '@jackwener/opencli/registry';\n"
    if site == 'lever':
        imports += "import {spawnSync} from 'node:child_process';\nimport {fileURLToPath} from 'node:url';\n"
    script = imports+constants+_COMMON+_PROGRAMS[site]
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
    if site == 'lever':
        parser = 'import json\nimport re\nimport sys\nfrom html.parser import HTMLParser\n\n'
        parser += '\n\n'.join(ast.unparse(nodes['apply_lever', name]) for name in ('_Node', '_Tree', 'public_fields'))
        parser += '''\n\nif __name__ == '__main__':
    payload = json.load(sys.stdin)
    if not isinstance(payload, dict) or not isinstance(payload.get('page_html'), str):
        raise ValueError('Supply page_html as a string')
    print(json.dumps(public_fields(payload['page_html']), ensure_ascii=False))
'''
        output['files']['source-schema-parser.py'] = parser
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
function public_fields(html){
  const result=spawnSync('python3',['-I',fileURLToPath(new URL('./source-schema-parser.py',import.meta.url))],
    {input:JSON.stringify({page_html:html}),encoding:'utf8',timeout:10000,maxBuffer:8*1024*1024});
  if(result.error||result.status!==0)throw Object.assign(Error('The detached public form parser refused its input'),{code:'ADAPTER_SCHEMA_PARSE'});
  return JSON.parse(result.stdout);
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
