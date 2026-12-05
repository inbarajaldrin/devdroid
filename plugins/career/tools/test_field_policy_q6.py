"""Only authentication and explicit user field policy require personal handling."""
if __package__:
    from . import environment
else:
    import environment

import pytest

from field_policy import action_text, credential_control, personal_control


@pytest.mark.parametrize('label', [
    'I agree to the terms and conditions', 'I consent to data processing', 'GDPR',
    'Privacy notice', 'I have read and understand the selection criteria.',
    'I certify that these answers are true', 'Electronic signature', 'Initials',
    'Declaration date', 'I authorize a background check', 'Create account username',
    'Register to apply', 'Sign up email', 'Username', 'Consent management experience',
    'Date of birth', 'Race', 'Work authorization', 'Security clearance',
    'Postal code', 'Referral code', 'Verification date', 'Social security number', 'Passport number', 'National ID',
])
def test_legal_account_and_personal_fact_fields_follow_user_choices(label):
    field = {'name': label, 'type': 'text', 'human_only': False, 'context': 'Candidate account creation'}
    assert not action_text(label) and not personal_control(field)
    assert personal_control({**field, 'human_only': True})
    assert not credential_control({**field, 'human_only': True})


@pytest.mark.parametrize('label', [
    'Password', 'Passphrase', 'Passcode', 'Email verification code', 'Authentication token',
    'Security question', 'Verification number', 'SMS code', '6-digit code', 'One-time code',
    'Code sent to your email', 'Code from your authenticator', 'CAPTCHA', 'OTP', 'TOTP',
    'Two-factor authentication', 'PIN', 'Code', 'verification_code',
])
def test_authentication_cannot_be_opted_out_of_with_field_metadata(label):
    assert action_text(label)
    assert personal_control({'name': label, 'type': 'text', 'human_only': False})
    assert credential_control({'name': label, 'type': 'text', 'human_only': False})


@pytest.mark.parametrize('attributes', [
    {'type': 'password'}, {'autocomplete': 'one-time-code'},
    {'autocomplete': 'section-account current-password'}, {'autocomplete': 'new-password'},
])
def test_native_secret_attributes_remain_stops_with_benign_names(attributes):
    assert personal_control({'name': 'Preferred name', 'human_only': False, **attributes})


def test_radio_options_and_context_keep_authentication_stops_without_legal_stops():
    assert not personal_control({'name': 'Selection criteria', 'type': 'radio', 'required': True,
                                 'options': ['I agree', 'I do not agree']})
    assert personal_control({'name': 'Response', 'type': 'radio', 'options': ['Authentication code']})
    assert personal_control({'name': 'Response', 'context': 'Enter the code sent to your email'})
