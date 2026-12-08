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


def action_text(text, *, context=False, choice=False):
    text = re.sub(r'\s+', ' ', re.sub(r'[_-]+', ' ', str(text or ''))).strip(' *?!.').casefold()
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
    if any(action_text(field.get(key,'')) for key in ('name','visible_name','section')):
        return True
    return any(action_text(option, choice=True) for option in options) or action_text(field.get('context',''), context=True)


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
