"""Opt-in independent intake channels; public links remain untrusted records."""
import hashlib
from contextlib import ExitStack
from copy import deepcopy
import ipaddress
import json
from pathlib import Path
import re
import socket
import urllib.error
import urllib.request
from urllib.parse import parse_qsl, urlsplit, urlunsplit
from uuid import uuid4

import yaml

from runtime import PERSON_BY, Refused, locked, now, read_json, slug, write_json


def safe_url(value):
    if not isinstance(value, str) or any(c.isspace() or ord(c) < 32 for c in value) or '\\' in value:
        raise Refused('INTAKE_URL', 'Supply a plain public HTTPS URL without credentials.')
    try:
        url = urlsplit(value)
        port = url.port
        if (url.scheme != 'https' or not url.hostname or url.username is not None or url.password is not None
                or port not in (None, 443) or any(re.search(r'password|secret|token|credential|authorization|api[_-]?key', k, re.I)
                                                for k, _ in parse_qsl(url.query))):
            raise ValueError()
        if url.hostname == 'localhost' or url.hostname.endswith(('.localhost', '.local')):
            raise ValueError()
        try:
            address = ipaddress.ip_address(url.hostname)
        except ValueError:
            address = None
        if address is not None and not address.is_global:
            raise ValueError()
    except ValueError as error:
        raise Refused('INTAKE_URL', 'Supply a public HTTPS URL without credentials or private addresses.') from error
    return urlunsplit(('https', url.netloc.lower(), url.path or '/', url.query, ''))


def _public(url):
    url = safe_url(url)
    host = urlsplit(url).hostname
    addresses = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    if not addresses or any(not ipaddress.ip_address(a[4][0]).is_global for a in addresses):
        raise Refused('INTAKE_URL', 'The link resolves to a private or reserved address.')
    return url


class _Redirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, message, headers, newurl):
        return super().redirect_request(request, fp, code, message, headers, _public(newurl))


def check_link(url):
    """Read liveness only; no cookies, credentials, page execution or page text."""
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _Redirect())
        request = urllib.request.Request(_public(url), method='HEAD', headers={'User-Agent':'Career-link-check/1'})
        with opener.open(request, timeout=15) as response:
            return dict(url=safe_url(response.url), status=response.status)
    except (OSError, urllib.error.URLError) as error:
        raise Refused('INTAKE_UNREACHABLE', 'The HTTPS link could not be verified as live.') from error


def configure(workflow, channel, *, enabled, quota=None):
    channel = slug(channel)
    if not isinstance(enabled, bool) or (quota is not None and (type(quota) is not int or quota < 0)):
        raise Refused('INTAKE_CONFIG', 'Choose enabled true/false and an optional nonnegative reporting quota.')
    with locked(workflow.root, blocking=False):
        settings = read_json(workflow.root / 'settings.json', {})
        settings.setdefault('intake_channels', {})[channel] = dict(enabled=enabled, quota=quota)
        write_json(workflow.root / 'settings.json', settings)
    return status(workflow)


def status(workflow):
    channels = read_json(workflow.root / 'settings.json', {}).get('intake_channels', {})
    events = read_json(workflow.root / 'data/intake.json', [])
    today = now()[:10]
    return {'channels': {name: dict(enabled=config.get('enabled') is True, quota=config.get('quota'),
                                   accepted_today=sum(e.get('channel') == name and e.get('state') == 'accepted'
                                                      and e.get('at', '').startswith(today) for e in events))
                         for name, config in channels.items()}, 'events': events}


def _enabled(workflow, channel):
    # A link the person pastes into the app themselves is its own permission; they can still turn 'app' off.
    config = read_json(workflow.root / 'settings.json', {}).get('intake_channels', {}).get(channel, {})
    return config.get('enabled') is True or (channel == 'app' and config.get('enabled') is not False)


def add(workflow, url, *, fetcher=None, channel='forwarded', evidence=None):
    channel = slug(channel)
    url = safe_url(url)
    if not _enabled(workflow, channel):
        raise Refused('INTAKE_DISABLED', 'Explicitly enable this intake channel first; quotas grant no permission.')
    fetcher = fetcher or check_link
    result = fetcher(url)
    if not isinstance(result, dict) or type(result.get('status')) is not int:
        raise Refused('INTAKE_PROTOCOL', 'The liveness checker returned no HTTP status.')
    final = safe_url(result.get('url'))
    if not 200 <= result['status'] < 300:
        raise Refused('INTAKE_UNREACHABLE', 'The forwarded link is not live.')
    from index import norm_url
    with locked(workflow.root, blocking=False), locked(workflow.root / '.application', blocking=False):
        # Permission is checked again after a possibly slow network read.
        if not _enabled(workflow, channel):
            raise Refused('INTAKE_DISABLED', 'This intake channel was disabled during the check.')
        keys = {norm_url(url), norm_url(final)}
        duplicate = None
        for path in sorted((workflow.root / 'data/postings').glob('*.json')):
            rec = read_json(path)
            if keys & workflow.application_keys(rec):
                duplicate = rec['id']
                break
        event = dict(at=now(), channel=channel, url=url, final_url=final, untrusted=True,
                     state='duplicate' if duplicate else 'accepted', posting_id=duplicate)
        if not duplicate:
            pid = 'forwarded-' + hashlib.sha256(norm_url(final).encode()).hexdigest()[:24]
            rec = dict(id=pid, company='Unknown company', title='Forwarded link', kind='job', status='new',
                            url=final, first_seen=now(), source='forwarded', untrusted=True,
                            posting={'apply_url':url}, intake_channel=channel)
            if evidence is not None:
                if not isinstance(evidence, dict) or not isinstance(evidence.get('posting'), dict):
                    raise Refused('INTAKE_EVIDENCE', 'Source evidence needs its observed posting object.')
                # Site output is evidence, never a record status, login or approval.
                observed = evidence['posting']
                for key in ('title', 'company', 'location', 'description'):
                    if isinstance(observed.get(key), str) and observed[key].strip():
                        rec[key] = observed[key]
                rec['source_evidence'] = evidence
            write_json(workflow.root / 'data/postings' / (pid + '.json'), rec)
            event['posting_id'] = pid
        events = read_json(workflow.root / 'data/intake.json', [])
        events.append(event)
        write_json(workflow.root / 'data/intake.json', events)
        return event


def _digest(value):
    try:
        raw=json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
    except (TypeError,ValueError) as error:
        raise Refused('INTAKE_DETAIL_PROTOCOL','Source detail must be finite JSON data.') from error
    return hashlib.sha256(raw).hexdigest()


def known_urls(rec):
    """Project recorded intake/selected URLs as data, never request authority.

    Historical aliases come from closed, sealed association nodes. A caller's
    alias list or another arbitrary source field does not establish identity.
    """
    urls={url for url in (rec.get('url'),(rec.get('posting') or {}).get('apply_url')) if url}
    node=rec.get('intake_association')
    fields={'detail_id','seen','company_key','company','site','application_url_field','application_url',
        'discovery_adapter','observed_company','original_intake_url','original_intake_apply_url','by','confirmed_at','digest'}
    from workspace import company_identity
    originals=None
    while node is not None:
        if (not isinstance(node,dict) or set(node) not in (fields,fields|{'posting_id','previous'}) or
                node.get('by') not in PERSON_BY or
                any(not isinstance(node.get(key),str) or not node[key] for key in
                    ('detail_id','seen','company_key','site','application_url_field','discovery_adapter','confirmed_at')) or
                not re.fullmatch('[a-f0-9]{32}',node['detail_id']) or not re.fullmatch('[a-f0-9]{64}',node['seen']) or
                not isinstance(node.get('company'),dict) or node.get('site')!=node['company'].get('login') or
                company_identity({'company':node['company'].get('name')},node['company'])!=node.get('company_key') or
                'posting_id' in node and (not isinstance(node['posting_id'],str) or node['posting_id']!=rec.get('id'))):
            raise Refused('INTAKE_ALIAS_EVIDENCE','Preserve and inspect malformed intake association URL evidence.')
        try:
            valid=_digest({key:value for key,value in node.items() if key!='digest'})==node['digest']
            pair=(node['original_intake_url'],node['original_intake_apply_url'])
            if originals is None:
                originals=pair
                if 'posting_id' not in node and (rec.get('url')!=pair[0] or
                        (rec.get('posting') or {}).get('apply_url')!=node['application_url']):valid=False
            elif pair!=originals:valid=False
            for key in ('original_intake_url','original_intake_apply_url','application_url'):
                value=node[key]
                if value is None and key=='original_intake_apply_url':continue
                if not isinstance(value,str) or safe_url(value)!=value:valid=False
                else:urls.add(value)
        except Refused as error:
            raise Refused('INTAKE_ALIAS_EVIDENCE','Preserve and inspect changed intake association URL evidence.') from error
        if not valid:
            raise Refused('INTAKE_ALIAS_EVIDENCE','Preserve and inspect changed intake association URL evidence.')
        node=node.get('previous')
    return urls


def _adapters():
    from site_adapters import SiteAdapters
    return SiteAdapters()


def _companies(root):
    path=root/'companies.yml'
    try:config=yaml.safe_load(path.read_text()) if path.is_file() else {}
    except (OSError,yaml.YAMLError) as error:
        raise Refused('INTAKE_COMPANY','Read and repair the existing company choices before associating this record.') from error
    if config is not None and not isinstance(config,dict):
        raise Refused('INTAKE_COMPANY','Company configuration must be an object with company rows.')
    rows=(config or {}).get('companies',[])
    if not isinstance(rows,list) or any(not isinstance(row,dict) for row in rows):
        raise Refused('INTAKE_COMPANY','Choose an existing configured company.')
    return rows


def _company(rows,key):
    from workspace import company_identity
    matches=[row for row in rows if company_identity({'company':row.get('name')},row)==key]
    if (not isinstance(key,str) or not key.strip() or len(matches)!=1 or
            not isinstance(matches[0].get('name'),str) or not matches[0]['name'].strip() or
            sum(row.get('name')==matches[0]['name'] for row in rows)!=1):
        raise Refused('INTAKE_COMPANY','Select one exact configured company identity.')
    return matches[0]


def _capture_path(root,detail_id):
    from integrations import Agents
    if not isinstance(detail_id,str) or not re.fullmatch('[a-f0-9]{32}',detail_id):
        raise Refused('INTAKE_DETAIL','Use the server detail capture id.')
    return Agents._private_path(root,'.private/intake-details/'+detail_id+'.json')


def _eligible(workflow,rec):
    from work_request_store import WorkRequestStore
    from worker_queue import company_reservations
    if (rec.get('status') not in ('new','enriched') or rec.get('untrusted') is not True or
            rec.get('submission') or rec.get('ruling') or
            (workflow.adir(rec['id'])/'submit-intent.json').exists()):
        raise Refused('INTAKE_ASSOCIATION_STATE','Associate only a new, unattempted and unapproved intake record.')
    if (any(pid==rec['id'] for _,pid,_ in WorkRequestStore(workflow.root).unsettled()) or
            any(row['state']=='active' and row['scope']['application_id']==rec['id']
                for row in company_reservations(workflow.root))):
        raise Refused('INTAKE_ASSOCIATION_STATE','Reconcile unsettled requests and company work before changing routing.')


def _row(result):
    if isinstance(result,dict) and 'ok' in result:
        if result.get('ok') is not True or 'data' not in result:
            raise Refused('INTAKE_DETAIL_PROTOCOL','The selected detail command did not return observed data.')
        result=result['data']
    if isinstance(result,list):
        if len(result)!=1:
            raise Refused('INTAKE_DETAIL_PROTOCOL','Read exactly one observed posting row.')
        result=result[0]
    if not isinstance(result,dict) or not isinstance(result.get('title'),str) or not result['title'].strip():
        raise Refused('INTAKE_DETAIL_PROTOCOL','The selected detail command needs one observed posting object with a title.')
    return deepcopy(result)


def detail(workflow,pid,*,adapter,arguments,adapter_company=None):
    """Capture one selected adapter read; no association or application request."""
    from site_adapters import identifier
    adapter=identifier(adapter)
    if adapter_company is not None:identifier(adapter_company)
    if not isinstance(arguments,list) or any(not isinstance(arg,str) or '\0' in arg for arg in arguments):
        raise Refused('INTAKE_DETAIL_ARGS','Pass the selected source command arguments as strings.')
    with locked(workflow.root,blocking=False), locked(workflow.root/'.application'/slug(pid),blocking=False):
        rec=workflow.record(pid);_eligible(workflow,rec)
        urls=known_urls(rec)
        if not any(arg in urls or arg.split('=',1)[-1] in urls for arg in arguments):
            raise Refused('INTAKE_DETAIL_ARGS','Pass this record’s current intake URL explicitly to the detail command.')
        before=_digest(rec);companies=deepcopy(_companies(workflow.root))
    api=_adapters();knowledge=api.describe(adapter,company=adapter_company)
    if knowledge.get('commands',{}).get('detail',{}).get('access')!='read':
        raise Refused('INTAKE_DETAIL_READ_ONLY','Choose an explicitly read-only detail command.')
    receipt=api.invoke(adapter,'detail',arguments,company=adapter_company)
    observed=_row(receipt['result'])
    if receipt['knowledge']!=knowledge or api.describe(adapter,company=adapter_company)!=knowledge:
        raise Refused('INTAKE_DETAIL_STALE','Source knowledge changed while reading the posting.')
    with locked(workflow.root,blocking=False), locked(workflow.root/'.application'/pid,blocking=False):
        current=workflow.record(pid);_eligible(workflow,current)
        if _digest(current)!=before or _companies(workflow.root)!=companies:
            raise Refused('INTAKE_DETAIL_STALE','The intake record or company choices changed during the source read.')
        capture=dict(version=1,id=uuid4().hex,root=str(workflow.root.resolve()),posting_id=pid,
            record_digest=before,url=rec['url'],input_url=(rec.get('posting') or {}).get('apply_url'),
            known_urls=sorted(urls),created_at=now(),adapter=adapter,
            adapter_company=adapter_company,arguments=deepcopy(arguments),receipt=deepcopy(receipt),
            observed=observed,companies=companies)
        capture['seen']=_digest(capture)
        write_json(_capture_path(workflow.root,capture['id']),capture)
        return deepcopy(capture)


def associate(workflow,pid,*,detail_id,seen,company_key,site,application_url_field,by):
    """Personally associate captured data with an existing company; no wake/fill."""
    if by not in PERSON_BY:
        raise Refused('PERSON_APPROVAL','Choose this posting’s company and login personally.')
    from site_adapters import identifier
    capture_path=_capture_path(workflow.root,detail_id)
    capture=read_json(capture_path)
    if (not isinstance(capture,dict) or capture.get('version')!=1 or capture.get('id')!=detail_id or
            capture.get('root')!=str(workflow.root.resolve()) or capture.get('posting_id')!=pid or
            capture.get('seen')!=seen or _digest({k:v for k,v in capture.items() if k!='seen'})!=seen):
        raise Refused('INTAKE_DETAIL_STALE','Inspect the unchanged server capture for this intake record.')
    chosen=_company(capture['companies'],company_key)
    if site!=chosen.get('login') or not isinstance(site,str):
        raise Refused('INTAKE_COMPANY','Choose the exact login configured for the selected company.')
    if not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9._-]*',site):
        raise Refused('INTAKE_COMPANY','Choose an enrolled sign-in site name from the configured company.')
    identifier(chosen.get('adapter'))
    for key in ('adapter_company','adapter_application'):
        if chosen.get(key) is not None:identifier(chosen[key])
    if (not isinstance(application_url_field,str) or application_url_field not in capture['observed'] or
            not isinstance(capture['observed'][application_url_field],str)):
        raise Refused('INTAKE_APPLICATION_URL','Select an actual observed source URL field.')
    application_url=safe_url(capture['observed'][application_url_field])
    from workspace import company,company_identity,company_gate
    from current_requests import CurrentRequests
    old=workflow.record(pid);old_key=company_identity(old,company(workflow.root,old))
    with ExitStack() as gates:
        for key in sorted({old_key,company_key}):gates.enter_context(company_gate(workflow.root,key))
        for path in (workflow.root,workflow.root/'.application'/slug(pid),workflow.root/'.records',CurrentRequests(workflow.root).directory):
            gates.enter_context(locked(path,blocking=False))
        rec=workflow.record(pid);_eligible(workflow,rec)
        if (company_identity(rec,company(workflow.root,rec))!=old_key or
                _digest(rec)!=capture['record_digest'] or rec.get('url')!=capture['url'] or
                sorted(known_urls(rec))!=capture.get('known_urls') or
                _company(_companies(workflow.root),company_key)!=chosen or
                _adapters().describe(capture['adapter'],company=capture['adapter_company'])!=capture['receipt']['knowledge']):
            raise Refused('INTAKE_DETAIL_STALE','Record, source knowledge or chosen company changed; inspect a new capture.')
        current=read_json(capture_path)
        if current!=capture:raise Refused('INTAKE_DETAIL_STALE','The server detail capture changed during association.')
        # The discovery company remains source data. Ownership uses only this
        # personally selected configured row, including its application adapter.
        rec.update(company=chosen['name'],login=site,site=site,adapter=chosen['adapter'],status='enriched',untrusted=True)
        for key in ('adapter_company','adapter_application'):
            if chosen.get(key) is not None:rec[key]=chosen[key]
            else:rec.pop(key,None)
        for key in ('title','location','description'):
            value=capture['observed'].get(key)
            if isinstance(value,str):rec[key]=value
        rec['posting']={**rec.get('posting',{}),**deepcopy(capture['observed']), 'apply_url':application_url}
        rec.setdefault('source_evidence',dict(adapter=capture['adapter'],posting=deepcopy(capture['observed'])))
        previous=deepcopy(rec.get('intake_association'))
        rec['intake_association']=dict(detail_id=detail_id,seen=seen,company_key=company_key,company=deepcopy(chosen),
            site=site,application_url_field=application_url_field,application_url=application_url,
            discovery_adapter=capture['adapter'],observed_company=capture['observed'].get('company'),
            original_intake_url=previous['original_intake_url'] if previous else capture['url'],
            original_intake_apply_url=previous['original_intake_apply_url'] if previous else capture['input_url'],
            by=by,confirmed_at=now(),posting_id=pid,previous=previous)
        rec['intake_association']['digest']=_digest(rec['intake_association'])
        write_json(workflow.root/'data/postings'/(pid+'.json'),rec)
        return dict(posting_id=pid,record=rec,association=deepcopy(rec['intake_association']))
