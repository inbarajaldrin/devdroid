"""Read sign-in's holder display diagnostics without launching a browser."""
import json

from runtime import Refused


MODES = {'real-display', 'owned-virtual-display', 'headless-fallback', 'no-display'}
REASONS = {'browser-not-running', 'launch-receipt-unavailable',
           'owned-display-stopped', 'display-unavailable'}


def diagnostic(runner, entry, account, *, site=None, context=None):
    """Bind a diagnostic to the current account holder and optional owned context.

    The inventory and display entrances are read-only. A stopped account can be
    reported with contextId:null, but cannot supply evidence for an active lease.
    """
    if not isinstance(account, str) or not account.strip():
        raise Refused('CHROME_DISPLAY_ACCOUNT', 'Choose the sign-in account before inspecting its display.')
    if context is not None and (not isinstance(context, str) or not context.strip()):
        raise Refused('CHROME_DISPLAY_CONTEXT', 'Use the exact owned browser context for display evidence.')

    def invoke(*arguments):
        try:
            envelope = json.loads(runner(['node', entry, *arguments]))
        except (ValueError, TypeError) as error:
            raise Refused('CHROME_DISPLAY_RECEIPT', 'Sign-in returned no readable display receipt.') from error
        if not isinstance(envelope, dict) or envelope.get('ok') is not True or 'data' not in envelope:
            raise Refused('CHROME_DISPLAY_RECEIPT', 'Sign-in did not confirm the display diagnostic.')
        return envelope['data']

    def holder():
        rows = invoke('list')
        if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
            raise Refused('CHROME_DISPLAY_RECEIPT', 'Sign-in returned no account inventory.')
        matches = [row for row in rows if row.get('account') == account]
        if len(matches) != 1:
            raise Refused('CHROME_DISPLAY_ACCOUNT', 'The chosen account is absent or ambiguous in sign-in.')
        row = matches[0]
        selected = site if site is not None else row.get('primary')
        sites = row.get('sites')
        if (not isinstance(row.get('machine'), str) or not row['machine'].strip() or
                not isinstance(selected, str) or not selected.strip() or not isinstance(sites, list) or
                any(not isinstance(value, dict) for value in sites) or
                sum(value.get('site') == selected for value in sites) != 1):
            raise Refused('CHROME_DISPLAY_ACCOUNT', 'Use the configured holder and an explicit registered site.')
        return row['machine'], selected

    machine, selected = holder()
    receipt = invoke('display', account, '--site', selected)
    if (not isinstance(receipt, dict) or receipt.get('status') != 'display-diagnostic' or
            receipt.get('account') != account or receipt.get('site') != selected or
            receipt.get('holdingMachine') != machine or holder() != (machine, selected)):
        raise Refused('CHROME_DISPLAY_CONTEXT', 'The display receipt does not match the current account holder and site.')
    actual = receipt.get('contextId')
    if ('contextId' not in receipt or actual is not None and (not isinstance(actual, str) or not actual.strip()) or
            context is not None and actual != context):
        raise Refused('CHROME_DISPLAY_CONTEXT', 'The display receipt does not match the owned browser context.')
    display = receipt.get('display')
    if not isinstance(display, dict) or not isinstance(display.get('mode'), str) or display['mode'] not in MODES:
        raise Refused('CHROME_DISPLAY_RECEIPT', 'Sign-in returned an unsupported display mode.')
    mode = display['mode']
    code = {'no-display': 'CHROME_NO_DISPLAY',
            'headless-fallback': 'CHROME_HEADLESS_FALLBACK'}.get(mode)
    if (display.get('code') != code or
            mode != 'no-display' and (actual is None or type(display.get('pid')) is not int or display['pid'] <= 0) or
            'pid' in display and (type(display['pid']) is not int or display['pid'] <= 0) or
            'name' in display and (not isinstance(display['name'], str) or not display['name'].strip()) or
            mode == 'no-display' and (not isinstance(display.get('reason'), str) or display['reason'] not in REASONS) or
            mode != 'no-display' and 'reason' in display):
        raise Refused('CHROME_DISPLAY_RECEIPT', 'Sign-in returned inconsistent display evidence.')
    return dict(account=account, site=selected, holdingMachine=machine,
                status='display-diagnostic', contextId=actual,
                display={key: display[key] for key in ('mode', 'code', 'pid', 'name', 'reason') if key in display})


def notice(receipt):
    """Human-readable diagnostics, never a grant or a signed-in claim."""
    display = (receipt or {}).get('display', {})
    if display.get('mode') == 'headless-fallback':
        return 'Jobs browser: headless fallback; sites may require additional human checks.'
    if display.get('mode') == 'no-display':
        if display.get('reason') == 'browser-not-running':
            return 'Jobs browser is stopped; sign-in has no active display evidence.'
        return 'Jobs browser has no verified usable display. Check the browser holder through sign-in.'
    return ''
