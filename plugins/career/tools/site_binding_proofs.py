"""Match operation-specific fixture evidence to exact source and core contracts.

Catalog evidence records supported behavior or safe refusal, never authorization.
Missing or stale evidence leaves a binding pending. This module runs no browser,
source module, fixture, account check or external process.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from runtime import CODE, Refused

READERS=('form-page.js','site-state.js','structured-page.js','prompt-page.js',
         'reader_source.py','root_actions.py','submit-page.js')
COMMON_HELPERS=('runtime.py','field_policy.py','structured_fields.py','prompt_fields.py','current_requests.py')
FACILITY_HELPERS={'workflow':('integrations.py','entry_plans.py','site_adapters.py'),
                  'integrations':('workflow.py','site_adapters.py')}
OPERABLE={'reader-normalized','owned-context','native-readback','final-guard','unaccounted-controls-preserved'}
REFUSAL={'reader-normalized','owned-context','safe-refusal-no-write','unreadable-preserved'}
CONTRACT_KEYS=('source','symbol','source_sha256','source_file_sha256','reader_sha256','facility','expected_effects','core_contract')


def binding_operable(check):
    return check.get('status')=='verified' and check.get('capability')=='operable'


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _canonical(value):
    return json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()


def core_contract(facility,code=None):
    """Hash the reader closure and actual target module, without importing it."""
    directory=Path(code or CODE)/'tools'
    if not isinstance(facility,str):raise Refused('ADAPTER_BINDING_FORMAT','A binding facility must name a core Python module.')
    module=facility.split('.')[0]
    if not module.isidentifier():
        raise Refused('ADAPTER_BINDING_FORMAT','A binding facility must name a core Python module.')
    required=set(READERS)|{module+'.py'}
    names=sorted(required|set(COMMON_HELPERS)|set(FACILITY_HELPERS.get(module,())))
    try:
        files={name:_sha((directory/name).read_bytes()) if (directory/name).is_file() else None for name in names}
        if any(files[name] is None for name in required):raise FileNotFoundError()
    except OSError as error:raise Refused('ADAPTER_BINDING_CORE','A binding core dependency is unavailable.') from error
    return dict(version=1,files=files,sha256=_sha(_canonical(files)))


def binding_contract(check,*,source_file_sha256,reader_sha256,code=None):
    """Attach source closure and current core identity to one replacement check."""
    value=dict(check,source_file_sha256=source_file_sha256,reader_sha256=reader_sha256,
               core_contract=core_contract(check['facility'],code))
    if any(not isinstance(value.get(key),str) or not re.fullmatch(r'[0-9a-f]{64}',value[key])
           for key in ('source_sha256','source_file_sha256')):
        raise Refused('ADAPTER_BINDING_FORMAT','Bindings require exact source symbol and raw module SHA-256.')
    contract={key:value.get(key) for key in CONTRACT_KEYS}
    value['binding_id']=_sha(_canonical(contract))
    return value


def fixture_proof(check,evidence):
    """Build a catalog entry only after the caller's concrete fixture passed.

    Fixture code supplies its actual assertion set, test references, fixture byte
    digests and whole-effect coverage. A primitive-only test cannot establish an
    automation bundle. Tests must record these values after their assertions.
    """
    if not isinstance(evidence,dict) or evidence.get('status')!='passed':
        raise Refused('ADAPTER_BINDING_EVIDENCE','A passed operation-specific fixture is required.')
    capability=evidence.get('capability')
    required=OPERABLE if capability=='operable' else REFUSAL if capability=='refuses-unreadable-state' else None
    assertions=evidence.get('assertions')
    tests=evidence.get('tests')
    fixtures=evidence.get('fixtures')
    if (required is None or not isinstance(assertions,list) or not all(isinstance(item,str) for item in assertions) or
            not required<=set(assertions) or not isinstance(tests,list) or not tests or
            any(not isinstance(test,str) or not test.strip() for test in tests) or
            not isinstance(fixtures,list) or not fixtures or any(not isinstance(item,dict) or
                not isinstance(item.get('sha256'),str) or not re.fullmatch(r'[0-9a-f]{64}',item['sha256']) or
                not isinstance(item.get('name'),str) for item in fixtures)):
        raise Refused('ADAPTER_BINDING_EVIDENCE','Fixture proof must identify its exact observed artifact and safety assertions.')
    effects=evidence.get('effects',[])
    if not isinstance(effects,list) or any(not isinstance(effect,str) for effect in effects):
        raise Refused('ADAPTER_BINDING_EVIDENCE','Fixture effects must be explicit names.')
    if check.get('expected_effects') and (capability!='operable' or not set(check['expected_effects'])<=set(effects)):
        raise Refused('ADAPTER_AUTOMATION_UNPROVEN','The fixture does not prove every effect of the retired orchestration.')
    if not isinstance(check.get('binding_id'),str) or not isinstance(check.get('core_contract'),dict):
        raise Refused('ADAPTER_BINDING_FORMAT','Fingerprint the source binding and current core before recording a fixture.')
    if check['binding_id']!=_sha(_canonical({key:check.get(key) for key in CONTRACT_KEYS})):
        raise Refused('ADAPTER_BINDING_FORMAT','A binding contract changed after its fingerprint was recorded.')
    return dict(version=1,binding_id=check['binding_id'],contract={key:check.get(key) for key in CONTRACT_KEYS},
        evidence=dict(evidence),status='verified')


def apply_catalog(checks,catalog=None,*,code=None):
    """Apply exact supported entries; keep every absent/stale binding unresolved."""
    if catalog is None:
        path=Path(code or CODE)/'tools/site-binding-catalog.json'
        if not path.is_file():return list(checks)
        try:catalog=json.loads(path.read_text())
        except (OSError,ValueError) as error:raise Refused('ADAPTER_BINDING_CATALOG','Cannot read the binding proof catalog.') from error
    if not isinstance(catalog,dict) or catalog.get('version')!=1 or not isinstance(catalog.get('bindings'),list):
        raise Refused('ADAPTER_BINDING_CATALOG','Use binding catalog version 1 with individual fixture records.')
    indexed={}
    for proof in catalog['bindings']:
        if not isinstance(proof,dict) or not isinstance(proof.get('binding_id'),str):
            raise Refused('ADAPTER_BINDING_CATALOG','Catalog entries must identify an exact source binding.')
        key=proof['binding_id']
        if key in indexed and indexed[key]!=proof:
            raise Refused('ADAPTER_BINDING_CATALOG','Conflicting fixture proofs cannot establish a binding.')
        indexed[key]=proof
    result=[]
    for check in checks:
        if check.get('core_contract')!=core_contract(check['facility'],code):
            result.append(dict(check,status='requires-visible-proof' if not check.get('expected_effects') else 'requires-automation-proof'))
            continue
        proof=indexed.get(check.get('binding_id'))
        if proof is None:
            result.append(dict(check));continue
        expected={key:check.get(key) for key in CONTRACT_KEYS}
        if proof.get('contract')!=expected or proof.get('status')!='verified':
            result.append(dict(check));continue
        verified=fixture_proof(check,proof.get('evidence'))
        result.append(dict(check,status='verified',proof=verified['evidence']['tests'],
            capability=verified['evidence']['capability'],
            readability='deferred' if verified['evidence']['capability']=='refuses-unreadable-state' else 'fixture-verified',
            fixture_evidence=verified['evidence']))
    return result
