"""Bind prepared application documents to core-owned native saved-file selections.

Registry ownership and local bytes are checked in Python. Reader attestations
contain comparison data only; the same-DOM predicate must still accept the
current native controls before a field can carry a verified upload hash.
"""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
from urllib.parse import urlsplit

from application_materials import _source_alias
from runtime import Refused, write_json
from stored_files import StoredFiles, _material
from stored_file_browser import StoredFileBrowser, _locator


KEYS=StoredFileBrowser.KEYS


def hold(message):
    raise Refused('STORED_FILE_BINDING',message)


def lease(browser):
    state=browser.state
    if not isinstance(state,dict) or any(not isinstance(state.get(key),str) or not state[key] for key in KEYS):
        hold('Use the exact owned application browser.')
    return {key:state[key] for key in KEYS}


def configuration(owner,rec):
    knowledge=owner.adapter_knowledge(rec)
    binding=(knowledge or {}).get('stored_file_binding')
    if not binding or binding['enabled'] is False:return None
    descriptor=knowledge.get('observer_descriptor')
    if not descriptor or binding['observer_sha256']!=descriptor['observer']['sha256']:
        hold('The file binding no longer names the installed validated observer.')
    return binding,descriptor


def inputs(owner,rec,role):
    """Reuse only the declared, currently proved source of an exact ready copy."""
    entry=owner.verified_materials(rec,roles=[role])[role]
    requested=_material(entry['path'])
    alias=_source_alias(owner.root,role,Path(entry['path']),rec)
    source=_material(alias[0] if alias else entry['path'])
    if (any(requested[key]!=source[key] for key in ('name','size','sha256')) or
            requested['sha256']!=entry['sha256'] or alias and source['sha256']!=alias[1]):
        hold('The ready source and selected prepared file no longer contain identical named bytes.')
    return requested,source


def context(browser):
    captured=lease(browser)
    return dict(site=captured['site'],account=captured['account'],proof=captured['context'])


def prepare_account(owner,rec):
    selected=configuration(owner,rec)
    if selected is None:return None
    binding,descriptor=selected;role=binding['material_role']
    if role not in owner.material_roles(rec):return None
    browser=owner.browser;captured=lease(browser)
    requested,source=inputs(owner,rec,role)
    from stored_file_assets import StoredFileAssets
    receipt=StoredFileAssets(owner.root).ensure(browser,source['path'],descriptor,expected_sha256=descriptor['sha256'])
    if lease(browser)!=captured or inputs(owner,rec,role)!=(requested,source):
        hold('Application ownership or document bytes changed during account preparation.')
    StoredFiles(owner.root).owned_upload(receipt,source['path'],context(browser))
    browser.state.setdefault('account_files',{})[role]=dict(receipt=receipt,requested=requested,
        descriptor_sha256=descriptor['sha256'])
    write_json(browser._path(captured['handle']),browser.state)
    return receipt


def identity(proof):
    """Fresh observation times do not change the chosen asset or its field binding."""
    result=deepcopy(proof)
    selection=(result.get('receipt') or {}).get('selection')
    if isinstance(selection,dict):selection.pop('observed_at',None)
    return result


def key(proof):
    return hashlib.sha256(json.dumps([proof['url'],proof['step'],proof['field']],sort_keys=True,separators=(',',':')).encode()).hexdigest()


def checked(owner,rec,browser,proof):
    if not isinstance(proof,dict) or set(proof)!={'version','posting_id','url','step','field','descriptor_sha256','requested','receipt','dom'} or type(proof.get('version')) is not int or proof['version']!=1 or proof['posting_id']!=rec['id']:
        hold('The selected file needs its complete current application binding.')
    selected=configuration(owner,rec)
    if selected is None:hold('The saved-file binding is disabled.')
    binding,descriptor=selected
    if ((browser.state or {}).get('posting_id')!=rec['id'] or browser.state.get('site')!=owner.proof_site(rec) or
            browser.state.get('account')!=owner.settings.get('account')):
        hold('The saved file belongs to another posting, account or registered site.')
    field=proof.get('field')
    if (not isinstance(field,dict) or set(field)!={'name','selector','material_role','observer_sha256'} or
            field['name']!=binding['name'] or field['material_role']!=binding['material_role'] or
            not _locator(field['selector']) or
            field['observer_sha256']!=binding['observer_sha256'] or proof['descriptor_sha256']!=descriptor['sha256'] or
            not isinstance(proof['url'],str) or not owner.posting_destination((rec.get('posting') or {}).get('apply_url') or rec.get('url'),proof['url']) or
            not isinstance(proof['step'],dict) or set(proof['step'])!={'id','label'} or
            not proof['step'].get('id') or
            any(not isinstance(value,str) for value in proof['step'].values())):
        hold('The file observer, role or application surface changed.')
    url=urlsplit(proof['url'])
    if url.scheme+'://'+url.netloc!=descriptor['origin']:
        hold('The saved-file observation left its registered asset origin.')
    requested,source=inputs(owner,rec,field['material_role'])
    if proof['requested']!=requested:hold('The current record selects different prepared file bytes.')
    receipt=StoredFiles(owner.root).owned_selection(proof['receipt'],source['path'],context(browser))
    if receipt.get('saved_in')!='account' or proof['receipt']['selection']['scope']!='dialog':
        hold('This binding needs an account upload selected in its application dialog.')
    dom=proof['dom']
    if (not isinstance(dom,dict) or set(dom)!={'scope','url','surface','asset','ref','control','container'} or
            dom.get('scope')!='dialog' or dom.get('url')!=proof['url'] or dom.get('asset')!=receipt['card'] or
            not isinstance(dom.get('surface'),dict) or set(dom['surface'])!={'kind','locator','form'} or
            dom['surface'].get('kind')!='dialog' or dom['surface'].get('locator')!=field['selector'] or
            not (dom['surface']['form'] is None or _locator(dom['surface']['form'])) or
            not _locator(dom['control']) or not _locator(dom['container']) or
            not isinstance(dom['ref'],dict) or set(dom['ref'])!={'selector','tag'} or
            not isinstance(dom['ref']['selector'],str) or not dom['ref']['selector'] or dom['ref']['tag'] not in ('input','label')):
        hold('The selected asset no longer names its exact native application surface.')
    return requested,source


def attestations(owner,rec,browser):
    """Pure host checks; callers must apply the native DOM guard in their read."""
    rows=(browser.state or {}).get('saved_file_selections',{})
    if configuration(owner,rec) is None:return []
    if not isinstance(rows,dict):hold('The saved-file selection journal is unreadable.')
    result=[]
    for digest,row in rows.items():
        if not isinstance(row,dict) or set(row)!={'proof','browser'} or row['browser']!=lease(browser):
            hold('The selected asset belongs to another application browser lease.')
        proof=row['proof'];requested,_=checked(owner,rec,browser,proof)
        if key(proof)!=digest:hold('The file selection journal key changed.')
        result.append(dict(url=proof['url'],step=proof['step'],field=proof['field'],dom=proof['dom'],
            name=requested['name'],sha256=requested['sha256'],receipt_id=proof['receipt']['id']))
    return result


def fill(owner,rec,browser,field,path):
    selected=configuration(owner,rec)
    if selected is None:hold('Enable the installed saved-file binding before selecting a file.')
    binding,descriptor=selected;captured=lease(browser)
    if (field.get('name')!=binding['name'] or field.get('material_role')!=binding['material_role'] or
            (field.get('saved_file') or {}).get('observer_sha256')!=binding['observer_sha256']):
        hold('The observed file field does not match the configured semantic role.')
    requested,source=inputs(owner,rec,binding['material_role'])
    if path!=requested['path']:hold('Upload the exact file selected in this application preparation.')
    page=browser.read(inspect_choices=False)
    actual=next((item for item in page['fields'] if item.get('name')==field['name']),None)
    if actual!=field:hold('The saved-file field changed before its explicit selection.')
    facade=StoredFileBrowser(browser,descriptor,expected_sha256=descriptor['sha256'],scope='dialog')
    account=(browser.state.get('account_files') or {}).get(binding['material_role'])
    account_id=None
    if account:
        if account.get('requested')!=requested or account.get('descriptor_sha256')!=descriptor['sha256']:
            hold('The account preparation belongs to changed document inputs.')
        account_id=account['receipt']['id']
    chosen=StoredFiles(owner.root).choose(source['path'],context(browser),facade,allow_upload=False,receipt_id=account_id)
    dom=facade.selection_binding(chosen)
    proof=dict(version=1,posting_id=rec['id'],url=page['url'],step={key:owner.step(page)[key] for key in ('id','label')},
        field={key:deepcopy(field[key]) for key in ('name','selector','material_role')},
        descriptor_sha256=descriptor['sha256'],requested=requested,receipt=chosen,dom=dom)
    proof['field']['observer_sha256']=binding['observer_sha256']
    checked(owner,rec,browser,proof)
    if lease(browser)!=captured:hold('The application lease changed during native selection.')
    browser.state.setdefault('saved_file_selections',{})[key(proof)]=dict(proof=deepcopy(proof),browser=captured)
    write_json(browser._path(captured['handle']),browser.state)
    return dict(name=requested['name'],sha256=requested['sha256'],stored_file=proof)


def verify_result(owner,rec,field,result):
    if not isinstance(result,dict) or set(result)!={'name','sha256','stored_file'}:
        hold('The browser returned no exact owned saved-file receipt.')
    proof=result['stored_file'];requested,_=checked(owner,rec,owner.browser,proof)
    if (result['name']!=requested['name'] or result['sha256']!=requested['sha256'] or
            requested['path']!=field['value'] or proof['field']['name']!=field.get('field_name',field['name']) or
            proof['field']['material_role']!=field.get('material_role')):
        hold('The native selection differs from the requested prepared document.')
    row=owner.browser.state.get('saved_file_selections',{}).get(key(proof))
    if not row or row['browser']!=lease(owner.browser) or identity(row['proof'])!=identity(proof):
        hold('The native selection has no current private application binding.')
    return deepcopy(proof)


def verify_rows(owner,rec,browser,rows):
    """Fresh final readback, followed by both original and prepared byte checks."""
    selected=configuration(owner,rec)
    saved=[row for row in rows if row.get('stored_file')]
    if not saved:return
    if selected is None:hold('The saved-file resolver changed after filling.')
    _,descriptor=selected
    for row in saved:
        proof=row['stored_file'];_,source=checked(owner,rec,browser,proof)
        private=browser.state.get('saved_file_selections',{}).get(key(proof))
        if not private or private['browser']!=lease(browser) or identity(private['proof'])!=identity(proof):
            hold('The saved file no longer belongs to this exact application lease.')
        facade=StoredFileBrowser(browser,descriptor,expected_sha256=descriptor['sha256'],scope='dialog')
        StoredFiles(owner.root).verify_selection(proof['receipt'],source['path'],context(browser),facade)
        if facade.selection_binding(proof['receipt'])!=proof['dom']:
            hold('The final native attachment surface differs from the filled file binding.')
        checked(owner,rec,browser,proof)
