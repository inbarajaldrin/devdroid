"""Stage company/site knowledge in OpenCLI and return canonical career targets."""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
import re
import subprocess
import unicodedata
from urllib.parse import urlsplit

import yaml

from runtime import Refused
from site_adapters import OPENCLI_VERSION, SiteAdapters, identifier, inside, validate_manifest
from site_adapter_import import Source, _copy_js, _extension, _javascript, _page_program, digest, reader_extensions
from site_dismiss_bindings import render_dismiss_controls
from site_bootstrap_bindings import render_bootstrap

SITE_KEYS={'ats','board','workday','careers_url','sign_in_site','feed','feed_recipe','feed_recipes','page_script',
           'search','search_arguments','search_config','searches','note','notes'}
SETTINGS_KEYS={'feed','feed_recipe','feed_recipes','page_script','page_scripts','recipes','adapters',
               'site_adapters','search_arguments','search_config','searches','platforms'}
COMPANY_SETTINGS={'feed_recipes':'feed_recipe','page_scripts':'page_script','search_arguments':'search_arguments',
                  'search_config':'search_config','searches':'searches'}


def _slug(value):
    text=unicodedata.normalize('NFKD',str(value)).encode('ascii','ignore').decode().lower()
    text=re.sub(r'[^a-z0-9]+','-',text).strip('-')
    if not text or not text[0].isalpha():text='company-'+text
    return identifier(text[:52].rstrip('-'))


def _host(value):
    try:
        url=urlsplit(value if '://' in value else 'https://'+value)
        if (url.scheme!='https' or not url.hostname or url.username or url.password or url.port or
                not re.fullmatch(r'[a-z0-9]+(?:[.-][a-z0-9]+)*\.[a-z0-9]+',url.hostname.lower())):raise ValueError()
        return url.hostname.lower()
    except (ValueError,TypeError,AttributeError):
        return None


def _observations(root):
    """Read declared company records and posting URLs without running site code."""
    companies=[];postings={}
    if root is None:return companies,postings
    for name in ('companies.yml','companies.yaml','companies.json'):
        file=root/name
        if not file.is_file():continue
        raw=file.read_bytes();value=json.loads(raw) if file.suffix=='.json' else yaml.safe_load(raw)
        if isinstance(value,dict) and isinstance(value.get('companies'),list):
            companies.append((name,digest(raw),value['companies']))
    for file in sorted((root/'data/postings').glob('*.json')):
        raw=file.read_bytes();value=json.loads(raw)
        if not isinstance(value,dict) or not isinstance(value.get('company'),str):continue
        for field in ('apply_url','application_url','url'):
            if isinstance(value.get(field),str):
                postings.setdefault(value['company'].casefold(),[]).append(dict(kind='posting',path=str(file.relative_to(root)),
                    sha256=digest(raw),field=field,value=value[field]))
    return companies,postings


def _application_domain(adapter,value,company,hosts):
    domain=_host(value)
    if not domain:return None
    path=urlsplit(value).path.strip('/').split('/')[0]
    if adapter=='workday':
        declared=company.get('workday') or {}
        return domain if (domain.endswith('.myworkdayjobs.com') and domain==declared.get('host') and
                          declared.get('tenant') and declared.get('site')) else None
    if adapter=='lever':
        return domain if domain in ('jobs.lever.co','jobs.eu.lever.co') and path==company.get('board') else None
    if adapter=='workable':
        return domain if domain=='apply.workable.com' and path==company.get('board') else None
    return domain if any(adapter.replace('-','_') in platforms and (domain==host or domain.endswith('.'+host))
                         for host,platforms in hosts.items()) else None


def _binding_proposal(adapter,company,index,companies,postings,hosts,source_company=None):
    evidence=[]
    for path,sha,rows in companies:
        if index>=len(rows) or rows[index]!=(source_company if source_company is not None else company):continue
        for field,value in (('careers_url',company.get('careers_url')),('workday.host',(company.get('workday') or {}).get('host'))):
            if not isinstance(value,str):continue
            domain=_application_domain(adapter,value,company,hosts)
            if domain:evidence.append(dict(kind='company',path=path,sha256=sha,field=field,index=index,
                company_index=index,domain=domain,value=value))
    for record in postings.get(company['name'].casefold(),[]):
        domain=_application_domain(adapter,record['value'],company,hosts)
        if domain:evidence.append(dict(record,company_index=index,domain=domain))
    domains=sorted({item['domain'] for item in evidence})
    return domains,evidence


def _platform_document(root,source_files):
    if root is None:return {}
    file=next((p for p in (root/'platforms.yml',root/'platforms.yaml',root/'platforms.json') if p.is_file()),None)
    if file is None:return {}
    raw=file.read_bytes();source_files[str(file.relative_to(root))]=digest(raw)
    value=json.loads(raw) if file.suffix=='.json' else yaml.safe_load(raw)
    if not isinstance(value,dict) or not isinstance(value.get('platforms',[]),list):
        raise Refused('ADAPTER_PLATFORM_FORMAT','Platform source settings need a platforms list.')
    return value


def _source_file(root,relative,source_files):
    if root is None:raise Refused('ADAPTER_COMPANY_SOURCE','A legacy relative path needs its source workspace root.')
    file=inside(root,relative)
    data=file.read_bytes();source_files[str(file.relative_to(root))]=digest(data)
    return file,data


def _feed_knowledge(root,source_files):
    if root is None:return None
    file=next((p for p in (root/'tools/scan.mjs',root/'harness/tools/scan.mjs',root/'scan.mjs') if p.is_file()),None)
    if file is None:return None
    data=file.read_bytes();source_files[str(file.relative_to(root))]=digest(data)
    from integrations import script
    entry=script('SIGN_IN_SCRIPT','scripts/sign-in.mjs','.devdroid/browser/runtime/scripts/sign-in.mjs')
    checked=subprocess.run(['node',str(Path(__file__).with_name('site-feed-knowledge.mjs')),entry],
        input=data.decode(),capture_output=True,text=True,timeout=15)
    if checked.returncode:
        raise Refused('ADAPTER_FEED_SOURCE','The source feed declarations could not be parsed; no source code was run.')
    try:return json.loads(checked.stdout)
    except ValueError as error:raise Refused('ADAPTER_FEED_SOURCE','The source parser returned no declaration inventory.') from error


def _render(value,values):
    if isinstance(value,str):return value.format_map(values)
    if isinstance(value,dict):return {key:_render(item,values) for key,item in value.items()}
    if isinstance(value,list):return [_render(item,values) for item in value]
    return value


def _knowledge_module(knowledge):
    source=knowledge['detectApi']+'\nconst PARSERS = '+knowledge['PARSERS']+';\n'
    source+='const workdayURL = ({host,tenant,site}) => '+knowledge.get('workday_url','null')+';\n'
    source+='const parseWorkdayPost = '+knowledge.get('workday_parser','(row)=>row')+';\n'
    source+='export {detectApi,PARSERS,workdayURL,parseWorkdayPost};\n'
    return source


def _search_module(login,domain,configuration,recipe,knowledge,company_key):
    metadata=dict(site=login,name='search',description='Search the observed company source; mapping and notes live in this adapter.',
        browser=False,access='read',navigateBefore=False,args=[
            dict(name='feed-core',type='string',required=True,help='Career shared public feed runtime module URL'),
            dict(name='feed-settings',type='string',default='{}',help='Shared scanner settings'),
            dict(name='track',type='string',default='internship',help='internship or fulltime source terms'),
            dict(name='query',type='string',help='Explicit source search text')])
    if domain:metadata['domain']=domain
    prefix="import {cli} from '@jackwener/opencli/registry';\nimport {fileURLToPath} from 'node:url';\n"
    if knowledge:prefix+="import {detectApi,PARSERS,workdayURL,parseWorkdayPost} from './feed-knowledge.js';\n"
    prefix+='const configuration='+json.dumps(configuration,ensure_ascii=False)+',recipe='+json.dumps(recipe,ensure_ascii=False)+';\n'
    workday_page=int(knowledge.get('WORKDAY_PAGE','20')) if knowledge else 20
    workday_max=int(knowledge.get('WORKDAY_MAX_PAGES','15')) if knowledge else 15
    return prefix+'cli({...'+json.dumps(metadata)+''',func:async(args)=>{
      const {readFeed}=await import(args['feed-core']);
      if(configuration.search_capability==='unsupported')throw Object.assign(Error('This source needs its preserved manual channel or an executable port; inspect its notes'),{code:configuration.search_error||'ADAPTER_SEARCH_UNSUPPORTED'});
      const options={root:fileURLToPath(new URL('./companies/COMPANY/',import.meta.url)),settings:JSON.parse(args['feed-settings'])};
      if(recipe)return await readFeed(recipe,options);
      const api=typeof detectApi==='function'?detectApi(configuration):null;
      if(!api)throw Object.assign(Error('This company source needs an observed feed mapping'),{code:'ADAPTER_FEED_MAPPING_REQUIRED'});
      if(api.type==='workday'){
        const terms=args.query!==undefined?[args.query]:args.track==='fulltime'?
          [].concat(configuration.workday.searchText_fulltime||configuration.fulltime_terms||['']):[api.searchText||''];
        const byURL=new Map();
        for(const searchText of terms){
          const feed={url:workdayURL(api),method:'POST',headers:{'Content-Type':'application/json',Accept:'application/json'},
            body:{appliedFacets:{},limit:PAGE,offset:0,searchText},
            pagination:{parameter:'offset',in:'body',size:PAGE,max_pages:MAX,total:'total'}};
          const rows=await readFeed(feed,{...options,parser:json=>(json.jobPostings||[]).map(row=>parseWorkdayPost(row,api))});
          for(const row of rows)byURL.set(row.url,row);
        }
        return [...byURL.values()];
      }
      const parser=PARSERS[api.type];
      if(!parser)throw Object.assign(Error('The source has no parser for this site'),{code:'ADAPTER_FEED_MAPPING_REQUIRED'});
      return await readFeed({url:api.url},{...options,parser});
    }});
'''.replace('COMPANY',company_key).replace('PAGE',str(workday_page)).replace('MAX',str(workday_max))


def convert_companies(config,destination_clis,*,source_root=None,templates=None,site_mapping=None):
    """Merge company-owned adapter layers into a private staging root.

    Inputs and legacy dependencies are read only. Unknown sources remain wired
    to a typed refusal and appear individually in ``pending``. The caller owns
    publication and writes the returned career companies/settings documents.
    """
    if not isinstance(config,dict) or not isinstance(config.get('companies'),list):
        raise Refused('ADAPTER_COMPANY_FORMAT','Supply a companies object containing its companies list.')
    destination=Path(destination_clis).resolve()
    root=Path(source_root).resolve() if source_root is not None else None
    if root and (destination==root or destination.is_relative_to(root) or root.is_relative_to(destination)):
        raise Refused('ADAPTER_DESTINATION','Stage company adapters outside the legacy workspace.')
    templates={} if templates is None else templates
    site_mapping={} if site_mapping is None else site_mapping
    if not isinstance(templates,dict) or not isinstance(site_mapping,dict):
        raise Refused('ADAPTER_COMPANY_FORMAT','Templates and site mappings must be objects.')
    result=copy.deepcopy(config);settings=result.pop('settings',None)
    source_files={};knowledge=_feed_knowledge(root,source_files)
    platform_document=_platform_document(root,source_files)
    pending=[];limitations=[];mapping=[];output={};manifests={};used={};resolved=[];binding_pending=[];proposed={}
    company_observations,posting_observations=_observations(root)
    tools=None

    def put(relative,text,*,replace=False):
        file=inside(destination,relative)
        if file.exists() and file.read_text()!=text and not replace:
            raise Refused('ADAPTER_COMPANY_CONFLICT','A staged adapter file differs; preserve it and resolve the company mapping.')
        if relative in output and output[relative]!=text and not replace:
            raise Refused('ADAPTER_COMPANY_CONFLICT','Two company inputs produce different adapter files.')
        output[relative]=text

    def manifest(adapter):
        if adapter not in manifests:
            file=inside(destination,adapter+'/career.json')
            if file.exists():
                value=json.loads(file.read_text())
                validate_manifest(value,adapter)
            else:value=dict(version=1,site=adapter,opencli=OPENCLI_VERSION,platform=dict(version=1,commands={}),companies={},applications={})
            manifests[adapter]=value
        return manifests[adapter]

    # Derive custom platform ownership only from literal hosts in the user's own site code.
    hosts={}
    if root:
        tools=next((p for p in (root/'tools',root/'harness/tools',root) if p.is_dir() and list(p.glob('*_page.py'))),None)
        if tools:
            import ast
            for file in tools.glob('*_page.py'):
                if file.stem in ('form_page','render_page'):continue
                data=file.read_bytes();source_files[str(file.relative_to(root))]=digest(data)
                for node in ast.walk(ast.parse(data)):
                    if isinstance(node,ast.Constant) and isinstance(node.value,str) and re.fullmatch(r'(?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,}',node.value):
                        hosts.setdefault(node.value.lower(),set()).add(file.stem.removesuffix('_page'))

    for index,company in enumerate(result['companies']):
        if not isinstance(company,dict) or not isinstance(company.get('name'),str) or not company['name'].strip():
            raise Refused('ADAPTER_COMPANY_FORMAT','Every company needs its original nonempty name.')
        original=copy.deepcopy(company);name=company['name'];key=_slug(name)
        if isinstance(settings,dict):
            for setting,field in COMPANY_SETTINGS.items():
                values=settings.get(setting)
                if not isinstance(values,dict) or name not in values:continue
                owned=values.pop(name)
                if field in original and original[field]!=owned:
                    raise Refused('ADAPTER_COMPANY_CONFLICT','Company and settings contain different site configuration.')
                original[field]=copy.deepcopy(owned)
                if not values:settings.pop(setting)
        if key in used and used[key]!=name:key=key[:43]+'-'+digest(name.encode())[:8]
        if key in used:
            raise Refused('ADAPTER_COMPANY_CONFLICT','Duplicate companies need distinct explicit adapter_company mappings.')
        used[key]=name
        hint=site_mapping.get(name,{})
        if isinstance(hint,str):hint={'login':hint}
        if not isinstance(hint,dict):raise Refused('ADAPTER_COMPANY_FORMAT','A site mapping must name a site or contain adapter/login fields.')
        domain=_host(original.get('careers_url') or '')
        adapter=hint.get('adapter') or original.get('adapter') or original.get('ats')
        if not adapter or adapter=='custom':
            matched={platform for host,platforms in hosts.items() if domain and (domain==host or domain.endswith('.'+host)) for platform in platforms}
            adapter=next(iter(matched)) if len(matched)==1 else key
        adapter=identifier(str(adapter).lower().replace('_','-'))
        login=identifier(hint.get('login') or original.get('login') or original.get('sign_in_site') or key)
        layer_key=identifier(hint.get('adapter_company') or original.get('adapter_company') or key)
        namespace=identifier(hint.get('command_site') or layer_key)
        base=manifest(adapter)
        configuration={k:copy.deepcopy(v) for k,v in original.items() if k in SITE_KEYS or k=='name'}
        for moved in ('feed','feed_recipe','page_script'):configuration.pop(moved,None)
        configuration['ats']=original.get('ats') or adapter
        fulltime=result.get('title_filter_fulltime',{}).get('workday_search')
        if fulltime is not None:configuration['fulltime_terms']=copy.deepcopy(fulltime)
        recipe=original.get('feed_recipe',original.get('feed'))
        if isinstance(recipe,str):
            _,data=_source_file(root,recipe,source_files);recipe=yaml.safe_load(data)
        if isinstance(recipe,dict) and recipe.get('needs_mapping'):
            legacy=recipe.get('legacy') or {}
            configuration.update(legacy);recipe=None
        if not recipe and templates.get(configuration.get('ats')):
            values={**configuration}
            for value in configuration.values():
                if isinstance(value,dict):values.update(value)
            try:recipe=_render(copy.deepcopy(templates[configuration['ats']]),values)
            except KeyError as error:raise Refused('ADAPTER_COMPANY_TEMPLATE','A feed template needs a missing company value.') from error
        if recipe is not None and not isinstance(recipe,dict):
            raise Refused('ADAPTER_COMPANY_FORMAT','A feed mapping must be an object or a source-relative YAML file.')
        row_pending=[]
        for extra in ('feed_recipes','search','search_config','searches'):
            if original.get(extra):row_pending.append(dict(index=index,name=name,adapter=adapter,reason='Additional source search configuration needs an explicit executable mapping',field=extra,code='ADAPTER_SEARCH_MAPPING_REQUIRED'))
        slug=configuration.get('board')
        if not slug and knowledge:
            for pattern in knowledge.get('slug_patterns',[]):
                match=re.search(pattern['pattern'],configuration.get('careers_url') or '',re.I if 'i' in pattern.get('flags','') else 0)
                if match:
                    slug=match.group(1);break
        supported=bool(recipe and recipe.get('url')) or bool(knowledge and
            (configuration.get('ats') in knowledge.get('parser_names',[]) and slug or
             configuration.get('ats')=='workday' and all((configuration.get('workday') or {}).get(k) for k in ('host','tenant','site')) and knowledge.get('workday_parser')))
        row_limitations=[]
        if not supported:
            configured=any(original.get(key) for key in ('feed','feed_recipe','feed_recipes','search','search_config','searches'))
            configured=configured or bool(original.get('board') or original.get('workday'))
            if configured:
                row_pending.append(dict(index=index,name=name,adapter=adapter,reason='A configured automated source needs an executable mapping',code='ADAPTER_FEED_MAPPING_REQUIRED'))
            else:
                row_limitations.append(dict(index=index,name=name,adapter=adapter,blocking=False,
                    code='ADAPTER_SEARCH_UNSUPPORTED',reason='This target had no automated feed in the source',
                    channel='email' if original.get('ats')=='email' else 'manual-browser'))
                configuration['search_capability']='unsupported'
        if recipe:
            parsed=urlsplit(str(recipe.get('url') or ''))
            if parsed.username or parsed.password:
                raise Refused('ADAPTER_FEED_CREDENTIALS','A public feed URL cannot contain credentials.')
            fields=recipe.get('fields') or {'title':recipe.get('title'),'url':recipe.get('link')}
            if not recipe.get('parser') and (not isinstance(fields,dict) or not fields.get('title') or not fields.get('url')):
                row_pending.append(dict(index=index,name=name,adapter=adapter,reason='The public feed needs observed title and URL fields',code='ADAPTER_FEED_MAPPING_REQUIRED'))
        if recipe and recipe.get('parser'):
            relative=recipe['parser']
            file,data=_source_file(root,relative,source_files)
            def copy_parser(site,path,text):
                _source_file(root,path,source_files)
                put(adapter+'/companies/'+layer_key+'/imports/'+path,text)
            _copy_js(root,Path(relative),adapter,copy_parser)
            recipe=copy.deepcopy(recipe);recipe['parser']='imports/'+relative
        source_hash=digest(json.dumps(original,sort_keys=True,ensure_ascii=False,default=str).encode())
        relative=adapter+'/companies/'+layer_key+'/'
        configuration_text=json.dumps(configuration,ensure_ascii=False,indent=2)+'\n'
        put(relative+'source.json',configuration_text)
        notes='# '+name+'\n\n'+str(original.get('note') or original.get('notes') or '')+'\n'
        if row_pending:notes+='\nThe source needs an observed feed mapping before search can run.\n'
        if row_limitations:notes+='\nThis target has no automated search. Use its preserved '+row_limitations[0]['channel']+' channel; the target remains enabled.\n'
        put(relative+'NOTES.md',notes)
        if knowledge:put(adapter+'/feed-knowledge.js',_knowledge_module(knowledge))
        put(adapter+'/company-'+layer_key+'.js',_search_module(namespace,domain,configuration,recipe,knowledge,layer_key))
        command=dict(name='search',site=namespace,domain=domain,browser=False,transport='public',feed_core=True,
                     help='Read the company source using its OpenCLI layer and shared public feed mechanics.')
        if domain is None:command.pop('domain')
        layer=dict(version=1,login=login,commands={'search':command},notes=['companies/'+layer_key+'/NOTES.md'],
                   source='companies/'+layer_key+'/source.json',migration=dict(source_sha256=source_hash))
        layer['capabilities']={'search':{'status':'implemented' if supported else 'unsupported' if row_limitations else 'pending',
                                       'code':None if supported else 'ADAPTER_SEARCH_UNSUPPORTED' if row_limitations else 'ADAPTER_FEED_MAPPING_REQUIRED'}}
        schema_binding=None
        if adapter=='greenhouse' and base['platform'].get('schema_resolver'):
            board=configuration.get('board')
            if board is not None and not isinstance(board,str):
                raise Refused('ADAPTER_COMPANY_FORMAT','A Greenhouse board must be its configured string or null.')
            resolver=copy.deepcopy(base['platform']['schema_resolver'])
            resolver['input_defaults']={} if board is None else {'board':board}
            layer['schema_resolver']=resolver
            schema_binding=dict(path=relative+'source.json',sha256=digest(configuration_text.encode()),field='board',value=board)
        if original.get('search_arguments'):
            if not isinstance(original['search_arguments'],list) or any(not isinstance(arg,str) for arg in original['search_arguments']):
                raise Refused('ADAPTER_COMPANY_FORMAT','Search arguments must be a list of strings.')
            command['arguments']=copy.deepcopy(original['search_arguments'])
        explicit=hint.get('domains')
        if isinstance(explicit,str):explicit=[explicit]
        if explicit is not None and (not isinstance(explicit,list) or any(not isinstance(host,str) or _host(host)!=host for host in explicit)):
            raise Refused('ADAPTER_COMPANY_FORMAT','Explicit application domains must be HTTPS hostnames.')
        app_domains=sorted(set(_host(host) for host in explicit)) if explicit else []
        module=adapter.replace('-','_')+'_page'
        page_file=tools/(module+'.py') if tools and module not in ('form_page','render_page') else None
        browser_ops={operation:spec for operation,spec in base.get('platform',{}).get('commands',{}).items()
                     if not spec.get('engine_only') and spec.get('transport','sign-in')!='public' and spec.get('browser') is not False}
        domain_evidence=[]
        if explicit is None and (browser_ops or page_file and page_file.is_file()):
            app_domains,domain_evidence=_binding_proposal(adapter,original,index,company_observations,posting_observations,hosts,source_company=company)
            if app_domains:
                proposed[name]=dict(adapter=adapter,login=login,adapter_company=layer_key,command_site=namespace,
                    domains=app_domains,domain_evidence=domain_evidence)
                for item in domain_evidence:source_files[item['path']]=item['sha256']
        bound=False
        if app_domains and len(app_domains)==1 and page_file and page_file.is_file():
            source=Source(tools)
            observation=_page_program(source,module)
            if observation:
                dismiss=render_dismiss_controls(source,adapter)
                bootstrap=render_bootstrap(source,adapter)
                text=_extension(observation,reader_extensions(dismiss['reader_extension'],bootstrap['reader_extension']))+'\n'
                if bootstrap['reader_extension']:
                    notes=base['platform'].setdefault('notes',[])
                    if not isinstance(notes,list):raise Refused('ADAPTER_COMPANY_FORMAT','Adapter notes must be an explicit list of local files.')
                    for note,content in bootstrap['files'].items():
                        put(adapter+'/'+note,content)
                        if note not in notes:notes.append(note)
                    layer['capabilities']['application_bootstrap']=dict(status='partial',entrance='explicit-fill',read_only=True)
                if dismiss['reader_extension']:
                    notes=base['platform'].setdefault('notes',[])
                    if not isinstance(notes,list):raise Refused('ADAPTER_COMPANY_FORMAT','Adapter notes must be an explicit list of local files.')
                    for note,content in dismiss['files'].items():
                        put(adapter+'/'+note,content)
                        if note not in notes:notes.append(note)
                    layer['capabilities']['cookie_dismiss']=dict(status='partial',policy=dismiss['policy'],native='button-type-button-only')
                put(relative+'page-reader.js',text)
                layer['reader']=dict(path='companies/'+layer_key+'/page-reader.js',sha256=digest(text.encode()),normalizer='site-state-v1')
                put(adapter+'/company-'+layer_key+'-form.js',_javascript(namespace,app_domains[0],observation))
                for operation in ('form','formfill','submit'):
                    layer['commands'][operation]=dict(name=operation,site=namespace,domain=app_domains[0],browser=True,
                        transport='sign-in',help='Use the company-bound source observation through the guarded career engine.')
                layer['commands']['form'].update(core_reader=True,normalizer=True)
                for imported,material in source.modules.items():
                    source_files[str((tools/(imported+'.py')).relative_to(root))]=digest(material['text'].encode())
                raw=page_file.read_bytes()
                resolved.append(dict(source=module+'.py',source_sha256=digest(raw),adapter=adapter,site=login,index=index,
                    adapter_company=layer_key,login=login,command_site=namespace,domains=app_domains,
                    required_for=['form','formfill','submit'],domain_evidence=domain_evidence,
                    reader=dict(path=relative+'page-reader.js',sha256=digest(text.encode()))))
                bound=True
        if not bound and (browser_ops or page_file and page_file.is_file()):
            check=dict(index=index,name=name,adapter=adapter,adapter_company=layer_key,login=login,command_site=namespace,
                source=module+'.py',domains=app_domains,required_for=list(browser_ops) or ['form','formfill','submit'],
                code='ADAPTER_DOMAIN_UNBOUND',reason='Company application helpers need an explicitly verified application origin')
            binding_pending.append(check);row_pending.append(check)
        if not page_file and not browser_ops:
            layer['capabilities']['form']={'status':'core-at-observed-application-origin','registration':'on-first-application'}
        page=original.get('page_script')
        if page:
            _,data=_source_file(root,page,source_files)
            source=data.decode().strip().removesuffix(';')
            check=subprocess.run(['node','--check','--input-type=module'],input='const reader=('+source+');',text=True,capture_output=True,timeout=5)
            if check.returncode:raise Refused('ADAPTER_PAGE_READER','The legacy page reader is not a standalone JavaScript expression.')
            put(relative+'page-reader.js',source+'\n')
            layer['reader']=dict(path='companies/'+layer_key+'/page-reader.js',sha256=digest((source+'\n').encode()))
        existing=base.setdefault('companies',{}).get(layer_key)
        if existing is not None and existing!=layer:
            raise Refused('ADAPTER_COMPANY_CONFLICT','A company layer already contains different user knowledge.')
        base['companies'][layer_key]=layer
        put(adapter+'/package.json','{"type":"module","private":true}\n')
        for field in SITE_KEYS:company.pop(field,None)
        company.update(login=login,adapter=adapter,adapter_company=layer_key)
        pending.extend(row_pending)
        limitations.extend(row_limitations)
        mapping.append(dict(index=index,name=name,login=login,adapter=adapter,adapter_company=layer_key,
            **({'schema_resolver_binding':schema_binding} if schema_binding else {}),
            command_site=namespace,source_sha256=source_hash,registration_needs=[],binding_pending=[row for row in row_pending if row.get('code')=='ADAPTER_DOMAIN_UNBOUND'],pending=row_pending,limitations=row_limitations,capabilities=layer['capabilities'],
            files=[path for path in output if path.startswith(relative) or path==adapter+'/company-'+layer_key+'.js']))

    platform_mapping=[]
    for index,platform in enumerate(platform_document.get('platforms',[])):
        if not isinstance(platform,dict) or not isinstance(platform.get('name'),str):
            raise Refused('ADAPTER_PLATFORM_FORMAT','Every source platform needs its name.')
        name=platform['name'];hint=site_mapping.get(name,{})
        enabled=platform.get('enabled',True);channel=platform.get('method')
        if not isinstance(enabled,bool) or not isinstance(channel,str) or not channel.strip():
            raise Refused('ADAPTER_PLATFORM_FORMAT','Platform enabled must be boolean and its method must name the original source channel.')
        if isinstance(hint,str):hint={'login':hint}
        if not isinstance(hint,dict):raise Refused('ADAPTER_PLATFORM_FORMAT','A platform site mapping must be an object or login name.')
        adapter=identifier(hint.get('adapter') or platform.get('adapter') or _slug(name.split('(')[0].strip()))
        base=manifest(adapter);layer=base['platform'];login=identifier(hint.get('login') or adapter)
        layer['login']=login
        layer['enabled']=enabled
        queries=platform.get('saved_searches',[])
        if not isinstance(queries,list) or any(not isinstance(query,str) for query in queries):
            raise Refused('ADAPTER_PLATFORM_FORMAT','Saved platform searches must be query strings.')
        put(adapter+'/search-source.json',json.dumps(platform,ensure_ascii=False,indent=2)+'\n')
        put(adapter+'/saved-searches.json',json.dumps(queries,ensure_ascii=False,indent=2)+'\n')
        layer['searches']='saved-searches.json'
        notes='# '+name+'\n\n'+str(platform.get('notes') or '')+'\n'
        layer.setdefault('notes',[])
        if 'SEARCH-NOTES.md' not in layer['notes']:layer['notes'].append('SEARCH-NOTES.md')
        row_pending=[];row_limitations=[];available='search' in layer.get('commands',{})
        if not available:
            item=dict(source='platforms',index=index,name=name,adapter=adapter,
                code='ADAPTER_PLATFORM_PORT_REQUIRED' if platform.get('method')=='bridge-adapter' else 'ADAPTER_SEARCH_UNSUPPORTED',
                reason='Configured adapter search needs an executable port' if platform.get('method')=='bridge-adapter' else 'This discovery source had no automated adapter search',blocking=platform.get('method')=='bridge-adapter')
            (row_pending if item['blocking'] else row_limitations).append(item)
            put(adapter+'/search-unsupported.js',_search_module(adapter,None,
                {'search_capability':'unsupported','search_error':item['code']},None,None,'source'))
            layer.setdefault('commands',{})['search']=dict(name='search',site=adapter,browser=False,transport='public',feed_core=True,
                help='This source has no automated search command; inspect its preserved source notes and capability receipt.')
        anonymous=base.get('companies',{}).get('anonymous',{}).get('commands',{}).get('search')
        anonymous_available=bool(anonymous and anonymous.get('browser') is False and anonymous.get('transport')=='public')
        if platform.get('anonymous') and not anonymous_available:
            row_pending.append(dict(source='platforms',index=index,name=name,adapter=adapter,
                code='ADAPTER_PLATFORM_PORT_REQUIRED',reason='The configured anonymous backend needs its own executable adapter port',field='anonymous'))
        capabilities={'search':{'status':'implemented' if available else 'pending' if row_pending else 'unsupported'}}
        if platform.get('anonymous') and not anonymous_available:capabilities['anonymous']={'status':'pending','source_backend':platform['anonymous']}
        layer.setdefault('capabilities',{}).update(capabilities)
        if row_limitations:notes+='\nDiscovery is manual; its source settings and saved queries remain available.\n'
        if row_pending:notes+='\nSome configured search behavior still needs an executable port; inspect the migration receipt.\n'
        put(adapter+'/SEARCH-NOTES.md',notes)
        put(adapter+'/package.json','{"type":"module","private":true}\n')
        pending.extend(row_pending);limitations.extend(row_limitations)
        platform_mapping.append(dict(index=index,name=name,adapter=adapter,login=login,enabled=enabled,channel=channel,searches=queries,
            source_sha256=digest(json.dumps(platform,sort_keys=True,ensure_ascii=False).encode()),
            pending=row_pending,limitations=row_limitations,capabilities=capabilities,registration_needs=[]))

    if isinstance(result.get('title_filter_fulltime'),dict):result['title_filter_fulltime'].pop('workday_search',None)
    if settings is not None:
        if not isinstance(settings,dict):raise Refused('ADAPTER_COMPANY_FORMAT','Legacy settings must be an object.')
        for key in sorted(SETTINGS_KEYS & settings.keys()):
            value=settings[key]
            if isinstance(value,bool) or isinstance(value,str) and value in ('Enabled','Disabled','yes','no','ask'):
                continue
            settings.pop(key)
            pending.append(dict(source='settings',key=key,reason='Site settings need an explicit company or platform ownership mapping',code='ADAPTER_SETTINGS_MAPPING_REQUIRED'))
            # The importer preserves the raw settings bytes in its private source archive.
        if isinstance(settings.get('sources'),(dict,list)) and any(key in json.dumps(settings['sources']) for key in ('feed_recipe','page_script','selector','parser')):
            settings.pop('sources');pending.append(dict(source='settings',key='sources',reason='Source code settings need an explicit site mapping',code='ADAPTER_SETTINGS_MAPPING_REQUIRED'))
    for adapter,value in manifests.items():put(adapter+'/career.json',json.dumps(value,ensure_ascii=False,indent=2)+'\n',replace=True)
    for path,text in output.items():
        if path.endswith('.js'):
            checked=subprocess.run(['node','--check','--input-type=module'],input=text,capture_output=True,text=True,timeout=5)
            if checked.returncode:
                raise Refused('ADAPTER_COMPANY_CODE','A generated company adapter does not compile; no files were written.')
    for path,expected in source_files.items():
        if digest(inside(root,path).read_bytes())!=expected:
            raise Refused('ADAPTER_SOURCE_CHANGED','Legacy company dependencies changed during conversion; no adapter files were written.')
    for path,text in output.items():
        file=inside(destination,path);file.parent.mkdir(parents=True,exist_ok=True);file.write_text(text)
    api=SiteAdapters(destination)
    for row in mapping:
        knowledge=api.describe(row['adapter'],company=row['adapter_company'])
        row['registration_needs']=[need for need in knowledge['registration_needs'] if need['domains']]
        unknown=[need for need in knowledge['registration_needs'] if not need['domains']]
        if unknown and not row['binding_pending']:
            check=dict(index=row['index'],name=row['name'],adapter=row['adapter'],adapter_company=row['adapter_company'],
                code='ADAPTER_DOMAIN_UNBOUND',reason='An inherited browser operation has no declared domain',required_for=[op for need in unknown for op in need['required_for']])
            binding_pending.append(check);pending.append(check);row['binding_pending'].append(check);row['pending'].append(check)
    for row in platform_mapping:
        knowledge=api.describe(row['adapter'])
        row['registration_needs']=knowledge['registration_needs']
        if any(not need['domains'] for need in row['registration_needs']):
            check=dict(source='platforms',index=row['index'],name=row['name'],adapter=row['adapter'],
                code='ADAPTER_DOMAIN_UNBOUND',reason='A platform browser operation has no declared application origin')
            pending.append(check);row['pending'].append(check)
    return dict(version=1,opencli=OPENCLI_VERSION,companies=result,settings=settings,company_mapping=mapping,
        platform_mapping=platform_mapping,platform_settings={'cadence':platform_document.get('cadence',{})},
        resolved_base_bindings=resolved,binding_pending=binding_pending,proposed_site_mapping=proposed,
        source_files=source_files,files={path:digest(text.encode()) for path,text in sorted(output.items())},pending=pending,limitations=limitations,complete=not pending)
