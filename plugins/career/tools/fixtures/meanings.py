"""Invented workspace agent decisions; these are not core label policy."""
import re
import unicodedata
from answer_fields import profile_node, profile_value

def alternatives(node):
    if isinstance(node,dict):
        if node.get('confirm'): return []
        return [node.get('value'),*(node.get('alternatives') or [])]
    return [node]


def option_key(value):
    value=unicodedata.normalize('NFKC',str(value or '')).casefold().replace('(',' ').replace(')',' ')
    return ' '.join(re.sub(r'[^\w\s]','',value).split())


def phone_country(profile, options):
    phone=profile_value(profile,'contact.phone')
    explicit=alternatives(profile_node(profile,'contact.phone_country'))
    countries=alternatives(profile_node(profile,'location.country'))
    choices=[]
    for option in options:
        match=re.fullmatch(r'(.*?)\s*\+(\d+)\s*',option)
        if match: choices.append((option,option_key(match[1]),match[2]))
    if isinstance(phone,str) and phone.strip().startswith('+'):
        digits=re.sub(r'\D','',phone)
        choices=[c for c in choices if digits.startswith(c[2])]
        if choices:
            longest=max(len(c[2]) for c in choices)
            choices=[c for c in choices if len(c[2])==longest]
        if not choices: return None
    elif not any(explicit):
        return None
    for candidates in (explicit,countries):
        matches=[c[0] for c in choices if c[1] in {option_key(v) for v in candidates if v} or c[0] in candidates]
        if len(matches)==1:return matches[0]
        if any(candidates) and candidates is explicit:return None
    return choices[0][0] if len(choices)==1 else None


def degree_key(value):
    value=re.sub(r'\bin[ -]progress\b','',str(value or ''),flags=re.I)
    key=option_key(value)
    return 'doctorate' if key in ('phd','doctor of philosophy','doctor of philosophy phd','doctorate','doctoral','doctoral degree') else key


def degree_answer(profile, index, options):
    for key in (f'education.{index}.degree',*(['answers.degree_level'] if index==0 else [])):
        values=[v for v in alternatives(profile_node(profile,key)) if v]
        for value in values:
            exact=[o for o in options if option_key(o)==option_key(value)]
            if len(exact)==1:return exact[0],key
        for value in values:
            matches=[o for o in options if option_key(o)==option_key(re.sub(r'\bin[ -]progress\b','',str(value),flags=re.I))]
            if len(matches)==1:return matches[0],key
        matches=[o for o in options if degree_key(o) in {degree_key(v) for v in values}]
        if len(matches)==1:return matches[0],key
    return None,None


