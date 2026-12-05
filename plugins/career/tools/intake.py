"""Opt-in independent intake channels; public links remain untrusted records."""
import hashlib
import ipaddress
import re
import socket
import urllib.error
import urllib.request
from urllib.parse import parse_qsl, urlsplit, urlunsplit

from runtime import Refused, locked, now, read_json, slug, write_json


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


def add(workflow, url, *, fetcher=None, channel='forwarded', evidence=None):
    channel = slug(channel)
    url = safe_url(url)
    config = read_json(workflow.root / 'settings.json', {}).get('intake_channels', {}).get(channel, {})
    if config.get('enabled') is not True:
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
        if read_json(workflow.root / 'settings.json', {}).get('intake_channels', {}).get(channel, {}).get('enabled') is not True:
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
