"""Read-only sign-in display envelopes for injected process boundaries."""
import json


def response(argv, account, site, context):
    if argv[0] != 'node':
        return None
    if argv[2:] == ['list']:
        data = [dict(account=account, machine='fixture-holder', primary=site, sites=[dict(site=site)])]
    elif argv[2:] == ['display', account, '--site', site]:
        data = dict(account=account, site=site, holdingMachine='fixture-holder', status='display-diagnostic',
                    contextId=context, display=dict(mode='headless-fallback',
                        code='CHROME_HEADLESS_FALLBACK', pid=123))
    else:
        return None
    return json.dumps(dict(ok=True, data=data))
