"""Authentication stops and explicit user field policy, independent of answer source."""
import re

HUMAN_SCOPE_FIELDS = ('name','selector','type','options','required','visible_name','section','context')


def human_scope(page, fields):
    return {'url':page['url'], 'step':page.get('step'), 'submission_terms':page.get('submission_terms'),
            'fields':[{key:field.get(key) for key in HUMAN_SCOPE_FIELDS} for field in fields]}


def completed_human_choice(field, confirmed):
    if not confirmed:
        return False
    if field.get('type') == 'checkbox':
        return not field.get('required') or field.get('value') == 'Yes'
    if field.get('type') == 'radio':
        return field.get('value') in (field.get('options') or [])
    return False


def _plain(text):
    return re.sub(r'\s+', ' ', re.sub(r'[_-]+', ' ', str(text or ''))).strip(' *?!.').casefold()


# A country dial code: "+1", "+44 United Kingdom", "+1-684 American Samoa" or "United States (+1)".
DIAL_CODE = re.compile(r'^\+\d{1,4}(?:[ -]\d{1,4})?(?:\s+\S.*)?$|^\S.*\(\+\d{1,4}(?:[ -]\d{1,4})?\)$')
_PLACEHOLDER = re.compile(r'^(?:select|choose|please (?:select|choose))\b.*$|^[\s\-–—]*$', re.I)


def dial_code_choice(field):
    """A list choice of country dial codes, such as Meta's phone prefix labelled "Code".

    Codes are typed; a dial code is picked from a list. A field labelled only "Code"
    is still a human step unless it is a list choice (combobox or select) whose
    evidence is dial codes: every listed option when options are known, otherwise its
    chosen value. A text box named "Code", or a list of anything else, stays a stop.
    """
    if field.get('type') not in ('combobox', 'select'):
        return False
    options = [option.strip() for option in field.get('options') or []
               if isinstance(option, str) and not _PLACEHOLDER.match(option.strip())]
    if options:
        return all(DIAL_CODE.match(option) for option in options)
    value = re.sub(r'^code\s+', '', str(field.get('value') or '').strip(), flags=re.I)
    return bool(DIAL_CODE.match(value))


def _stop(field, text, **kind):
    """action_text, except that a bare "Code" label on a dial-code list is not a stop."""
    return action_text(text, **kind) and not (_plain(text) == 'code' and dial_code_choice(field))


def action_text(text, *, context=False, choice=False):
    text = _plain(text)
    if not text:
        return False
    if re.search(r'\b(?:password|passphrase|passcode|captcha|authenticator|otp|totp|2fa|mfa|two[- ]factor|one[- ]time)\b', text):
        return True
    if re.search(r'\b(?:security question|verification token|verification number|authentication token)\b', text):
        return True
    if re.search(r'\b(?:verification|authentication|confirmation|security|login|access|email|sms|sign[- ]?in|\d+[- ]digit)\s+code\b', text):
        return True
    if re.search(r'\bcode\b.{0,80}\b(?:sent|emailed|texted)\b|\bcode\s+from\s+your\b', text):
        return True
    if text in ('pin','code'):
        return True
    return False


def credential_control(field):
    """Immutable authentication evidence, excluding configurable human-only choices."""
    if field.get('type') == 'password' or re.search(r'password|one-time-code', str(field.get('autocomplete', '')), re.I):
        return True
    options=field.get('options') or []
    if any(_stop(field, field.get(key,'')) for key in ('name','visible_name','section')):
        return True
    return any(action_text(option, choice=True) for option in options) or _stop(field, field.get('context',''), context=True)


def personal_control(field):
    return bool(field.get('human_only')) or credential_control(field)


def multiselect_value(value, options):
    """Exact option labels, in form order. Commas belong to labels; semicolons separate selections."""
    from runtime import Refused
    if isinstance(value, str):
        value = [part.strip() for part in value.split(';') if part.strip()]
    if not isinstance(value, list) or any(not isinstance(v,str) or v not in options for v in value) or len(set(value)) != len(value):
        raise Refused('OPTION_MISMATCH', 'Choose exact visible options for this multi-select question.')
    return '; '.join(option for option in options if option in value)


def compare_value(actual, expected, comparison):
    """Only documented normalizations may broaden exact read-back equality."""
    from runtime import Refused
    mode = (comparison or {}).get('mode', 'exact')
    if mode == 'exact':
        return actual == expected
    if mode == 'digits':
        valid = lambda value: isinstance(value, str) and bool(re.fullmatch(r'[+\d\s()./-]+', value)) and bool(re.search(r'\d', value))
        return valid(actual) and valid(expected) and re.sub(r'\D', '', actual) == re.sub(r'\D', '', expected)
    raise Refused('FIELD_CONTRACT', 'State an exact or numeric-format read-back comparison.')


def upload_field(field):
    return (field.get('write') or {}).get('command') == 'upload'
