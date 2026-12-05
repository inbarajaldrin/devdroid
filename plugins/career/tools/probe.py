"""Inspect and fill public forms in disposable sign-in browsers. Submission is disabled."""
import argparse
import json
import sys
from pathlib import Path
from urllib.parse import urlsplit

from integrations import OpenCLIBrowser, run, script
from runtime import Refused, assert_writable, read_json, write_json, write_text


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--home', required=True, type=Path)
    parser.add_argument('--handle', required=True)
    commands = parser.add_subparsers(dest='action', required=True)
    command = commands.add_parser('open')
    command.add_argument('url')
    command.add_argument('--account', required=True)
    commands.add_parser('read')
    commands.add_parser('close')
    commands.add_parser('capture')
    command = commands.add_parser('search-choice')
    command.add_argument('name')
    command.add_argument('--query', required=True)
    command = commands.add_parser('fill')
    command.add_argument('name')
    command.add_argument('--value-file', required=True, type=Path)
    command.add_argument('--kind', required=True)
    args = parser.parse_args(argv)
    root = args.home.expanduser().resolve()
    assert_writable(root)
    settings = read_json(root / 'settings.json', {})
    accounts = root / '.private/probe-accounts.json'
    if args.action == 'open':
        if not args.account.startswith('probe-'):
            raise Refused('PROBE_PROFILE', 'Choose a disposable probe- login name.')
        settings = dict(settings, account=args.account, live_browser_writes='Enabled')
        write_json(root / 'settings.json', settings)
        entry = script('SIGN_IN_SCRIPT', 'scripts/sign-in.mjs', '.devdroid/browser/runtime/scripts/sign-in.mjs')
        origin = urlsplit(args.url)
        run(['node', entry, '--accounts', str(accounts), 'add-site', args.account,
             '--site', 'visitor', '--origin', f'{origin.scheme}://{origin.netloc}', '--disposable'])
    browser = OpenCLIBrowser(settings, root=root)
    if args.action == 'open':
        result = browser.open_guest(args.url, args.account, accounts, args.handle)
    else:
        result = browser.bind_guest(args.handle)
        if args.action == 'search-choice':
            result = browser.search_choices(args.name, args.query)
        elif args.action == 'fill':
            browser.fill(args.name, args.value_file.read_text(), args.kind)
            result = browser.read(transition=True)
        elif args.action == 'close':
            browser.close()
            result = {'closed': True}
        elif args.action == 'capture':
            html = browser._command('eval', """(() => {
              const clone=document.documentElement.cloneNode(true);
              for(const el of clone.querySelectorAll('script,noscript,input[type=hidden]'))el.remove();
              for(const el of clone.querySelectorAll('*'))for(const a of [...el.attributes]) {
                if(/^on|token|nonce|secret|password/i.test(a.name)||a.name==='value')el.removeAttribute(a.name);
                if(['href','src','action'].includes(a.name))try{const u=new URL(a.value,location.href);u.search='';u.hash='';el.setAttribute(a.name,u.href);}catch{}
              }
              for(const el of clone.querySelectorAll('textarea'))el.textContent='';
              return '<!doctype html>'+clone.outerHTML;
            })()""")
            folder = root / 'captures' / args.handle
            write_text(folder / 'page.html', html)
            write_json(folder / 'page.json', result)
            result = {'capture': str(folder), 'fields':len(result.get('fields', [])),
                      'unreadable':result.get('unreadable', []), 'blocked':result.get('blocked')}
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except Refused as error:
        print(json.dumps({'ok':False, 'code':error.code, 'error':str(error)}), file=sys.stderr)
        sys.exit(1)
